"""MNEME MCP server — JSON-RPC 2.0 over stdio."""
from __future__ import annotations

import json
import sys
import traceback

from ..config import Settings
from ..memory import Memory
from .tools import TOOL_SCHEMAS, handle_tool

SERVER = {"name": "mneme", "version": "0.1.0"}
PROTOCOL = "2024-11-05"


def _handle(msg: dict, mem: Memory) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": PROTOCOL,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER,
            },
        }

    if method in ("notifications/initialized", "notifications/cancelled"):
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOL_SCHEMAS}}

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            text = handle_tool(mem, name, args)
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {"content": [{"type": "text", "text": text}], "isError": False},
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "content": [{"type": "text", "text": f"ERROR {type(e).__name__}: {e}"}],
                    "isError": True,
                },
            }

    if mid is None:
        return None
    return {
        "jsonrpc": "2.0", "id": mid,
        "error": {"code": -32601, "message": f"unknown method {method}"},
    }


def main() -> None:
    settings = Settings()
    mem = Memory(settings)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        try:
            resp = _handle(msg, mem)
        except Exception:
            resp = {
                "jsonrpc": "2.0",
                "id": msg.get("id"),
                "error": {"code": -32603, "message": traceback.format_exc(limit=2)},
            }
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
