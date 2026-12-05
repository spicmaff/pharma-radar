"""Paired, source-cited extraction on small public clinical registry packets.

The scorer does not call the product or a model. The Radar profile runs in a
fresh directory for every trial. No raw registry field or answer key is used by
the serializer that communicates the completed dossier in the requested schema.
"""
import argparse
from collections import Counter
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
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PACK = ROOT / "fixtures" / "quality_pair_tasks.json"
GOLD = ROOT / "fixtures" / "quality_pair_gold.json"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def prompt(instructions, task):
    return instructions + "\n\n" + compact(task) + "\n"


def canonical_source(value, relative_slashes=True):
    """Treat equivalent JSONPath / JSON Pointer field or array syntax as the same locator."""
    if not isinstance(value, str):
        return None
    s = value.strip().strip("`").strip()
    if s.startswith(("/", "#/")) or relative_slashes and "/" in s:
        s = s.lstrip("#/").replace("/", ".")
    s = s.removeprefix("$.").removeprefix("record.")
    s = re.sub(r"""\[['"]([A-Za-z]\w*)['"]\]""", r".\1", s)
    s = re.sub(r"\.(\d+)(?=\.|$)", r"[\1]", s)
    return s


def same_value(left, right):
    if isinstance(right, list):
        return isinstance(left, list) and len(left) == len(right) and all(same_value(a, b) for a, b in zip(left, right))
    if type(right) in (float, int):
        return type(left) in (float, int) and math.isfinite(left) and math.isclose(left, right, rel_tol=0, abs_tol=1e-8)
    return type(left) is type(right) and left == right


def semantic_value(task, key, value, expected):
    """Post-capture representation review, identical for all profiles; never infer a missing value."""
    if same_value(value, expected):
        return True
    if isinstance(expected, list):
        if not isinstance(value, dict):
            return False
        sets = (("estimate", "lower", "upper"), ("paramValue", "ciLowerLimit", "ciUpperLimit")) if key.startswith("estimate") else (
            (("affected", "at_risk"), ("seriousNumAffected", "seriousNumAtRisk")) if key.startswith("safety") else
            (("count", "type"),) if key == "enrollment" else ())
        for keys in sets:
            if set(value) == set(keys):
                return same_value([value[k] for k in keys], expected)
        return False
    if not key.startswith("scope") or not isinstance(value, dict) or set(value) - {"type","object","group","groups","composition"}:
        return False
    declared = [value[k] for k in ("type","object") if k in value]
    if not declared or any(v != expected for v in declared):
        return False
    ids = re.findall(r"OG\d+", task["questions"][key])
    if not ids:
        return False
    measure = task["record"]["resultsSection"]["outcomeMeasuresModule"]["outcomeMeasures"][0]
    groups = {g["id"]:g["title"] for g in measure["groups"]}
    if "group" in value and value["group"] != ids[0]:
        return False
    if "groups" in value:
        provided = value["groups"]
        if not isinstance(provided, dict) or set(provided) != set(ids) or any(groups.get(k) != name for k,name in provided.items()):
            return False
    if "composition" in value:
        relevant = next((a for a in task["record"]["protocolSection"]["armsInterventionsModule"]["armGroups"]
                         if a["label"] == groups.get(ids[0])), None)
        if relevant is None or not isinstance(value["composition"], list):
            return False
        names = {name.split(": ",1)[-1].casefold() for name in relevant["interventionNames"]}
        provided = value["composition"]
        if not all(isinstance(n,str) for n in provided) or sorted(n.casefold() for n in provided) != sorted(names):
            return False
    return True


def whole_groups_proves_regimen(task, key, expected, locator):
    # A two-row table can support a scope claim if it names the candidate AND a
    # documented co-intervention in that arm. Vague parent modules do not qualify.
    if not key.startswith("scope") or expected != "regimen":
        return False
    path = "resultsSection.outcomeMeasuresModule.outcomeMeasures[0].groups"
    if locator != path:
        return False
    ids = re.findall(r"OG\d+", task["questions"][key])
    module = task["record"].get("resultsSection", {}).get("outcomeMeasuresModule", {})
    outcomes = module.get("outcomeMeasures", [])
    groups = {g["id"]:g["title"].casefold() for g in outcomes[0]["groups"]} if outcomes else {}
    if len(ids) != 2 or set(ids) != set(groups):
        return False
    target = task["candidate"].casefold()
    title = groups[ids[0]]
    arms = task["record"]["protocolSection"]["armsInterventionsModule"]["armGroups"]
    return target in title and any(target in names and any(n != target and n in title for n in names)
                                   for names in ({n.split(": ",1)[-1].casefold() for n in a["interventionNames"]} for a in arms))


