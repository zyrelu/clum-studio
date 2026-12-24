"""Minimal MCP stdio server (JSON-RPC, Content-Length or NDJSON)."""

from __future__ import annotations

import json
import sys
from typing import Any, Callable

PROTOCOL = "2024-11-05"


def serve(name: str, version: str, tools: list[dict], handlers: dict[str, Callable]) -> None:
    stdin = sys.stdin
    while True:
        message = _read(stdin)
        if message is None:
            return
        method = message.get("method")
        msg_id = message.get("id")
        params = message.get("params") or {}
        if method == "initialize":
            _reply(
                msg_id,
                {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": name, "version": version},
                },
            )
            continue
        if method == "notifications/initialized":
            continue
        if method == "tools/list":
            _reply(msg_id, {"tools": tools})
            continue
        if method == "tools/call":
            tool = str(params.get("name") or "")
            arguments = params.get("arguments") or {}
            handler = handlers.get(tool)
            if handler is None:
                _reply(
                    msg_id,
                    None,
                    error={"code": -32601, "message": "unknown tool " + tool},
                )
                continue
            try:
                result = handler(arguments if isinstance(arguments, dict) else {})
                text = json.dumps(result, indent=2, default=str)
                _reply(
                    msg_id,
                    {
                        "content": [{"type": "text", "text": text}],
                        "structuredContent": result,
                    },
                )
            except Exception as exc:  # noqa: BLE001 - surface the run error to the agent
                _reply(
                    msg_id,
                    {
                        "content": [{"type": "text", "text": str(exc)}],
                        "isError": True,
                    },
                )
            continue
        if method in {"shutdown", "exit"}:
            if method == "shutdown":
                _reply(msg_id, {})
            return
        if msg_id is not None:
            _reply(msg_id, None, error={"code": -32601, "message": "unknown method " + str(method)})


def _read(stdin) -> dict | None:
    first = stdin.readline()
    if not first:
        return None
    if first.lower().startswith("content-length:"):
        length = int(first.split(":", 1)[1].strip())
        while True:
            line = stdin.readline()
            if line in ("", "\n", "\r\n"):
                break
        body = stdin.read(length)
        return json.loads(body)
    line = first.strip()
    while not line:
        nxt = stdin.readline()
        if not nxt:
            return None
        line = nxt.strip()
    return json.loads(line)


def _reply(msg_id: Any, result, error: dict | None = None) -> None:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id}
    if error is not None:
        payload["error"] = error
    else:
        payload["result"] = result
    raw = json.dumps(payload).encode("utf-8")
    sys.stdout.write(f"Content-Length: {len(raw)}\r\n\r\n")
    sys.stdout.write(raw.decode("utf-8"))
    sys.stdout.flush()
