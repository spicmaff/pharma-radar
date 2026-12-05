"""Export the pinned public saved fixture through the real, guarded HTTP API.

This is an engineering reproduction helper. It provisions a test-only export
policy in a TemporaryDirectory and never runs server lifespan or inference.
Run after installing the result dossier modules and the science_api adapter.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path
import time

from test_result_dossier_integration import ResultDossierHTTP, HTTP_RECEIPTS


async def build(out: Path):
    out.mkdir(parents=True, exist_ok=False)
    case = ResultDossierHTTP("test_archive_has_exact_bytes_bound_manifest_and_reproducible_delivery")
    await case.asyncSetUp()
    try:
        started = time.monotonic()
        response = await case.post("archive")
        delivery, view, files = case.unpack_archive(response)
        elapsed = time.monotonic() - started
        raw = base64.b64decode(delivery["content"], validate=True)
        (out / delivery["filename"]).write_bytes(raw)
        for name, content in files.items():
            path = out / "extracted" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        receipt = {
            "schema": "result-dossier-public-example/1",
            "scope": "Exact saved public fixture delivered by real HTTP after deterministic saved-calculation verification; explicit test policy; no new research",
            "archive": {key: value for key, value in delivery.items() if key != "content"},
            "results": len(view["results"]),
            "source_entries": len(view["source_inventory"]),
            "verified_archive_entries": sum(source["archive"]["availability"] == "verified" for source in view["source_inventory"]),
            "execution": {key: view["execution"].get(key) for key in ("mode", "status", "stop_reason")},
            "clinical_admission": view.get("metadata", {}).get("clinical_admission"),
            "new_research_executed": False,
            "elapsed_s": round(elapsed, 6),
            "requests": HTTP_RECEIPTS,
            "files": {name: {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()} for name, content in files.items()},
        }
        (out / "example-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        return receipt
    finally:
        # The helper uses the same guarded setup as the actual HTTP suite but
        # owns this async invocation, so close resources explicitly here.
        await case.client.aclose()
        case.stack.close()
        case.temporary.cleanup()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True, help="New output directory; an existing directory is never overwritten")
    args = parser.parse_args()
    receipt = asyncio.run(build(args.out))
    print(json.dumps({key: value for key, value in receipt.items() if key not in ("requests", "files")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