def decode(raw):
    if not isinstance(raw, str):
        return {}, False, "response_not_text"
    def unique(pairs):
        data = {}
        for k, v in pairs:
            if k in data:
                raise ValueError("duplicate keys")
            data[k] = v
        return data
    text = raw.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S | re.I)
    original = fence.group(1) if fence else text
    try:
        result = json.loads(original, object_pairs_hook=unique)
        if isinstance(result, dict):
            return result, fence is None, None
    except (ValueError, RecursionError):
        pass
    # Extra framing and a final comma do not change a value or its locator. Do
    # not choose between multiple possible answers, add absent fields or repair
    # nontrivial JSON syntax. Guard quoted strings when removing a final comma.
    tidy = re.sub(r'"(?:\\.|[^"\\])*"|,\s*(?=[}\]])',
                  lambda m: m[0] if m[0].startswith('"') else '', original)
    decoder = json.JSONDecoder(object_pairs_hook=unique)
    candidates = []
    pos = 0
    while (start := tidy.find("{", pos)) >= 0:
        try:
            candidate, end = decoder.raw_decode(tidy, start)
        except (ValueError, RecursionError):
            pos = start + 1
            continue
        if isinstance(candidate, dict) and "task_id" in candidate and "answers" in candidate:
            candidates.append(candidate)
        pos = end
    if len(candidates) == 1:
        return candidates[0], False, "noncanonical_json"
    return {}, False, "ambiguous_json" if candidates else "unreadable_json"


def axis(key):
    if key.startswith("scope"):
        return "attribution"
    if key.startswith("estimate"):
        return "estimate"
    if key.startswith("safety"):
        return "safety"
    return "registry"


def score_case(task, response, rubric):
    if set(task["questions"]) != set(rubric):
        raise ValueError("Rubric does not cover the task")
    item, clean, error = decode(response)
    answers = item.get("answers")
    matched_id = item.get("task_id") == task["task_id"]
    # A missing formatting key is unambiguous in an individually bound prompt/file.
    # An explicit ID from a different case cannot establish the requested study.
    id_conflict = item.get("task_id") not in (task["task_id"], None)
    if not isinstance(answers, dict) and item and set(item) <= set(task["questions"]):
        answers = item
    structure = not id_conflict and isinstance(answers, dict)
    if not structure:
        answers = {}
    fields = []
    for key in task["questions"]:
        expected = rubric[key]
        answer = answers.get(key)
        supplied = isinstance(answer, dict) and "value" in answer and "source" in answer
        answer = answer if isinstance(answer, dict) else {}
        strict_value = supplied and same_value(answer["value"], expected["value"])
        value = supplied and semantic_value(task, key, answer["value"], expected["value"])
        locator = canonical_source(answer.get("source"))
        strict_source = supplied and locator in expected["sources"]
        table_evidence = supplied and whole_groups_proves_regimen(task, key, expected["value"], locator)
        source = strict_source or table_evidence
        initial_source = supplied and canonical_source(answer["source"], relative_slashes=False) in expected["sources"]
        literal_source = supplied and answer.get("source") in expected["sources"]
        confirmed_absence = supplied and expected["value"] is None and value and source
        explicit_unjustified_abstention = supplied and answer.get("value") is None and not confirmed_absence
        abstained = not supplied or explicit_unjustified_abstention
        fields.append(dict(key=key, axis=axis(key), value_ok=value, source_ok=source, correct=value and source,
                           semantic_correct=value and source, strict_value_ok=strict_value, strict_source_ok=strict_source,
                           strict_correct=strict_value and strict_source, semantic_table_source=table_evidence,
                           initial_correct=strict_value and initial_source, literal_correct=strict_value and literal_source, abstained=abstained,
                           confirmed_absence=confirmed_absence, explicit_unjustified_abstention=explicit_unjustified_abstention,
                           missing=not supplied, actual_value=answer.get("value"), actual_source=answer.get("source"),
                           expected_value=expected["value"], accepted_sources=expected["sources"]))
    extra = sorted(answers.keys() - rubric.keys())
    return dict(task_id=task["task_id"], correct=sum(x["correct"] for x in fields), total=len(fields),
                value_correct=sum(x["value_ok"] for x in fields), source_correct=sum(x["source_ok"] for x in fields),
                semantic_correct=sum(x["semantic_correct"] for x in fields), strict_correct=sum(x["strict_correct"] for x in fields),
                strict_value_correct=sum(x["strict_value_ok"] for x in fields), strict_source_correct=sum(x["strict_source_ok"] for x in fields),
                initial_correct=sum(x["initial_correct"] for x in fields), literal_correct=sum(x["literal_correct"] for x in fields),
                abstained=sum(x["abstained"] for x in fields), missing=sum(x["missing"] for x in fields),
                confirmed_absence=sum(x["confirmed_absence"] for x in fields),
                explicit_unjustified_abstention=sum(x["explicit_unjustified_abstention"] for x in fields),
                format_ok=bool(structure and matched_id and isinstance(item.get("answers"), dict) and clean
                               and not extra and not any(x["missing"] for x in fields)),
                format_error=error, extra_keys=extra, fields=fields)


