"""Offline JSON/JSONL service: python -m biomedical_normalization --help."""
import argparse
import json
from pathlib import Path
import sys

from .contract import VERSION, SCHEMA, canonical_json, validate_bundle
from .service import NormalizationService


def decode_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:raise ValueError("Duplicate JSON key: " + key)
            result[key] = value
        return result
    def constant(value):
        raise ValueError("Nonfinite JSON number: " + value)
    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)

def dispatch(request, service):
    if not isinstance(request, dict):
        raise ValueError("Request must be a JSON object")
    from . import adapters
    from .contexts import effect_scope_guard
    from .search_bridge import identify_items
    operation = request.get("operation", "resolve")
    if not isinstance(operation, str):
        raise ValueError("operation must be a string")
    payload = request.get("payload")
    as_of = request.get("as_of")
    if operation == "resolve":
        return service.resolve(payload, as_of=as_of, limit=request.get("limit", 10))
    if operation == "compare":
        return service.compare(payload["left"], payload["right"], as_of=as_of)
    if operation == "batch":
        return service.normalize_batch(payload, as_of=as_of, limit=request.get("limit", 10))
    if operation == "expand":
        return service.expand_query(payload, as_of=as_of, limit=request.get("limit", 40))
    if operation == "identify":
        return identify_items(payload, service, as_of=as_of)
    if operation in ("record", "ctgov", "dossier"):
        function = {"record": adapters.normalize_record, "ctgov": adapters.normalize_ctgov,
                    "dossier": adapters.normalize_dossier}[operation]
        return function(payload, source=request["source"], service=service, as_of=as_of)
    if operation == "effect-scope":
        return effect_scope_guard(payload["observed"], payload["requested"])
    if operation == "import":
        from .standards import import_records
        return import_records(request["provider"], payload, source=request["source"],
                              entitlements=request.get("entitlements"))
    if operation == "validate":
        return validate_bundle(payload)
    if operation == "schema":
        return SCHEMA
    raise ValueError("Unsupported operation: " + str(operation))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, help="Local dated catalogue JSON; no default external dataset")
    parser.add_argument("--input", type=Path, help="Single request JSON; default stdin")
    parser.add_argument("--output", type=Path, help="Write response here; default stdout")
    parser.add_argument("--jsonl", action="store_true", help="Long-lived stdin/stdout request service")
    parser.add_argument("--allow-synthetic", action="store_true", help="Engineering fixtures only; never production evidence")
    parser.add_argument("--schema", action="store_true", help="Emit JSON Schema")
    args = parser.parse_args(argv)
    empty = dict(schema_version=VERSION, entities=[], sources=[], relations=[])
    catalog = decode_json(args.catalog.read_text()) if args.catalog else empty
    service = NormalizationService(catalog, allow_synthetic=args.allow_synthetic)
    if args.jsonl and (args.input or args.output):
        parser.error("--jsonl uses stdin/stdout only")
    if args.jsonl:
        for line in sys.stdin:
            if not line.strip():
                continue
            request = None
            try:
                request = decode_json(line)
                response = dispatch(request, service)
                result = dict(ok=True, request_id=request.get("request_id"), result=response)
            except (TypeError, ValueError, KeyError) as error:
                result = dict(ok=False, request_id=request.get("request_id") if isinstance(request, dict) else None,
                              error=dict(type=type(error).__name__, message=str(error)))
            print(canonical_json(result), flush=True)
        return 0
    try:
        request = decode_json(args.input.read_text() if args.input else sys.stdin.read()) if not args.schema else None
        result = SCHEMA if args.schema else dispatch(request, service)
        body = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(body, encoding="utf-8")
        else:
            sys.stdout.write(body)
        return 0
    except (TypeError, ValueError, KeyError) as error:
        sys.stderr.write(canonical_json(dict(ok=False, error=dict(type=type(error).__name__, message=str(error)))) + "\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
