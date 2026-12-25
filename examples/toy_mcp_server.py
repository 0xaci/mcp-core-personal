"""Test amacli minimal MCP server (stdio). Manuel kurulum sihirbaziyla
'stdio' tipinde eklenerek uctan uca akis dogrulanir."""

import json
import sys

TOOLS = [
    {"name": "echo", "description": "Verilen metni geri dondurur.",
     "inputSchema": {"type": "object",
                     "properties": {"text": {"type": "string"}},
                     "required": ["text"]}},
    {"name": "add", "description": "Iki sayiyi toplar.",
     "inputSchema": {"type": "object",
                     "properties": {"a": {"type": "number"},
                                    "b": {"type": "number"}},
                     "required": ["a", "b"]}},
]


def reply(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id,
                                 "result": result}) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method, msg_id = msg.get("method"), msg.get("id")
    if method == "initialize":
        reply(msg_id, {"protocolVersion":
                       msg["params"].get("protocolVersion", "2025-06-18"),
                       "capabilities": {"tools": {}},
                       "serverInfo": {"name": "toy", "version": "1.0.0"}})
    elif method == "tools/list":
        reply(msg_id, {"tools": TOOLS})
    elif method == "tools/call":
        name = msg["params"]["name"]
        args = msg["params"].get("arguments", {})
        if name == "echo":
            reply(msg_id, {"content": [{"type": "text",
                                        "text": args.get("text", "")}]})
        elif name == "add":
            reply(msg_id, {"content": [{"type": "text",
                                        "text": str(args.get("a", 0) + args.get("b", 0))}]})
        else:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id,
                                         "error": {"code": -32601,
                                                   "message": "tool yok"}}) + "\n")
            sys.stdout.flush()
    elif method == "ping":
        reply(msg_id, {})
    elif msg_id is not None:
        reply(msg_id, {})
