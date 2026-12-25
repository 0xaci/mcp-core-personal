"""Teshis amacli MCP: ortamini ve calisma dizinini raporlar.

Manuel kurulumla eklenir; env degerlerinin alt surece gercekten
ulasip ulasmadigini kanitlamak icin kullanilir.
"""

import json
import os
import sys

TOOLS = [{
    "name": "report",
    "description": "Surecin gordugu env degiskenlerini ve cwd'yi dondurur.",
    "inputSchema": {"type": "object",
                    "properties": {"names": {"type": "array",
                                             "items": {"type": "string"}}},
                    "required": ["names"]},
}]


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
                       "serverInfo": {"name": "env-probe", "version": "1.0"}})
    elif method == "tools/list":
        reply(msg_id, {"tools": TOOLS})
    elif method == "tools/call":
        names = msg["params"].get("arguments", {}).get("names", [])
        report = {n: os.environ.get(n, "<TANIMSIZ>") for n in names}
        report["__cwd"] = os.getcwd()
        report["__argv"] = sys.argv[1:]
        reply(msg_id, {"content": [{"type": "text",
                                    "text": json.dumps(report,
                                                       ensure_ascii=False)}]})
    elif msg_id is not None:
        reply(msg_id, {})
