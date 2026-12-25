"""MCP tool cagri benchmark'i.

Gateway uzerinden bir tool'u N kez cagirir ve istemci-tarafi gozlenen
gecikmeyi (p50/p95/p99) olcer; warmup cagrilari istatistik disi tutulur.
Stdlib-only (urllib); harici bagimlilik yok.

Kullanim:
    python scripts/bench_tool_calls.py \
        --url http://localhost:8787/mcp \
        --tool github__search_repositories \
        --count 20 --warmup 3 \
        --args '{"query": "mcp"}'

Cikti: JSON rapor (tool, count, p50_ms/p95_ms/p99_ms, avg_ms, min/max,
error_count, cold_warm). NOT: gateway overhead vs tool_rpc kirilimi sunucu
tarafindaki perf_json'da tutulur; bu script istemci-gozlenen toplam sureyi
olcer (cold/warm ayrimini warmup ile yapar)."""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
import urllib.request

_ids = itertools.count(1)


def percentile(values: list[float], p: float) -> float:
    """Siralanmis olmayan degerlerden p (0..100) yuzdebirligini dondur
    (nearest-rank). Bos liste -> 0.0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if p <= 0:
        return round(ordered[0], 1)
    if p >= 100:
        return round(ordered[-1], 1)
    # nearest-rank: ceil(p/100 * N) -> 1-tabanli indeks
    import math
    rank = math.ceil((p / 100.0) * len(ordered))
    rank = min(max(rank, 1), len(ordered))
    return round(ordered[rank - 1], 1)


def _parse_reply(body: bytes, content_type: str) -> dict:
    """Gateway yaniti JSON ya da SSE (text/event-stream) olabilir; JSON-RPC
    sonucunu her ikisinden de cikar."""
    text = body.decode("utf-8", "replace").strip()
    if "text/event-stream" in (content_type or "") or text.startswith("event:"):
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload:
                    try:
                        return json.loads(payload)
                    except json.JSONDecodeError:
                        continue
        return {}
    if not text:
        return {}
    return json.loads(text)


class McpHttp:
    """Asgari MCP Streamable HTTP istemcisi (initialize + session + cagri)."""

    def __init__(self, url: str, timeout: float = 120.0):
        self.url = url
        self.timeout = timeout
        self.session_id = ""

    def _post(self, payload: dict, expect_reply: bool = True,
              extra_headers: dict | None = None) -> dict:
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        headers.update(extra_headers or {})
        req = urllib.request.Request(self.url, data=data, headers=headers,
                                     method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                self.session_id = sid
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
        if not expect_reply:
            return {}
        return _parse_reply(raw, ctype)

    def initialize(self) -> dict:
        reply = self._post({
            "jsonrpc": "2.0", "id": next(_ids), "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "bench_tool_calls", "version": "1.0"},
            },
        })
        # initialized notification (id yok -> yanit beklenmez)
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"},
                       expect_reply=False)
        except Exception:
            pass
        return reply

    def tools_list(self) -> list[dict]:
        reply = self._post({"jsonrpc": "2.0", "id": next(_ids),
                            "method": "tools/list", "params": {}})
        return (reply.get("result") or {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict) -> dict:
        # X-MCP-Perf: gateway perf_json'u yanit _meta.perf'e enjekte etsin.
        return self._post({
            "jsonrpc": "2.0", "id": next(_ids), "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }, extra_headers={"X-MCP-Perf": "1"})


def run_benchmark(url: str, tool: str, count: int, warmup: int,
                  arguments: dict, timeout: float) -> dict:
    client = McpHttp(url, timeout=timeout)
    client.initialize()
    tools = client.tools_list()
    names = [t.get("name", "") for t in tools]
    if tool not in names:
        sys.stderr.write(
            f"UYARI: '{tool}' tools/list'te yok. Mevcut: {', '.join(names[:20])}\n")

    def one_call() -> tuple[float, bool, dict]:
        t0 = time.perf_counter()
        try:
            reply = client.call_tool(tool, arguments)
            dur = (time.perf_counter() - t0) * 1000.0
            result = reply.get("result") or {}
            is_err = bool(reply.get("error")) or bool(result.get("isError"))
            # perf_json'u yanit _meta.perf'ten oku (gateway enjekte eder).
            perf = (result.get("_meta") or {}).get("perf") or {}
            return dur, is_err, perf if isinstance(perf, dict) else {}
        except Exception as exc:
            sys.stderr.write(f"cagri hatasi: {exc}\n")
            return (time.perf_counter() - t0) * 1000.0, True, {}

    # warmup: cold-start'i olcumden ayir
    warm_durs = [one_call()[0] for _ in range(max(0, warmup))]
    durations: list[float] = []
    perfs: list[dict] = []
    errors = 0
    for _ in range(count):
        dur, is_err, perf = one_call()
        durations.append(dur)
        if perf:
            perfs.append(perf)
        if is_err:
            errors += 1

    def _avg(key: str) -> float:
        vals = [float(p.get(key, 0) or 0) for p in perfs]
        return round(sum(vals) / len(vals), 1) if vals else 0.0

    have_perf = bool(perfs)
    report = {
        "tool": tool,
        "url": url,
        "count": count,
        "warmup": warmup,
        "errors": errors,
        "p50_ms": percentile(durations, 50),
        "p95_ms": percentile(durations, 95),
        "p99_ms": percentile(durations, 99),
        "avg_total_ms": (round(sum(durations) / len(durations), 1)
                         if durations else 0.0),
        "min_ms": round(min(durations), 1) if durations else 0.0,
        "max_ms": round(max(durations), 1) if durations else 0.0,
        "warmup_avg_ms": (round(sum(warm_durs) / len(warm_durs), 1)
                          if warm_durs else 0.0),
    }
    if have_perf:
        # perf_json varsa gateway vs tool_rpc kirilimini de raporla.
        report["avg_tool_rpc_ms"] = _avg("total_tool_rpc_ms") or _avg("tool_rpc_ms")
        report["avg_gateway_overhead_ms"] = round(max(
            0.0, _avg("total_gateway_ms") - report["avg_tool_rpc_ms"]), 1)
        report["avg_cold_start_ms"] = _avg("cold_start_ms")
        report["cold_start_count"] = sum(
            1 for p in perfs if p.get("was_cold_start"))
        report["retry_count"] = sum(int(p.get("retry_count", 0) or 0)
                                    for p in perfs)
        report["perf_source"] = "response _meta.perf"
    else:
        report["note"] = ("perf_json bulunamadi, sadece client-side elapsed "
                          "olculdu. (Gateway X-MCP-Perf desteklemiyor olabilir.)")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="MCP tool cagri benchmark (p50/p95/p99).")
    parser.add_argument("--url", default="http://localhost:8787/mcp",
                        help="Gateway MCP endpoint (vars. localhost:8787/mcp).")
    parser.add_argument("--tool", required=True,
                        help="Cagrilacak tool adi (gateway'deki qualified ad).")
    parser.add_argument("--count", type=int, default=20,
                        help="Olculecek cagri sayisi (vars. 20).")
    parser.add_argument("--warmup", type=int, default=3,
                        help="Olcum disi isinma cagrisi sayisi (vars. 3).")
    parser.add_argument("--args", default="{}",
                        help="Tool argumanlari (JSON nesne string).")
    parser.add_argument("--timeout", type=float, default=120.0,
                        help="Cagri zaman asimi (saniye, vars. 120).")
    args = parser.parse_args(argv)
    try:
        arguments = json.loads(args.args)
        if not isinstance(arguments, dict):
            raise ValueError("--args bir JSON nesnesi olmali")
    except (ValueError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"--args cozumlenemedi: {exc}\n")
        return 2
    report = run_benchmark(args.url, args.tool, args.count, args.warmup,
                           arguments, args.timeout)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
