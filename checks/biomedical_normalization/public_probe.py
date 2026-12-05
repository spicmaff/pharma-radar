"""Bounded public-only adapter smoke. No project strings or credentials are transmitted.

Run with --output PATH --live to retrieve the fixed five public examples.
Run without --live to replay already saved responses. No paid endpoints.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from biomedical_normalization.standards import import_records
from biomedical_normalization.contract import validate_catalog
from biomedical_normalization.service import NormalizationService

SPECS = [
    ("chembl", "https://www.ebi.ac.uk/chembl/api/data/molecule/CHEMBL521686.json", "CC-BY-SA-3.0"),
    ("pubchem", "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/olaparib/JSON", "PubChem-contributor-specific"),
    ("hgnc", "https://rest.genenames.org/fetch/symbol/ERBB2", "CC0-1.0"),
    ("uniprot", "https://rest.uniprot.org/uniprotkb/P00533.json", "CC-BY-4.0"),
    ("rxnorm", "https://rxnav.nlm.nih.gov/REST/rxcui.json?name=olaparib&search=2", "NLM-RXNORM-public-domain"),
]


def get(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json",
        "User-Agent": "PHARMA-RADAR-normalization-research/1.0 public-metadata-smoke"})
    with urllib.request.urlopen(request, timeout=35) as response:
        body = response.read(8 * 1024 * 1024 + 1)
        if len(body) > 8 * 1024 * 1024:
            raise ValueError("Public smoke response exceeds bounded size")
        return body, dict(status=response.status, url=response.url,
                         content_type=response.headers.get("Content-Type"), etag=response.headers.get("ETag"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rows = []
    for provider, url, license_id in SPECS:
        started = time.monotonic()
        path = args.output / (provider + ".json")
        meta_path = args.output / (provider + ".metadata.json")
        try:
            if args.live:
                if provider == "rxnorm":
                    first, first_http = get(url)
                    (args.output / "rxnorm-lookup.json").write_bytes(first)
                    lookup = json.loads(first)
                    ids = (lookup.get("idGroup") or {}).get("rxnormId") or []
                    if len(ids) != 1:
                        raise ValueError("RxNorm name lookup is not unique")
                    url = "https://rxnav.nlm.nih.gov/REST/rxcui/" + ids[0] + "/properties.json"
                body, http = get(url)
                path.write_bytes(body)
                timestamp = datetime.now(timezone.utc).isoformat()
                metadata = dict(id="public-smoke:" + provider, url=url, version="retrieval-snapshot:" + timestamp,
                    version_kind="retrieval_snapshot_not_ontology_release", available_at=timestamp,
                    availability_basis="first_known_to_this_probe_not_first_publication",
                    retrieved_at=timestamp, license=license_id, status="verified",
                    sha256=hashlib.sha256(body).hexdigest(), http=http)
                meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
            body = path.read_bytes()
            metadata = json.loads(meta_path.read_text())
            if hashlib.sha256(body).hexdigest() != metadata["sha256"]:
                raise ValueError("Saved response hash mismatch")
            payload = json.loads(body)
            imported = import_records(provider, body, source=metadata)
            validation = validate_catalog(imported)
            service = NormalizationService(imported)
            probes = []
            for entity in imported["entities"][:5]:
                ids = [i for i in entity.get("identifiers", []) if i.get("status") == "verified"]
                query = dict(text=entity["label"], kind=entity["kind"], identifiers=ids[:1],
                             attributes=entity.get("attributes", {}))
                resolution = service.resolve(query)
                probes.append(dict(entity_id=entity["id"], kind=entity["kind"], status=resolution["status"],
                                   canonical_id=resolution["canonical_id"]))
            (args.output / (provider + ".normalized.json")).write_text(json.dumps(imported, ensure_ascii=False, indent=2) + "\n")
            rows.append(dict(provider=provider, status="ok", url=metadata["url"], sha256=metadata["sha256"],
                validation=validation, entities=len(imported["entities"]), relations=len(imported["relations"]),
                probes=probes, diagnostics=imported.get("diagnostics"), elapsed_seconds=time.monotonic() - started))
        except Exception as error:
            rows.append(dict(provider=provider, status="failed", url=url, error_type=type(error).__name__,
                             message=str(error), elapsed_seconds=time.monotonic() - started))
    report = dict(generated_at=datetime.now(timezone.utc).isoformat(), mode="live" if args.live else "replay",
                  scope="five fixed public metadata records; not population-level validation",
                  private_payloads_transmitted=False, paid_endpoints=False, rows=rows)
    name = "report-live.json" if args.live else "report-replay.json"
    (args.output / name).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(row["status"] == "ok" for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
