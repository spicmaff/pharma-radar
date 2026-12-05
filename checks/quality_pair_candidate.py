"""Run a candidate version separately on known development and sealed control series.

Uses the same ordinary FULL dossier and cold timing profile as the original
experiment. Read only the original dossier or its user-facing registry group
section. Never treat a registry group count as attribution to an active moiety.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from checks import quality_pair_benchmark as benchmark

BASE_RESPONSE = ROOT / "fixtures" / "quality_pair_radar.json"
BASE_RESPONSE_HASH = "614f2cf6f19c3b4496fd2d219254e2b2fe88cbe0a920cfbf309ac6ec3799a50f"
BASE_SERIALIZE = benchmark.dossier_answers


def approved_group(rows, question, key, candidate):
    """Select a uniquely requested *reported group*; make no clinical attribution."""
    rows = [r for r in rows if r.get("title") and r.get("group_id")]
    text = question.casefold()
    named = [r for r in rows if re.search(r"(?<![\w-])" + re.escape(r["title"].casefold()) + r"(?![\w-])", text)]
    if named:
        return named[0] if len(named) == 1 else None
    ids = set(re.findall(r"EG\d+", question))
    if ids:
        matches = [r for r in rows if r["group_id"] in ids]
        return matches[0] if len(ids) == len(matches) == 1 else None
    # The task may explicitly ask for the named group containing / lacking the
    # target in a two-row safety table. No ordered-index or AE→outcome-ID join.
    if len(rows) == 2 and key in ("safety_test", "safety_control"):
        with_name = [r for r in rows if re.search(r"(?<!\w)" + re.escape(candidate.casefold()) + r"(?!\w)", r["title"].casefold())]
        if len(with_name) == 1:
            return with_name[0] if key == "safety_test" else next(r for r in rows if r is not with_name[0])
    return None


def candidate_answers(task, card):
    old = BASE_SERIALIZE(task, card)
    clinical = next(c for c in card["clinical"] if c.get("nct") == task["study_id"])
    view = clinical.get("registry_observations") or {}
    if view.get("scope") != "registry_group" or view.get("decision_eligible") is not False or view.get("candidate_attribution") is not None:
        return old
    for key, question in task["questions"].items():
        answer = old["answers"][key]
        if answer.get("source") is not None:
            continue
        if key.startswith("safety"):
            group = approved_group(view.get("safety_groups", []), question, key, task["candidate"])
            if group and group.get("id_status") == "unique" and group.get("status") == "complete" and group.get("source_path"):
                n, total = group.get("affected"), group.get("at_risk")
                if type(n) is int and type(total) is int and 0 <= n <= total and total > 0:
                    old["answers"][key] = dict(value=[n, total], source=group["source_path"])
        elif key.startswith("estimate"):
            pair = re.findall(r"OG\d+", question)
            matches = [r for r in view.get("contrasts", []) if r.get("pair_ids_resolved") is True
                       and r.get("interval_valid") is True and (not pair or r.get("group_ids") == pair)]
            if len(matches) == 1:
                r = matches[0]
                try:
                    estimate, lower, upper, pct = [float(r[k]) for k in ("estimate","ci_low","ci_high","ci_pct")]
                except (KeyError, TypeError, ValueError):
                    continue
                if r.get("source_path") and r.get("measure") and pct == 95 and all(map(math.isfinite,(estimate,lower,upper))) and lower <= estimate <= upper:
                    old["answers"][key] = dict(value=[estimate,lower,upper], source=r["source_path"])
        elif key in ("enrollment","updated","results_date"):
            field = {"enrollment":"enrollment","updated":"update_date","results_date":"results_first_posted"}[key]
            metadata = view.get("metadata", {}).get(field) or {}
            value = metadata.get("value")
            if isinstance(value,dict) and key == "enrollment" and "count" in value and "type" in value:
                value = [value["count"],value["type"]]
            if value is not None and metadata.get("source_path"):
                old["answers"][key] = dict(value=value,source=metadata["source_path"])
    return old


def module_files():
    files = {Path(__file__).resolve(), Path(benchmark.__file__).resolve()}
    for module in list(sys.modules.values()):
        name = getattr(module, "__file__", None)
        if name:
            path = Path(name).resolve()
            if path.suffix == ".py" and path.is_relative_to(ROOT):
                files.add(path)
    return {str(p.relative_to(ROOT)):benchmark.sha(p.read_bytes()) for p in sorted(files)}


def control_paths():
    directory = ROOT / "fixtures" / "quality_pair_holdout"
    nested = directory / "quality_pair_tasks.json"
    if nested.is_file():
        return nested, directory / "quality_pair_gold.json"
    return ROOT/"fixtures/quality_holdout_tasks.json", ROOT/"fixtures/quality_holdout_gold.json"


def evaluate(packet, tasks_path, gold_path, records):
    with patch.object(benchmark, "PACK", tasks_path), patch.object(benchmark, "GOLD", gold_path):
        return benchmark.score_answers(packet, {r["task_id"]:r["raw_answer"] for r in records})


def immutable_write(path, result):
    if path.is_file():
        raise FileExistsError(f"Existing study result is sealed: {path}. Use a separate output directory.")
    benchmark.dump(path,result)


def run_series(args):
    control = args.series == "control"
    defaults = control_paths() if control else (benchmark.PACK, benchmark.GOLD)
    tasks_path = (args.tasks or defaults[0]).resolve()
    gold_path = (args.gold or defaults[1]).resolve()
    output_dir = ROOT / "fixtures" / ("quality_pair_holdout" if control else "quality_pair_retest")
    output = (args.output or output_dir/"quality_pair_radar.json").resolve()
    qa = args.qa.resolve()
    # Protect the locked baseline even when a caller supplies an explicit path.
    if output == BASE_RESPONSE or benchmark.sha(BASE_RESPONSE.read_bytes()) != BASE_RESPONSE_HASH:
        raise ValueError("Historical baseline must remain unchanged.")
    if output.exists():
        raise FileExistsError(f"Use a new candidate output: {output}")
    packet = benchmark.read(tasks_path)
    jobs = {t["task_id"]:[] for t in packet["tasks"]}
    if len(jobs) != (2 if control else 4) or args.repeats < 3:
        raise ValueError("Wrong set size or insufficient repetitions")
    qa.mkdir(exist_ok=True, parents=True)
    ids = list(jobs)
    batch_times, module_hashes = [], {}
    for trial in range(args.repeats):
        start = time.perf_counter()
        order = ids[trial % len(ids):] + ids[:trial % len(ids)]
        for task_id in order:
            dest = qa / f"{task_id}.run{trial+1}.json"
            if dest.exists():
                raise FileExistsError(f"Run receipts must be new: {dest}")
            with tempfile.TemporaryDirectory(prefix="radar-candidate-") as directory:
                env = dict(os.environ, RADAR_DATA=directory, RADAR_LOCAL_DIR=str(Path(directory)/"no-model"), PYTHONDONTWRITEBYTECODE="1")
                started = time.perf_counter()
                subprocess.run([sys.executable,"-B",__file__,"one",str(tasks_path),task_id,str(dest)],env=env,check=True)
                row = benchmark.read(dest)
                row["process_seconds"] = time.perf_counter()-started
            row["replicate"] = trial+1
            for key, value in row.pop("loaded_module_sha256").items():
                if key in module_hashes and value != module_hashes[key]:
                    raise RuntimeError(f"Implementation changed between repetitions: {key}")
                module_hashes[key] = value
            jobs[task_id].append(row)
            benchmark.dump(dest,row)
        batch_times.append(time.perf_counter()-start)
    revision = subprocess.run(["git","rev-parse","HEAD"], cwd=ROOT, capture_output=True,text=True,check=True).stdout.strip()
    code_sha = benchmark.sha(json.dumps(module_hashes,sort_keys=True,separators=(",",":")).encode())
    rows = []
    for task_id, runs in jobs.items():
        row = dict(runs[0], code_sha256=code_sha, git_commit=revision,
                   repeats=[{k:v for k,v in r.items() if k != "raw_answer"} for r in runs],
                   median_repeat_s=statistics.median(r["seconds"] for r in runs),
                   stable_answers=len({r["answer_sha256"] for r in runs}) == 1)
        if not row["stable_answers"]:
            raise ValueError(f"{task_id}: unstable extraction")
        rows.append(row)
    result = dict(schema="paired-run/1", series=args.series, profile="Доработанный Radar FULL, клинические факты и описательные таблицы групп.",
                  git_commit=revision, code_sha256=code_sha, module_sha256=module_hashes, records=rows,
                  captured_at=benchmark.now(), model="Детерминированное досье", model_input=0,model_output=0,
                  batch_seconds=batch_times[0], batch_repetitions_seconds=batch_times,
                  task_timing_scope="От сохранения входного запроса до вычисления полного досье, архивного чтения и подготовки JSON в новом процессе после инициализации БД.",
                  batch_scope="Весь первый последовательный проход с отдельным процессом и БД для каждого задания.",
                  task_pack_sha256=benchmark.sha(tasks_path.read_bytes()), gold_sha256=benchmark.sha(gold_path.read_bytes()),
                  baseline_fixture_sha256=BASE_RESPONSE_HASH, scoring=evaluate(packet,tasks_path,gold_path,rows),
                  limitations=["Ретроспективный повтор заданий, использованных при разработке." if not control else
                               "Два отдельно замороженных контрольных исследования; выборки недостаточно для обобщения.",
                               "Описательная таблица групп не устанавливает эффект или безопасность отдельного компонента."])
    immutable_write(output,result)
    benchmark.dump(qa/"module-manifest.json",module_hashes)
    if benchmark.sha(BASE_RESPONSE.read_bytes()) != BASE_RESPONSE_HASH:
        raise ValueError("Historical baseline changed")
    print(args.series,code_sha,result["scoring"]["correct"],"/",result["scoring"]["total"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action",required=True)
    run = modes.add_parser("run")
    run.add_argument("series",choices=("development","control"))
    run.add_argument("--qa",type=Path,required=True)
    run.add_argument("--tasks",type=Path)
    run.add_argument("--gold",type=Path)
    run.add_argument("--output",type=Path)
    run.add_argument("--repeats",type=int,default=3)
    one = modes.add_parser("one",help=argparse.SUPPRESS)
    one.add_argument("tasks",type=Path)
    one.add_argument("task_id")
    one.add_argument("output",type=Path)
    args = parser.parse_args()
    if args.action == "run":
        run_series(args)
    else:
        packet = benchmark.read(args.tasks)
        task = next(t for t in packet["tasks"] if t["task_id"]==args.task_id)
        evidence = {}
        def encode(requested, card):
            result = candidate_answers(requested, card)
            data = next(c["registry_observations"] for c in card["clinical"] if c.get("nct") == requested["study_id"])
            evidence.update(schema=data["schema"], section_sha256=benchmark.sha(benchmark.compact(data).encode()),
                            scope=data["scope"], decision_eligible=data["decision_eligible"],
                            candidate_attribution=data["candidate_attribution"],
                            contrast_count=len(data["contrasts"]), safety_group_count=len(data["safety_groups"]))
            return result
        with patch.object(benchmark,"dossier_answers",encode):
            trial = benchmark.radar_trial(packet, task)
        trial["registry_observations_receipt"] = evidence
        trial["loaded_module_sha256"] = module_files()
        immutable_write(args.output, trial)


if __name__ == "__main__":
    main()

