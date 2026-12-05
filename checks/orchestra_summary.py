"""Summarize measured exported runs without inferring scientific quality."""
import argparse
from collections import Counter
import json
from pathlib import Path


def summarize(directory):
    root = Path(directory)
    state = json.loads((root / "state.json").read_text())
    events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines() if line]
    actions = state["actions"]
    model_roles = Counter(e["actor"] for e in events if e["kind"] == "model_completed")
    return {
        "run_id": state["run_id"], "code_hash": state["code_hash"], "mode": state["request"]["mode"],
        "status": state["status"], "stop_reason": state["stop_reason"], "stop_detail": state["stop_detail"],
        "usage": state["usage"], "hard_budget": state["budget"]["hard"],
        "model_roles_actually_completed": dict(model_roles),
        "action_statuses": dict(Counter(a["status"] for a in actions)),
        "action_sequence": [{k: a[k] for k in ("index", "tool", "domain", "status", "arguments")} for a in actions],
        "source_types": dict(Counter(s["type"] for s in state["sources"].values())),
        "source_count": len(state["sources"]), "calculation_count": len(state["calculations"]),
        "bounded_supported_domains": [g["domain"] for g in state["gaps"].values() if g["status"] == "supported_bounded"],
        "remaining_gaps": [{k: g[k] for k in ("domain", "question", "status")} for g in state["gaps"].values() if g["status"] != "supported_bounded"],
        "deferred_gaps": state["deferred_gaps"],
        "new_questions": sum(g["origin"] in {"verifier", "critic"} for g in state["gaps"].values()),
        "budget_extension_events": [e["payload"] for e in events if e["kind"] == "budget_extended"],
        "pause_events": sum(e["kind"] == "run_paused" for e in events),
        "resume_events": sum(e["kind"] == "run_resumed" for e in events),
        "proposal_rejections": sum(e["kind"] == "proposal_rejected" for e in events),
        "critical_findings": sum(f["severity"] == "critical" for f in state["criticisms"]),
        "scope": "Observed execution counts and model-assigned statuses; no accuracy, recall or superiority estimate",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+")
    parser.add_argument("--out")
    args = parser.parse_args()
    result = {"schema": "orchestra-experiment-summary/1", "runs": [summarize(path) for path in args.directories]}
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
