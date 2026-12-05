"""Prepare one isolated UI fixture from registry replay + labelled assumptions.

No production copy or live source query. Uses the existing public-registry
replay harness and real commercial/lab operators. Never clinical validation.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    data, output = args.data.resolve(), args.output.resolve()
    cycle = ROOT.parent.resolve()
    if not data.is_relative_to(cycle / "runtime") or not output.is_relative_to(cycle / "qa"):
        ap.error("Use only this cycle's isolated runtime and qa paths")
    data.mkdir(parents=True, exist_ok=True)
    temp = cycle / "runtime" / "fixture-temp"
    temp.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(temp)
    os.environ.update(RADAR_DATA=str(data), RADAR_FACTORY=str(data / "factory"),
                      RADAR_RESEARCH_NETWORK="0", RADAR_AUTO_RUN="0")
    from test_release_quantitative_v56 import ReleaseQuantitativeReplay
    from commercial_examples import synthetic_case
    import commercial_bridge
    import decision_hub
    import decision_audit
    import execution_summary
    import unified_decision

    harness = ReleaseQuantitativeReplay()
    harness.setUp()
    try:
        run_id, _, _ = harness.replay("NCT02032823", "Olaparib")
        folder = harness.data / "decisions-v5" / run_id
        status = json.loads((folder / "status.json").read_text())
        key = status["rows"][0]["key"]
        card_path = folder / (key + ".json")
        card = json.loads(card_path.read_text())
        card["ui_fixture"] = "Offline public registry replay plus synthetic economic assumptions; UI engineering only"
        card["lab_required_methods"] = ["M20"]
        case = synthetic_case()
        case["scope"] = commercial_bridge.scope_for_card(card)
        card = commercial_bridge.attach(card, case)
        card = unified_decision.finalize_card(card)
        card["trace"] = decision_hub.trace(card)
        card = decision_hub.seal_research_trace(card)
        checked = decision_audit.replay(deepcopy(card))
        summary = execution_summary.build_execution_summary(checked)
        if summary["counts"]["completed"] < 1 or summary["counts"]["open"] < 1:
            raise AssertionError("Fixture must contain both executed and open obligations")
        card_path.write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n")
        question_path = harness.data / "questions" / (run_id + ".json")
        question = json.loads(question_path.read_text())
        question["question"] = "Проверка интерфейса: сохранённый реестр Olaparib и условные экономические данные"
        question_path.write_text(json.dumps(question, ensure_ascii=False, indent=2) + "\n")
        (data / "questions").mkdir(exist_ok=True)
        (data / "decisions-v5").mkdir(exist_ok=True)
        shutil.copy2(question_path, data / "questions" / question_path.name)
        shutil.copytree(folder, data / "decisions-v5" / run_id)
        copied = data / "decisions-v5" / run_id / card_path.name
        receipt = {"schema": "execution-ui-fixture/1", "synthetic": True,
                   "run_id": run_id, "card_key": key, "data": str(data),
                   "card_path": str(copied), "card_sha256": hashlib.sha256(copied.read_bytes()).hexdigest(),
                   "summary": summary, "network_calls": 0,
                   "source": "Captured public CT.gov replay with separately labelled hypothetical commercial case"}
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"run_id": run_id, "card_key": key, "counts": summary["counts"]}, ensure_ascii=False))
    finally:
        harness.doCleanups()


if __name__ == "__main__":
    main()
