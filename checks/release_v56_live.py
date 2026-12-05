"""Ordinary HTTP acceptance on an explicitly isolated, sealed v5.6 instance."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, Request
from zipfile import ZipFile
import argparse
import json
import os
import time
import uuid

CASES = {
    "olaparib_full": ("full", "Разбери исследование NCT02032823 при раке молочной железы. Какие исходы, побочные эффекты и статьи подтверждены для олапариба?", "NCT02032823"),
    "olaparib_fast": ("fast", "Разбери исследование NCT02032823 при раке молочной железы. Какие исходы, побочные эффекты и статьи подтверждены для олапариба?", "NCT02032823"),
    "til_full": ("full", "Разбери исследование NCT05768347 при раке мочевого пузыря. Какие результаты и публикации относятся к этому протоколу?", "NCT05768347"),
    "capivasertib_full": ("full", "Разбери препарат capivasertib при раке молочной железы. Покажи клинические источники и ограничения решения.", "NCT04305496"),
    "stopped_full": ("full", "Разбери исследование NCT03318523 при болезни Паркинсона. Проверь результаты и причину прекращения исследования cinpanemab.", "NCT03318523"),
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    tmp.replace(path)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--server", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--case", choices=CASES)
    cli.add_argument("--deadline", type=int, default=600)
    args = cli.parse_args()
    info = json.loads(args.server.read_bytes())
    home = args.server.resolve().parent
    data = Path(info["data"]).resolve()
    origin = urlsplit(info["url"])
    require(origin.scheme == "http" and origin.hostname == "127.0.0.1" and origin.port != 8926,
            "Only a private loopback port is permitted.")
    require(data == home / "data" and info.get("deploy_authorized") is False,
            "An isolated environment receipt is required.")
    require(not info.get("stage_dirty"), "Use a sealed candidate instance.")
    out = args.out.resolve()
    require(not out.is_relative_to(data), "Keep test artifacts outside runtime data.")
    os.umask(0o077)
    out.mkdir(parents=True, exist_ok=True)
    token = (data / "operator.token").read_text().strip()
    http = build_opener(ProxyHandler({}))
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json", "X-Radar-UI": "1"}

    def fetch(path, body=None, raw=False):
        encoded = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        with http.open(Request(info["url"] + "/api/" + path, data=encoded, headers=headers), timeout=45) as response:
            payload = response.read()
            return payload if raw else json.loads(payload)

    def api(op, body):
        return fetch("science/" + op, body)

    def wait(op, ident):
        until = time.monotonic() + args.deadline
        while time.monotonic() < until:
            row = api(op, {"id": ident})
            if row.get("state") in {"done", "partial", "error"}:
                require(row["state"] == "done", op + " did not complete successfully: " + ident)
                return row
            time.sleep(1)
        raise TimeoutError("An existing submission is still active; resume the same case ID.")

    cases = [args.case] if args.case else list(CASES)
    for name in cases:
        mode, question, nct = CASES[name]
        dest = out / (name + ".json")
        if dest.exists():
            record = json.loads(dest.read_bytes())
            require(record["candidate"] == info["sha"] and record["question"] == question and record["mode"] == mode and record.get("data") == str(data), "Saved case belongs to another input, environment or version.")
            require((data / "questions" / (record["id"] + ".json")).is_file(), "Saved case ID is absent from this private environment.")
            if record.get("valid"):
                print(json.dumps({"case": name, "id": record["id"], "resumed_completed": True}), flush=True)
                continue
        else:
            ident = api("ask/submit", {"question": question, "speed": mode, "pages_full": False})["id"]
            record = dict(case=name, id=ident, question=question, mode=mode,
                          candidate=info["sha"], data=str(data), submitted=time.time(), valid=False)
            write(dest, record)
        ident = record["id"]
        print(json.dumps({"case": name, "id": ident, "state": "checking"}), flush=True)
        question_data = wait("ask/read", ident)
        require(bool(question_data.get("items")), "Explicit control query has no source records.")
        ledger = wait("decisions/status", ident)
        require(ledger["done"] == ledger["total"] and not ledger.get("failures"), "Not all candidates reached a dossier.")
        folder = out / name
        folder.mkdir(exist_ok=True)
        write(folder / "question.json", question_data)
        write(folder / "status.json", ledger)
        cards = [api("decisions/card", {"id": ident, "key": row["key"]}) for row in ledger["rows"]]
        for card in cards:
            write(folder / (card["key"] + ".json"), card)
        require(any(nct in c["ncts"] for c in cards), "Requested protocol missing from all dossiers.")
        require(all(c.get("research_plan", {}).get("mode") == mode for c in cards), "Wrong FAST/FULL trace.")
        require(all(c.get("version") == "v5.6" for c in cards), "Fresh dossier has an old release version.")
        if mode == "full":
            require(all(c["research_plan"]["steps"] for c in cards), "FULL did not execute its research steps.")
        else:
            require(all(c["research_plan"]["status"] == "skipped" for c in cards), "FAST unexpectedly ran FULL deepening.")
        inventory = fetch("source-inventory?question_id=" + ident)
        scoped = inventory["query"]
        require(scoped["unique_trials"] == len({x["nct"] for x in question_data["items"] if x.get("nct")}),
                "NCT denominator differs from query records.")
        require(scoped["product_dossiers"] == ledger["total"], "Dossier denominator differs from completed ledger.")
        events = question_data.get("event_ledger", question_data["items"])
        require(scoped["dated_events"] == len({row["event_id"] for row in events if row.get("event_id")}),
                "Event denominator differs from the event ledger.")
        require(scoped["action_counts"] == ledger["counts"] and sum(ledger["counts"].values()) == ledger["done"],
                "Action counts differ from the dossier ledger.")
        write(folder / "source-inventory.json", inventory)
        exported = api("decisions/export", {"id": ident})
        require(exported["count"] == len(cards) and all(c["name"].casefold() in exported["html"].casefold() for c in cards),
                "Export omits a completed dossier.")
        (folder / "report.html").write_text(exported["html"])
        handoff = api("ask/deep-research-handoff", {"id": ident, "key": cards[0]["key"]})
        require(handoff["mode"] == "manual" and token not in str(handoff) and ".ts.net" not in str(handoff),
                "Research handoff includes private credentials or local links.")
        write(folder / "handoff.json", handoff)
        if name == "olaparib_full":
            olap = next(c for c in cards if c["name"].casefold() == "olaparib")
            clinical = olap["quantitative_analysis"]["clinical"]
            risks = {(r["arm"].casefold(), r["affected"], r["at_risk"]) for r in clinical["risks"] if r["study"] == nct}
            require({("olaparib", 79, 911), ("placebo", 79, 904)} <= risks, "OlympiA safety source changed or did not reach dossier.")
            delta = next(x for x in clinical["differences"] if x["study"] == nct)
            require(abs(delta["difference_pp"] - (100*79/911-100*79/904)) < 1e-8, "Risk difference does not reproduce.")
            require(delta["ci95_pp"][0] < 0 < delta["ci95_pp"][1], "Unexpected risk interval.")
            payload = {"id": ident, "key": olap["key"]}
            before = api("decisions/economics", dict(payload, inputs={"BASE": {"price": 40000}}))
            after = api("decisions/economics", dict(payload, inputs={"BASE": {"price": 30000}}))
            require(before["metrics"]["base_packs"] == after["metrics"]["base_packs"] == 570,
                    "Price change affected physical consumption.")
            require(before["metrics"]["base_revenue"] == 22800000 and after["metrics"]["base_revenue"] == 17100000,
                    "Conditional price sensitivity failed.")
            require(before["approval"] is False and after["approval"] is False, "Illustrative economics admitted a decision.")
            write(folder / "conditional-price-change.json", {"illustrative": True, "before": before, "after": after})
        if name == "til_full":
            til = next(c for c in cards if nct in c["ncts"] and c["modality"] == "cell")
            numeric = til["quantitative_analysis"]["clinical"]
            protocol = next(p for p in numeric["protocols"] if p["nct"] == nct)
            require(protocol["enrollment"] == 9, "TIL actual enrollment changed or was lost.")
            scenario = next(p for p in numeric["design_scenarios"] if p["study"] == nct)
            require(scenario["observed_events"] is None and scenario["assumed_events"] == 0 and
                    scenario["assumed_evaluable"] == 9 and
                    abs(scenario["upper95_percent"] - 100*(1-.05**(1/9))) < 1e-8,
                    "Unknown TIL safety was confused with observed zero events.")
        if name == "stopped_full":
            stopped = next((c for c in cards if c["name"].casefold() in {"biib054", "cinpanemab"}), None)
            require(stopped is not None, "Stopped candidate identity was lost.")
            clinical = next((s for s in stopped["clinical"] if s["nct"] == nct), {})
            reason = clinical.get("why_stopped", "").casefold()
            require(clinical.get("status_trial") == "TERMINATED" and "primary outcome" in reason and
                    "cinpanemab" in reason and ("did not meet" in reason or "discontinued" in reason),
                    "The specific registry termination reason was lost.")
            require(stopped["context"]["stopped"] and stopped["triage"]["bucket"] == "hold" and
                    stopped["policy"]["implementation"]["allowed"] is False, "Stopped candidate received a permissive decision.")
        if name == "capivasertib_full":
            require(question_data.get("profiles") and any(p["id"] == "capivasertib" for p in question_data["profiles"]),
                    "Named FULL lost the pre-existing curated dossier.")
            body = {"asset_id": "capivasertib", "request_id": "v56-private-" + uuid.uuid4().hex}
            export = api("export/create", body)
            require(api("export/create", body)["id"] == export["id"], "Export retry was not idempotent.")
            binary = fetch("exports/" + export["id"] + "/zip", raw=True)
            require(sha256(binary).hexdigest() == export["sha256"], "ZIP digest mismatch.")
            with ZipFile(BytesIO(binary)) as archive:
                require(archive.testzip() is None, "ZIP is corrupt.")
                require("dossier.html" in archive.namelist(), "ZIP omits dossier HTML.")
            (folder / "dossier.zip").write_bytes(binary)
            record["zip_sha256"] = export["sha256"]
        record.update(valid=True, finished=time.time(), elapsed_seconds=round(time.time()-record["submitted"], 3),
                      items=len(question_data["items"]), dossiers=len(cards), input_hash=ledger["hash"],
                      source_health=ledger.get("source_health"), inventory=scoped,
                      rows=[{k: row.get(k) for k in ("key", "name", "bucket", "research_depth")} for row in ledger["rows"]],
                      export_sha256=sha256(exported["html"].encode()).hexdigest())
        write(dest, record)
        print(json.dumps({"case": name, "id": ident, "dossiers": len(cards), "valid": True}), flush=True)
    all_cases = []
    for name, (mode, question, _) in CASES.items():
        saved = out / (name + ".json")
        if not saved.is_file():
            continue
        row = json.loads(saved.read_bytes())
        require(row.get("case") == name and row.get("candidate") == info["sha"] and
                row.get("data") == str(data) and row.get("mode") == mode and
                row.get("question") == question and
                (data / "questions" / (row["id"] + ".json")).is_file(),
                "An aggregate case belongs to another input, environment or version: " + name)
        all_cases.append(row)
    pair_files = [out / (name + ".json") for name in ("olaparib_full", "olaparib_fast")]
    if all(p.is_file() for p in pair_files):
        full, fast = [json.loads(p.read_bytes()) for p in pair_files]
        if full.get("valid") and fast.get("valid"):
            left = {r["key"]: r for r in full["rows"]}
            right = {r["key"]: r for r in fast["rows"]}
            pair = dict(candidate=info["sha"], full=full["id"], fast=fast["id"],
                        input_hash_equal=full["input_hash"] == fast["input_hash"],
                        candidate_keys_equal=left.keys() == right.keys(),
                        buckets_changed=[key for key in left.keys() & right.keys() if left[key]["bucket"] != right[key]["bucket"]],
                        note="One paired execution checks mode behavior; it does not establish general FAST/FULL equivalence.")
            write(out / "fast-full-pair.json", pair)
            require(pair["input_hash_equal"] and pair["candidate_keys_equal"], "FAST/FULL inputs are not identical.")
    write(out / "receipt.json", dict(candidate=info["sha"], cases=len(all_cases),
                                    valid=len(all_cases) == len(CASES) and all(x.get("valid") for x in all_cases),
                                    ids={x["case"]: x["id"] for x in all_cases}))


if __name__ == "__main__":
    main()
