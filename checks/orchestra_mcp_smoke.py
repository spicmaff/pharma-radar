#!/usr/bin/env python3
"""Real FastMCP in-process smoke; no socket binding, model, or external traffic.

Run with the isolated environment that already has the MCP SDK available:
  python checks/orchestra_mcp_smoke.py --data /own/mcp-smoke --output /own/result.json
The request is an explicitly artificial engineering fixture, not medical evidence.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import socket
import subprocess
import sys
import traceback
import warnings
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def serial(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: serial(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [serial(item) for item in value]
    return value


def payload(value):
    """Normalize documented FastMCP text/structured return representations."""
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], dict):
        result = value[1]
        return result["result"] if set(result) == {"result"} else result
    if isinstance(value, dict):
        return value
    texts = [json.loads(item.text) for item in value if getattr(item, "type", None) == "text"]
    return texts[0] if len(texts) == 1 else texts


async def exercise(args, result):
    from mcp.server.fastmcp import FastMCP
    from pharma_orchestra.adapters import register_mcp
    from pharma_orchestra.engine import Orchestra
    from pharma_orchestra.tools import PublicNetwork

    result["mcp_sdk_version"] = importlib.metadata.version("mcp")
    result["sdk_available"] = True
    attempts = []

    def denied(operation):
        def fail(*unused, **kwargs):
            attempts.append(operation)
            raise AssertionError("Unexpected operation in in-process smoke: " + operation)
        return fail

    # asyncio's own local wakeup socket is created before these guards. None of
    # the MCP actions may connect/bind a socket or spawn an inference process.
    with ExitStack() as guards:
        for attribute in ("connect", "connect_ex", "bind"):
            guards.enter_context(patch.object(socket.socket, attribute, denied("socket." + attribute)))
        guards.enter_context(patch.object(subprocess, "Popen", denied("subprocess.Popen")))
        network = PublicNetwork(enabled=False)
        service = Orchestra(args.data, backend=None, network=network)
        server = FastMCP("Pharma Radar isolated in-process smoke")
        handlers = register_mcp(server, service)
        listed = await server.list_tools()
        expected = {"orchestra_create", "orchestra_advance", "orchestra_status", "orchestra_events"}
        assert set(handlers) == expected
        assert {tool.name for tool in listed} == expected
        result["tools"] = [serial(tool) for tool in listed]
        result["code_hash"] = service.code_hash
        result["calls"] = []

        async def call(name, arguments):
            response = await server.call_tool(name, arguments)
            result["calls"].append({"name": name, "response_type": type(response).__name__})
            return payload(response)

        request = {
            "question": "Engineering MCP contract smoke; report missing evidence without acquisition.",
            "candidate": {"name": "MCP engineering fixture; no scientific claims"},
            "scope": {"as_of": "2026-12-04"},
            "mode": "FAST", "classification": "private", "required_domains": ["identity"],
        }
        created = await call("orchestra_create", {"request": request})
        run_id = created["run_id"]
        initial = await call("orchestra_status", {"run_id": run_id})
        advanced = await call("orchestra_advance", {"run_id": run_id, "max_steps": 2})
        final = await call("orchestra_status", {"run_id": run_id})
        events = await call("orchestra_events", {"run_id": run_id, "after": 0})
        assert initial["mode"] == "FAST" and initial["status"] == "ready"
        assert final["run_id"] == run_id and final["stop_reason"] == "fast_escalation_required"
        assert advanced["stop_reason"] == final["stop_reason"]
        assert final["usage"]["model_calls"] == 0
        assert final["usage"]["network_requests"] == 0 and network.requests == 0
        assert isinstance(events, list) and events
        tail = await call("orchestra_events", {"run_id": run_id, "after": events[-1]["seq"]})
        assert tail == [], "MCP event cursor must exclude already returned events"
        assert not attempts, attempts
        result.update(status="pass", run_id=run_id, create=created,
                      final_status=final["status"], stop_reason=final["stop_reason"],
                      usage=final["usage"], events=events, cursor_tail=tail,
                      forbidden_operation_attempts=attempts,
                      model_backend=None, public_network_enabled=False, port_bound=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"schema": "orchestra-mcp-smoke/1", "status": "not_run", "sdk_available": False,
              "checked_at": datetime.now(timezone.utc).isoformat(), "python": sys.version.split()[0],
              "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "data_directory": str(args.data.resolve()),
              "scope": "Actual installed FastMCP decorators, schemas and in-process call_tool; no wire transport or authentication test"}
    sdk_warnings = []
    try:
        with warnings.catch_warnings(record=True) as sdk_warnings:
            warnings.simplefilter("always")
            asyncio.run(exercise(args, result))
        code = 0
    except ModuleNotFoundError as exc:
        result.update(status="sdk_unavailable" if exc.name and exc.name.startswith("mcp") else "failed",
                      error_type=type(exc).__name__, error=str(exc))
        code = 2
    except Exception as exc:
        result.update(status="failed", error_type=type(exc).__name__, error=str(exc),
                      traceback=traceback.format_exc(limit=7))
        code = 1
    result["warnings"] = [{"category": item.category.__name__, "message": str(item.message)}
                          for item in sdk_warnings]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: result.get(key) for key in ("status", "mcp_sdk_version", "run_id", "stop_reason", "error")}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