def score_answers(packet, raw_answers):
    gold = read(GOLD)
    cases = [score_case(t, raw_answers.get(t["task_id"], ""), gold["records"][t["task_id"]]) for t in packet["tasks"]]
    groups = {}
    for case in cases:
        for field in case["fields"]:
            counts = groups.setdefault(field["axis"], dict(correct=0, total=0, value_correct=0, source_correct=0, strict_correct=0))
            counts["total"] += 1
            counts["correct"] += field["correct"]
            counts["value_correct"] += field["value_ok"]
            counts["source_correct"] += field["source_ok"]
            counts["strict_correct"] += field["strict_correct"]
    summary = {k:sum(c[k] for c in cases) for k in ("correct", "total", "value_correct", "source_correct",
                                                        "semantic_correct", "strict_correct", "strict_value_correct", "strict_source_correct",
                                                        "initial_correct", "literal_correct", "abstained", "missing",
                                                        "confirmed_absence", "explicit_unjustified_abstention")}
    return dict(schema="paired-score/2", review_timing="После просмотра ответов, одинаковые правила для всех трёх профилей; исходный эталон сохранён.",
                task_pack_sha256=sha(PACK.read_bytes()), gold_sha256=sha(GOLD.read_bytes()),
                by_axis=groups, cases=cases, **summary)


def write_prompts(packet, output):
    output.mkdir(parents=True, exist_ok=True)
    for task in packet["tasks"]:
        (output / (task["task_id"] + ".txt")).write_text(prompt(packet["instructions"], task), encoding="utf-8")

