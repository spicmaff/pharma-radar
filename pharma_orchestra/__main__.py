"""CLI that never imports the production server or opens radar.sqlite3."""
import argparse
import json
from pathlib import Path
import sys

from .engine import Orchestra
from .tools import PublicNetwork


def markdown(report):
    lines = ["# PHARMA RADAR — исследовательский оркестр", "", f"Запуск: `{report['run_id']}`. Режим: **{report['mode']}**. Статус: **{report['status']}**.", "",
             f"Причина завершения: `{report['stop_reason']}` — {report['stop_detail']}", "",
             "Это экспериментальная исследовательская надстройка. Она не изменяет производственные рекомендации.", "",
             "## Фактически выполнено", "", "```json", json.dumps(report["usage"], ensure_ascii=False, indent=2), "```", "",
             "## Журнал инструментов", "", "| № | Инструмент | Раздел | Результат | Новые источники |", "|---|---|---|---|---|"]
    for action in report["actions"]:
        lines.append(f"| {action['index']} | {action['tool']} | {action['domain']} | {action['status']} | {action['new_sources']} |")
    lines += ["", "## Выводы модели с проверенной привязкой к источникам", ""]
    if not report["conclusions"]:
        lines.append("Итоговые утверждения не допущены либо синтез не завершён; промежуточные наблюдения сохранены отдельно.")
    for c in report["conclusions"]:
        lines.append(f"**{c['domain']}**. {c['text']} Источники: {', '.join(c['source_ids'])}.")
        lines.append("")
    lines += ["## Детерминированные расчёты", "", "```json", json.dumps(report["calculations"], ensure_ascii=False, indent=2), "```", "",
              "## Оставшиеся пробелы", ""]
    for gap in report["remaining_gaps"]:
        lines.append(f"- {gap['domain']} ({gap['status']}): {gap['question']}")
    for gap in report["deferred_gaps"]:
        lines.append(f"- Дополнительный вопрос вне первоначального FULL-плана: {gap}")
    lines += ["", "## Ограничения", ""]
    lines.extend("- " + x for x in report["limitations"])
    lines += ["", report["independence"], "", "## Источники", ""]
    for source in report["sources"]:
        lines += [f"- {source['id']}: [{source['title']}]({source['url']}), дата {source['date']}; SHA-256 `{source['raw_hash']}`."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "resume", "status", "events", "cancel"])
    parser.add_argument("value", help="request JSON path for run, run_id otherwise")
    parser.add_argument("--data", required=True, help="dedicated orchestra data directory")
    parser.add_argument("--backend", choices=["none", "node", "ollama", "local-openai"], default="none")
    parser.add_argument("--runtime", help="read-only local GGUF/node runtime directory")
    parser.add_argument("--endpoint", default=None)
    parser.add_argument("--model", default="")
    parser.add_argument("--lock-path", help="shared file lock for all own model runs")
    parser.add_argument("--public-network", action="store_true", help="explicitly enable public source acquisition for public-classified requests")
    parser.add_argument("--steps", type=int, default=1000)
    parser.add_argument("--seed-run", help="reuse frozen sources from exactly matching scope in this data namespace")
    parser.add_argument("--out", help="export immutable sources, model receipts, state and report")
    args = parser.parse_args(argv)
    backend = None
    if args.backend != "none":
        from .backends import NodeLlamaBackend, OllamaBackend, LocalOpenAIBackend
        if args.backend == "node":
            if not args.runtime:
                parser.error("--runtime is required for node backend")
            backend = NodeLlamaBackend(args.runtime, args.lock_path or str(Path(args.data).resolve().parent / "model.lock"))
        elif args.backend == "ollama":
            if not args.model:
                parser.error("--model is required for HTTP model backends")
            backend = OllamaBackend(args.endpoint or "http://127.0.0.1:11434", args.model)
        else:
            if not args.model:
                parser.error("--model is required for HTTP model backends")
            backend = LocalOpenAIBackend(args.endpoint or "http://127.0.0.1:8080/v1", args.model)
    engine = Orchestra(args.data, backend=backend, network=PublicNetwork(args.public_network))
    if args.command == "run":
        request = json.loads(Path(args.value).read_text())
        info = engine.create(request)
        print(json.dumps({"created": info}, ensure_ascii=False), flush=True)
        run_id = info["run_id"]
        if args.seed_run:
            engine.seed_from_run(run_id, args.seed_run)
        report = engine.advance(run_id, args.steps)
    else:
        run_id = args.value
        if args.command == "resume":
            engine.resume(run_id)
            report = engine.advance(run_id, args.steps)
        elif args.command == "status":
            report = engine.status(run_id)
        elif args.command == "cancel":
            report = engine.cancel(run_id)
        else:
            print(json.dumps(engine.events(run_id), ensure_ascii=False, indent=2))
            return 0
    if args.out:
        engine.store.export(run_id, args.out)
        target = Path(args.out)
        (target / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        (target / "REPORT_RU.md").write_text(markdown(report))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report["status"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