def dossier_answers(task, card):
    """Serialize only facts communicated by the normal product. Never consult the key or the input source record."""
    nct = task["study_id"]
    clinical = next(c for c in card["clinical"] if c.get("nct") == nct)
    scope = clinical.get("arm_scope") or {}
    study = next(s for s in card["evidence"]["studies"] if s["nct"] == nct)
    claims = [c for c in card["evidence"]["claims"] if c["study"] == nct]
    primary = clinical["primary"]
    no_results = not primary and any("публикация результатов не подтверждена" in l.casefold()
                                     for l in clinical.get("limitations", []))
    status_path = "protocolSection.statusModule."
    design_path = "protocolSection.designModule."
    arms_path = "protocolSection.armsInterventionsModule.armGroups"
    ae_path = "resultsSection.adverseEventsModule"
    response = {}
    def answer(value=None, source=None):
        return {"value": value, "source": source}

    for key, question in task["questions"].items():
        result = answer()
        if key.startswith(("scope", "estimate")):
            pair = re.findall(r"OG\d+", question)
            matches = [c for c in claims if c["kind"] == "contrast" and
                       (not pair or c["value"]["group_ids_in_source_order"] == pair)]
            if len(matches) == 1:
                claim = matches[0]
                v = claim["value"]
                if key.startswith("scope"):
                    ids = [i for i, a in enumerate(scope.get("arms", [])) if a["name"] == v["candidate_arm"]]
                    if len(ids) == 1:
                        result = answer({"candidate": "single_asset", "regimen": "regimen"}[claim["scope"]],
                                        f"{arms_path}[{ids[0]}].interventionNames")
                elif v["interval_valid"]:
                    result = answer([float(v[k]) for k in ("estimate", "ci_low", "ci_high")], claim["source"]["locator"])
            elif key.startswith("estimate") and len(primary) == 1 and primary[0].get("analysis_count") == 0:
                result = answer(None, primary[0]["source_path"] + ".analyses")
        elif key.startswith("safety"):
            sae = clinical["safety"]
            groups = [(g, cat) for cat in ("groups", "regimen_groups", "reference_groups") for g in sae.get(cat, [])]
            named = [(g, cat) for g, cat in groups if g.get("title") and g["title"].casefold() in question.casefold()]
            if not named and key in ("safety_test", "safety_control"):
                named = [(g, cat) for g, cat in groups if (cat == "reference_groups") == (key == "safety_control")]
            if len(named) == 1:
                g = named[0][0]
                if all(type(g.get(k)) is int for k in ("seriousNumAffected", "seriousNumAtRisk")):
                    result = answer([g["seriousNumAffected"], g["seriousNumAtRisk"]], g["source_path"])
            elif no_results:
                result = answer(None, ae_path)
        elif key == "phases" and study.get("phase"):
            result = answer(study["phase"].split(" / "), design_path + "phases")
        elif key == "status" and study.get("status"):
            result = answer(study["status"], status_path + "overallStatus")
        elif key == "reason" and study.get("why_stopped"):
            result = answer(study["why_stopped"], status_path + "whyStopped")
        elif key == "updated" and study.get("source_version"):
            result = answer(study["source_version"], status_path + "lastUpdatePostDateStruct.date")
        elif key == "results_date" and no_results:
            result = answer(None, status_path + "resultsFirstPostDateStruct")
        elif key == "enrollment":
            n = clinical.get("enrollment")
            if n is not None and f"Плановый набор {n}." in clinical.get("text", ""):
                result = answer([n, "ESTIMATED"], design_path + "enrollmentInfo")
        response[key] = result
    return {"task_id": task["task_id"], "answers": response}


def radar_trial(packet, task):
    from contextlib import ExitStack
    import io
    from unittest.mock import patch
    import uuid

    import decision_clinic
    import decision_hub
    import query_engine
    import query_live
    import store

    # 'one' is an internal worker: never silently open an existing live database.
    data_dir = os.environ.get("RADAR_DATA")
    if not data_dir or not Path(data_dir).is_dir() or any(Path(data_dir).iterdir()):
        raise ValueError("one requires an explicitly allocated empty RADAR_DATA directory")
    store.init()
    calls = Counter()
    unexpected = []
    def network(event, args):
        if event == "socket.connect":
            unexpected.append("network")
            raise RuntimeError("offline")
        if event == "subprocess.Popen":
            unexpected.append("subprocess")
            raise RuntimeError("no model subprocess in this profile")
    sys.addaudithook(network)

    registry_bytes = compact(task["record"]).encode("utf-8")
    nct = task["study_id"]
    candidate = task["candidate"]
    study_url = "https://clinicaltrials.gov/study/" + nct
    endpoint = "https://clinicaltrials.gov/api/v2/studies/" + nct
    def registry(req, *args, **kwargs):
        if getattr(req, "full_url", None) != endpoint:
            unexpected.append("nonpacket_provider")
            raise ValueError("request outside frozen study")
        calls["frozen_registry_reads"] += 1
        return io.BytesIO(registry_bytes)
    def papers(*args, scope=None):
        calls["unavailable_literature_adapter"] += 1
        return dict(decision_hub.failed("Фиксированный пакет не включает литературу."), term=args[0], papers=[])
    def index():
        calls["unavailable_industry_adapter"] += 1
        return None, None
    def model(*args, **kwargs):
        calls["llm_calls"] += 1
        raise RuntimeError("offline no-model profile")

    ident = uuid.uuid4().hex
    p = task["record"]["protocolSection"]
    status = p["statusModule"]
    terms = [v for v in p["armsInterventionsModule"]["interventions"] if v["name"] == candidate]
    if len(terms) != 1:
        raise ValueError("one named intervention per measurement")
    kind = query_live._kind(terms[0]) or "unknown"
    item = dict(nct=nct, name=candidate, title=p["identificationModule"].get("briefTitle") or nct,
                kind=kind, interventions=[candidate], countries=[], date=status["lastUpdatePostDateStruct"]["date"],
                status=status["overallStatus"], phase=" / ".join(p["designModule"]["phases"]),
                source="ClinicalTrials.gov", url=study_url, date_basis="lastUpdatePostDateStruct",
                event="trial_update", source_version=status["lastUpdatePostDateStruct"]["date"], priority=3)
    query = dict(id=ident, question=prompt(packet["instructions"], task), params=dict(end=task["as_of"]),
                 items=[item], speed="full", state="done", created=store.now())
    def counted(name, fn):
        def call(*args, **kwargs):
            calls[name] += 1
            return fn(*args, **kwargs)
        return call

    with ExitStack() as stack:
        import decision_policy_v2
        import review14
        for mod, key in ((decision_hub, "dispatch"), (decision_hub, "run"), (decision_hub, "make"),
                         (decision_clinic, "summarize"), (decision_policy_v2, "evaluate"), (review14, "review")):
            stack.enter_context(patch.object(mod, key, counted(mod.__name__ + "." + key, getattr(mod, key))))
        for target, new in (("urllib.request.urlopen", registry), ("decision_hub.searchpapers", papers),
                            ("decision_industry._index", index), ("decision_industry._orange", index),
                            ("query_engine.model", model)):
            stack.enter_context(patch(target, new))
        start_at = now()
        started = time.perf_counter_ns()
        query_engine.save(query)
        result = decision_hub.dispatch("status", {"id": ident})
        if decision_hub.JOBS.get(ident):
            decision_hub.JOBS[ident].result(timeout=60)
        report = decision_hub.dispatch("report", {"id": ident})
        if (report["status"]["state"] != "done" or report["status"]["done"] != 1
                or len(report["cards"]) != 1 or unexpected or calls["frozen_registry_reads"] != 1):
            raise ValueError(("incomplete or unexpected trial", report["status"], unexpected, dict(calls)))
        card = decision_hub.dispatch("card", {"id": ident, "key": report["cards"][0]["key"]})
        if card != report["cards"][0]:
            raise ValueError("archive readback differs")
        raw = compact(dossier_answers(task, card))
        seconds = (time.perf_counter_ns() - started) / 1e9
        end_at = now()
    for name in ("llm_calls", "network_calls", "frozen_registry_reads", "unavailable_literature_adapter",
                 "unavailable_industry_adapter"):
        calls.setdefault(name, 0)
    return dict(task_id=task["task_id"], raw_answer=raw, answer_sha256=sha(raw.encode()),
                prompt_sha256=sha(prompt(packet["instructions"], task).encode()), packet_record_sha256=sha(registry_bytes),
                seconds=seconds, started_at=start_at, captured_at=end_at, model_input=0, model_output=0,
                input_chars=len(query["question"]), input_bytes=len(query["question"].encode()),
                output_chars=len(raw), output_bytes=len(raw.encode()),
                calls=dict(calls), cache="Новый процесс и пустая БД в каждом повторе; исходный ответ открывается из фиксированного пакета.",
                application_version=decision_hub.VERSION, dossier_trace_sha256=card["trace"]["hash"],
                source_id=nct, source_record_count=report["status"]["records"], dossier_count=report["status"]["done"])


def run_radar(packet, output, qa, repeats):
    qa.mkdir(parents=True, exist_ok=True)
    jobs = {task["task_id"]: [] for task in packet["tasks"]}
    ids = list(jobs)
    batch_times = []
    for trial in range(repeats):
        batch_started = time.perf_counter()
        order = ids[trial % len(ids):] + ids[:trial % len(ids)]
        for task_id in order:
            with tempfile.TemporaryDirectory(prefix="pair-radar-") as directory:
                dest = qa / f"{task_id}.run{trial+1}.json"
                env = dict(os.environ, RADAR_DATA=directory, RADAR_LOCAL_DIR=str(Path(directory) / "no-model"),
                           PYTHONDONTWRITEBYTECODE="1")
                start = time.perf_counter()
                subprocess.run([sys.executable, "-B", __file__, "one", task_id, str(dest.resolve())], check=True, env=env)
                row = read(dest)
                row["process_seconds"] = time.perf_counter() - start
                row["replicate"] = trial + 1
                dump(dest, row)
                jobs[task_id].append(row)
        batch_times.append(time.perf_counter() - batch_started)
    rows = []
    for task_id, runs in jobs.items():
        first = dict(runs[0])
        first["repeats"] = [{k: v for k, v in r.items() if k != "raw_answer"} for r in runs]
        first["median_repeat_s"] = statistics.median(r["seconds"] for r in runs)
        first["stable_answers"] = len({r["answer_sha256"] for r in runs}) == 1
        if not first["stable_answers"]:
            raise ValueError(f"{task_id}: unexpected nondeterminism")
        rows.append(first)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    profile = ("Radar FULL для указанного NCT и вмешательства. Запрос проходит через обычную очередь построения досье, "
               "отчёт и повторное чтение архивной карточки. Клинический вход — предоставленная запись реестра.")
    import platform
    code_files = ("checks/quality_pair_benchmark.py", "decision_hub.py", "decision_clinic.py", "clinical_arm_scope.py",
                  "dossier_evidence.py", "review14.py", "decision_policy_v2.py", "decision_audit.py", "query_engine.py")
    hashes = {p:sha((ROOT / p).read_bytes()) for p in code_files}
    result = dict(schema="paired-run/1", profile=profile, records=rows, captured_at=now(),
                  model="Детерминированное клиническое досье", git_commit=commit, python=platform.python_version(),
                  module_sha256=hashes,
                  task_pack_sha256=sha(PACK.read_bytes()), gold_sha256=sha(GOLD.read_bytes()),
                  prompt_sha256={r["task_id"]:r["prompt_sha256"] for r in rows},
                  batch_seconds=batch_times[0], batch_repetitions_seconds=batch_times,
                  batch_scope="Фактическое время первого последовательного прохода по четырём задачам, включая запуск процессов, БД и сохранение результатов.",
                  task_timing_scope="После инициализации новой БД: от сохранения входного запроса до вычисления полного досье, архивного чтения и подготовки JSON.",
                  model_input=0, model_output=0, selectors="Поля ответа читаются из готового досье. Группы выбираются по идентификаторам из вопроса. Для фазы, статуса, численности и даты сериализатор указывает стандартное поле реестра.",
                  limitations=["Четыре ретроспективных исследования ранее использованы в регрессионной проверке. Независимая выборка для валидации ещё нужна.",
                               "Оценка относится к фактам из выданной записи. Открытый поиск, лицензирование, цены и охват рынка требуют отдельной проверки.",
                               "Литературные и отраслевые источники отключены. Локальные экономические модули не получают баллов.",
                               "Если строгое сопоставление групп потеряло существующий показатель, поле получает ноль."],
                  scoring=score_answers(packet, {r["task_id"]:r["raw_answer"] for r in rows}))
    dump(output, result)
    print(f'{result["scoring"]["correct"]}/{result["scoring"]["total"]} complete answers in {repeats} passes')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    prompts = modes.add_parser("prompts")
    prompts.add_argument("output", type=Path)
    score = modes.add_parser("score")
    score.add_argument("output", type=Path)
    score.add_argument("responses", type=Path, nargs=4, help="Four UTF-8 raw replies, ordered T1 through T4.")
    radar = modes.add_parser("radar")
    radar.add_argument("output", type=Path)
    radar.add_argument("--qa", type=Path, required=True)
    radar.add_argument("--repeats", type=int, default=3)
    job = modes.add_parser("one", help=argparse.SUPPRESS)
    job.add_argument("task_id")
    job.add_argument("output", type=Path)
    args = parser.parse_args()
    packet = read(PACK)
    if args.action == "prompts":
        write_prompts(packet, args.output)
    elif args.action == "score":
        raw = {t["task_id"]:path.read_text(encoding="utf-8") for t, path in zip(packet["tasks"], args.responses)}
        result = score_answers(packet, raw)
        dump(args.output, result)
        print(f'{result["correct"]}/{result["total"]} complete answers including source')
    elif args.action == "one":
        task = next(t for t in packet["tasks"] if t["task_id"] == args.task_id)
        dump(args.output, radar_trial(packet, task))
    elif args.action == "radar":
        if not 3 <= args.repeats <= 20:
            parser.error("--repeats must be between 3 and 20")
        run_radar(packet, args.output, args.qa, args.repeats)


if __name__ == "__main__":
    main()
