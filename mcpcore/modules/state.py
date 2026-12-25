"""State & History — SQLite tabanli kalici depo.

* kv: ayarlar ve genel durum (namespace'li key-value)
* tool_calls: tool cagri gecmisi (Tool Call Monitor'un veri kaynagi)
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import threading
import time
from typing import Any

from .. import paths
from ..module import CoreModule, Health

logger = logging.getLogger("mcpcore.state")

#: tool_calls tablosunda tutulacak azami kayit (eskiler acilista budanir;
#: sinirsiz buyume Cagrilar sayfasini ve DB'yi zamanla yavaslatir)
MAX_TOOL_CALLS = 20000


#: Tool cagri request/response'unda maskelenecek hassas anahtar desenleri.
#: Tool argumanlari API key/token/parola tasiyabilir; bunlar DB'ye duz yazilip
#: detay panelinde ve export'ta sizmasin.
_SENSITIVE_KEY_RE = re.compile(
    r"(token|secret|api[_-]?key|apikey|password|passwd|authorization|cookie|"
    r"client[_-]?secret|access[_-]?key|private[_-]?key|bearer)", re.I)
_REDACTED = "***redacted***"


def redact_sensitive(obj: Any, _depth: int = 0) -> Any:
    """Dict/list icindeki hassas anahtarlarin DEGERLERINI maskele (recursive).

    Anahtar adi hassas desene uyarsa deger maskelenir; yapinin kendisi
    (sekil) korunur. Cagiranin nesnesini DEGISTIRMEZ (yeni yapi dondurur)."""
    if _depth > 25:
        return obj
    if isinstance(obj, dict):
        return {
            k: (_REDACTED if isinstance(k, str) and _SENSITIVE_KEY_RE.search(k)
                else redact_sensitive(v, _depth + 1))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact_sensitive(v, _depth + 1) for v in obj]
    return obj


def _bound_json(obj: Any, budget: int) -> tuple[Any, bool, int]:
    """Nesneyi yaklasik 'budget' karakterle SINIRLI bir kopyaya indirge.

    Doner: (sinirli_kopya, kirpildi_mi, yaklasik_boyut). Buyuk string'ler
    kesilir, buyuk liste/dict budget tukenince durur — boylece 10 MB'lik bir
    yaniti TAMAMEN json.dumps etmeden (event loop'u uzun bloklamadan) onizleme
    cikarilir. Kucuk nesneler degismeden gecer."""
    if budget <= 0:
        return None, True, 0
    if obj is None:
        return None, False, 4
    if isinstance(obj, bool):
        return obj, False, 5
    if isinstance(obj, (int, float)):
        return obj, False, len(str(obj))
    if isinstance(obj, str):
        if len(obj) > budget:
            return obj[:budget], True, budget
        return obj, False, len(obj) + 2
    if isinstance(obj, dict):
        out: dict = {}
        trunc = False
        used = 0
        for key, value in obj.items():
            if used >= budget:
                trunc = True
                break
            k = str(key)
            bv, t, sz = _bound_json(value, budget - used)
            out[k] = bv
            trunc = trunc or t
            used += len(k) + sz + 4
        return out, trunc, used
    if isinstance(obj, (list, tuple)):
        items: list = []
        trunc = False
        used = 0
        for item in obj:
            if used >= budget:
                trunc = True
                break
            bi, t, sz = _bound_json(item, budget - used)
            items.append(bi)
            trunc = trunc or t
            used += sz + 2
        return items, trunc, used
    text = str(obj)
    if len(text) > budget:
        return text[:budget], True, budget
    return text, False, len(text) + 2


def _json_capped(obj: Any, cap: int = 50000) -> str:
    """JSON'a cevir; cok buyukse GECERLI JSON kalacak sekilde kisalt.

    Once nesne 'cap' butcesiyle SINIRLANIR (buyuk yapilar tam serialize
    edilmez), sonra dump edilir. Kirpilan icerik gecerli bir sarmalayicida
    saklanir (ham dilimleme JSON'u bozardi; tool_call_detail json.loads patlardi).
    """
    bounded, truncated, _ = _bound_json(obj, cap)
    s = json.dumps(bounded, ensure_ascii=False, default=str)
    if not truncated and len(s) <= cap:
        return s
    return json.dumps({"_kisaltildi": True, "onizleme": s[:cap]},
                      ensure_ascii=False)


def _json_load_tolerant(s: str) -> Any:
    """Kayitli JSON'u yukle; (eski surumlerde) bozuk kesilmis kayitlari
    detay panelini kirmadan onizleme olarak dondur."""
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return {"_bozuk_kayit": True, "onizleme": str(s)[:2000]}


def _kv_decode(raw: str, default: Any = None, *,
               namespace: str = "", key: str = "") -> Any:
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        logger.warning("Bozuk ayar kaydi atlandi: %s/%s", namespace, key)
        return default


class StateModule(CoreModule):
    name = "state"

    def __init__(self):
        super().__init__()
        self._db: sqlite3.Connection | None = None
        # DB islemleri artik baska thread'lerden de (asyncio.to_thread ile)
        # calisabilir (check_same_thread=False); tum erisim bu kilitle seri.
        self._lock = threading.RLock()
        # tool_call_stats TTL cache (overview 5 sn'de bir sorar; her poll'da
        # COUNT taramasi event loop'u mesgul etmesin). Yazimlar invalidate eder.
        self._stats_cache: tuple[float, dict[str, Any]] | None = None
        self._tool_clients_cache: tuple[str, ...] | None = None
        self._tool_usage_cache: dict[tuple[str, str], dict[str, Any]] | None = None
        self._maint_task: asyncio.Task | None = None

    async def start(self) -> None:
        # Ayni modul veri dizini tasimasinda stop->start edilir; eski DB'ye ait
        # overview/envanter onbellekleri yeni baglantiya tasinmamali.
        self._invalidate_tool_caches()
        root = paths.ensure_layout()
        # check_same_thread=False: yazim isleri event loop'u bloklamasin diye
        # to_thread'e tasinabilir; erisim _lock ile serilestirilir.
        self._db = sqlite3.connect(root / "history" / "core.db",
                                   check_same_thread=False)
        # WAL: okuma/yazma birbirini bloklamaz, kayit daha hizli islenir
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("""CREATE TABLE IF NOT EXISTS kv (
            ns TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL,
            updated REAL NOT NULL, PRIMARY KEY (ns, k))""")
        self._db.execute("""CREATE TABLE IF NOT EXISTS tool_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            client TEXT NOT NULL,
            mcp TEXT NOT NULL,
            tool TEXT NOT NULL,
            operation TEXT NOT NULL DEFAULT '',
            input_summary TEXT NOT NULL DEFAULT '',
            output_summary TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            duration_ms REAL NOT NULL,
            request_json TEXT NOT NULL DEFAULT '{}',
            response_json TEXT NOT NULL DEFAULT '{}',
            error TEXT NOT NULL DEFAULT '',
            coercion TEXT NOT NULL DEFAULT '{}',
            perf_json TEXT NOT NULL DEFAULT '{}')""")
        self._migrate_tool_calls(self._db)
        self._db.execute("CREATE INDEX IF NOT EXISTS ix_tc_ts ON tool_calls(ts DESC)")
        # Tool Calls filtreleri ve envanter istatistikleri sicak UI yoludur.
        # Bilesik indexler filtre+ORDER BY ile GROUP/PARTITION okumalarinda
        # tum gecmisi yeniden siralamayi engeller.
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS ix_tc_client_ts "
            "ON tool_calls(client, ts DESC)")
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS ix_tc_status_ts "
            "ON tool_calls(status, ts DESC)")
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS ix_tc_mcp_tool_ts "
            "ON tool_calls(mcp, tool, ts DESC, id DESC)")
        # 'Çalışıyor' satirlarini bulan sorgular (acilis onarimi + durum
        # filtresi) tam tablo taramasi yapmasin diye kismi index.
        self._db.execute(
            """CREATE INDEX IF NOT EXISTS ix_tc_running ON tool_calls(id)
               WHERE status='Çalışıyor'""")
        # Onceki calistirmadan kalan yarim ("Çalışıyor") cagri satirlari:
        # cagri ortasinda kapanildiysa bunlar kalir; sonsuza dek "calisiyor"
        # gorunmesin diye acilista terminal bir duruma cekilir (kismi index
        # sayesinde ucuz; davranis test_core ile pinli — start biter bitmez
        # gorunur olmali).
        self._db.execute(
            """UPDATE tool_calls SET status='Hata',
               error='Kesildi (uygulama yeniden baslatildi)'
               WHERE status='Çalışıyor'""")
        self._db.commit()
        # Eski kayit budamasi KRITIK YOL DISINDA: buyuk gecmiste pahalidir ve
        # pencerenin ilk boyanmasini bekletiyordu. start() donduren loop'ta
        # arka gorev olarak calisir (to_thread -> event loop'u da bloklamaz).
        self._maint_task = asyncio.get_running_loop().create_task(
            self._prune_old_tool_calls())
        # kalici MCP kurulum dizini ayarini uygula (diger moduller bize bagimli)
        custom_root = self.get("settings", "mcps_dir")
        if custom_root:
            paths.set_mcps_root(custom_root)

    async def _prune_old_tool_calls(self) -> None:
        """tool_calls tablosunu MAX_TOOL_CALLS ile sinirla (arka planda).

        Index-dostu form: en yeni N kaydin en kucuk id'sinden kucuk her sey
        silinir (eski NOT IN (SELECT ...) formu tum tabloyu tariyordu)."""
        def _prune() -> None:
            db = self._db
            if db is None:
                return
            with self._lock:
                db.execute(
                    """DELETE FROM tool_calls WHERE id < (
                         SELECT COALESCE(MIN(id), 0) FROM (
                           SELECT id FROM tool_calls
                           ORDER BY id DESC LIMIT ?))""",
                    (MAX_TOOL_CALLS,))
                db.commit()
        try:
            await asyncio.to_thread(_prune)
        except Exception:                              # pragma: no cover
            logger.exception("tool_calls budama hatasi (arka plan)")

    async def stop(self) -> None:
        if self._maint_task is not None:
            self._maint_task.cancel()
            try:
                await self._maint_task
            except (asyncio.CancelledError, Exception):
                pass
            self._maint_task = None
        # asyncio.to_thread iptal edilse bile alttaki worker bir sure daha
        # calisabilir. Baglantiyi ayni kilit altinda kapat ki devam eden prune /
        # kayit yazimi kapanmis SQLite nesnesine dokunmasin.
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
        self._invalidate_tool_caches()

    async def health(self) -> Health:
        return Health(ok=self._db is not None)

    #: tool_calls'a SONRADAN eklenen kolonlar (hepsi DEFAULT'lu -> var olan
    #: satirlara guvenle ALTER ADD edilebilir). Orijinal NOT NULL kolonlar
    #: (ts/client/mcp/tool/status/duration_ms) her zaman vardir.
    _TOOL_CALL_ADDED_COLUMNS = {
        "operation": "TEXT NOT NULL DEFAULT ''",
        "input_summary": "TEXT NOT NULL DEFAULT ''",
        "output_summary": "TEXT NOT NULL DEFAULT ''",
        "request_json": "TEXT NOT NULL DEFAULT '{}'",
        "response_json": "TEXT NOT NULL DEFAULT '{}'",
        "error": "TEXT NOT NULL DEFAULT ''",
        "coercion": "TEXT NOT NULL DEFAULT '{}'",
        "perf_json": "TEXT NOT NULL DEFAULT '{}'",
    }

    @classmethod
    def _migrate_tool_calls(cls, db: sqlite3.Connection) -> None:
        """Geriye uyumlu schema migration.

        ``CREATE TABLE IF NOT EXISTS`` var olan bir tabloya yeni kolon EKLEMEZ;
        eski surumden gelen DB'lerde sonradan eklenen kolonlar eksik olabilir ve
        INSERT/SELECT 'no such column' ile patlar. Eksik kolonlari guvenli
        varsayilanlarla tamamla (idempotent: zaten varsa atla)."""
        existing = {row[1] for row in db.execute("PRAGMA table_info(tool_calls)")}
        for column, decl in cls._TOOL_CALL_ADDED_COLUMNS.items():
            if column not in existing:
                db.execute(
                    f"ALTER TABLE tool_calls ADD COLUMN {column} {decl}")
                logger.info("tool_calls migration: %s kolonu eklendi", column)

    def _require_db(self) -> sqlite3.Connection:
        """Acik DB baglantisini dondur; yoksa anlamli hata ver.

        ``assert`` yerine ``RuntimeError``: ``python -O``/PyInstaller optimize
        modunda assert'ler silininca ``None.execute`` anlamsiz AttributeError
        verirdi. Modul start edilmeden cagrilirsa net hata uretir."""
        if self._db is None:
            raise RuntimeError("state modulu baslatilmadi (DB baglantisi yok)")
        return self._db

    # -- kv ---------------------------------------------------------------
    def set(self, ns: str, key: str, value: Any) -> None:
        db = self._require_db()
        with self._lock:
            db.execute("INSERT OR REPLACE INTO kv VALUES (?,?,?,?)",
                       (ns, key, json.dumps(value, ensure_ascii=False),
                        time.time()))
            db.commit()

    def get(self, ns: str, key: str, default: Any = None) -> Any:
        db = self._require_db()
        with self._lock:
            row = db.execute("SELECT v FROM kv WHERE ns=? AND k=?",
                             (ns, key)).fetchone()
        return (
            _kv_decode(row[0], default, namespace=ns, key=key)
            if row else default
        )

    def items(self, ns: str) -> dict[str, Any]:
        db = self._require_db()
        with self._lock:
            rows = db.execute("SELECT k, v FROM kv WHERE ns=?",
                              (ns,)).fetchall()
        out = {}
        for key, raw in rows:
            marker = object()
            value = _kv_decode(
                raw, marker, namespace=ns, key=key)
            if value is not marker:
                out[key] = value
        return out

    def delete(self, ns: str, key: str) -> None:
        db = self._require_db()
        with self._lock:
            db.execute("DELETE FROM kv WHERE ns=? AND k=?", (ns, key))
            db.commit()

    # -- tool cagri gecmisi ---------------------------------------------------
    def _invalidate_tool_caches(self) -> None:
        self._stats_cache = None
        self._tool_clients_cache = None
        self._tool_usage_cache = None

    def record_tool_call(self, *, client: str, mcp: str, tool: str,
                         operation: str, input_summary: str, output_summary: str,
                         status: str, duration_ms: float,
                         request_json: dict, response_json: dict,
                         error: str = "", coercion: dict | None = None,
                         perf: dict | None = None) -> int:
        db = self._require_db()
        self._invalidate_tool_caches()
        with self._lock:
            cur = db.execute(
                """INSERT INTO tool_calls (ts, client, mcp, tool, operation,
                   input_summary, output_summary, status, duration_ms,
                   request_json, response_json, error, coercion, perf_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (time.time(), client, mcp, tool, operation,
                 input_summary[:500], output_summary[:500], status, duration_ms,
                 _json_capped(redact_sensitive(request_json)),
                 _json_capped(redact_sensitive(response_json)),
                 error[:2000], _json_capped(coercion or {}),
                 _json_capped(perf or {})))
            db.commit()
            if cur.lastrowid is None:  # SQLite INSERT icin beklenmez; fail closed
                raise RuntimeError("tool_calls INSERT kimligi uretilemedi")
            return int(cur.lastrowid)

    def begin_tool_call(self, *, client: str, mcp: str, tool: str,
                        operation: str, input_summary: str,
                        request_json: dict, coercion: dict | None = None) -> int:
        """Cagri BASLARKEN 'Çalışıyor' satirini yazar (canli akis).

        Yavas tool'lar bile panelde aninda gorunsun diye satir cagri
        bitmeden once eklenir; tamamlaninca ``finish_tool_call`` ile ayni
        satir guncellenir. Donen id finish icin saklanir."""
        db = self._require_db()
        self._invalidate_tool_caches()
        with self._lock:
            cur = db.execute(
                """INSERT INTO tool_calls (ts, client, mcp, tool, operation,
                   input_summary, output_summary, status, duration_ms,
                   request_json, response_json, error, coercion)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (time.time(), client, mcp, tool, operation,
                 input_summary[:500], "", "Çalışıyor", 0.0,
                 _json_capped(redact_sensitive(request_json)), "{}", "",
                 _json_capped(coercion or {})))
            db.commit()
            if cur.lastrowid is None:  # SQLite INSERT icin beklenmez; fail closed
                raise RuntimeError("tool_calls INSERT kimligi uretilemedi")
            return int(cur.lastrowid)

    def finish_tool_call(self, call_id: int, *, output_summary: str,
                         status: str, duration_ms: float,
                         response_json: dict, error: str = "",
                         perf: dict | None = None) -> None:
        """``begin_tool_call`` ile acilan satiri sonucla tamamlar.

        Baslangic ``ts``'si KORUNUR (sira kaymasin); yalniz sonuc alanlari
        guncellenir."""
        db = self._require_db()
        self._invalidate_tool_caches()
        with self._lock:
            db.execute(
                """UPDATE tool_calls SET output_summary=?, status=?,
                   duration_ms=?, response_json=?, error=?, perf_json=?
                   WHERE id=?""",
                (output_summary[:500], status, duration_ms,
                 _json_capped(redact_sensitive(response_json)),
                 error[:2000], _json_capped(perf or {}), call_id))
            db.commit()

    def tool_calls(self, limit: int = 200, offset: int = 0,
                   mcp: str = "", client: str = "", status: str = "",
                   q: str = "") -> list[dict[str, Any]]:
        db = self._require_db()
        limit = max(1, min(int(limit), 10000))
        offset = max(0, int(offset))
        where, args = ["1=1"], []
        if mcp:
            where.append("mcp=?"); args.append(mcp)
        if client:
            where.append("client=?"); args.append(client)
        if status:
            where.append("status=?"); args.append(status)
        if q:
            where.append("(tool LIKE ? OR input_summary LIKE ? OR output_summary LIKE ?)")
            args += [f"%{q}%"] * 3
        with self._lock:
            rows = db.execute(
                f"""SELECT id, ts, client, mcp, tool, operation, input_summary,
                    output_summary, status, duration_ms
                    FROM tool_calls WHERE {' AND '.join(where)}
                    ORDER BY ts DESC LIMIT ? OFFSET ?""",
                (*args, limit, offset)).fetchall()
        cols = ["id", "ts", "client", "mcp", "tool", "operation",
                "input_summary", "output_summary", "status", "duration_ms"]
        return [dict(zip(cols, r)) for r in rows]

    def tool_call_detail(self, call_id: int) -> dict[str, Any] | None:
        db = self._require_db()
        with self._lock:
            row = db.execute("SELECT * FROM tool_calls WHERE id=?",
                             (call_id,)).fetchone()
            if row is None:
                return None
            cols = [d[0] for d in db.execute(
                "SELECT * FROM tool_calls LIMIT 0").description]
        rec = dict(zip(cols, row))
        rec["request_json"] = _json_load_tolerant(rec["request_json"])
        rec["response_json"] = _json_load_tolerant(rec["response_json"])
        if "coercion" in rec:
            rec["coercion"] = _json_load_tolerant(rec["coercion"] or "{}")
        if "perf_json" in rec:
            rec["perf_json"] = _json_load_tolerant(rec["perf_json"] or "{}")
        return rec

    #: tool_call_stats cache omru (sn). Overview 5 sn'de bir sorar; yazimlar
    #: cache'i aninda gecersiz kilar, bu yuzden bayat sonuc donmez.
    _STATS_TTL = 4.0

    def tool_call_stats(self) -> dict[str, Any]:
        cached = self._stats_cache
        now = time.time()
        if cached is not None and now - cached[0] < self._STATS_TTL:
            return dict(cached[1])
        db = self._require_db()
        today = now - 86400
        with self._lock:
            total = db.execute(
                "SELECT COUNT(*) FROM tool_calls WHERE ts>?",
                (today,)).fetchone()[0]
            last = db.execute(
                "SELECT MAX(ts) FROM tool_calls").fetchone()[0]
        result = {"today": total, "last_call_ts": last}
        self._stats_cache = (now, dict(result))
        return result

    def tool_call_clients(self, limit: int = 100) -> list[str]:
        limit = max(0, min(int(limit), 100))
        cached = self._tool_clients_cache
        if cached is not None:
            return list(cached[:limit])
        db = self._require_db()
        with self._lock:
            rows = db.execute(
                """SELECT client FROM tool_calls
                   GROUP BY client ORDER BY MAX(ts) DESC LIMIT ?""",
                (100,),
            ).fetchall()
        result = tuple(str(row[0]) for row in rows if row[0])
        self._tool_clients_cache = result
        return list(result[:limit])

    def tool_usage_by_tool(self) -> dict[tuple[str, str], dict[str, Any]]:
        # Toplama DB'de yapilir (eskiden tum tablo Python'a cekilip donguyle
        # toplaniyordu). last_status/last_client KESIN olarak en son cagri
        # satirindan gelir: ROW_NUMBER ... ORDER BY ts DESC, id DESC ile ayni
        # ts'de bile id tie-break'i deterministik secer (bare-column MAX'in
        # eslik belirsizligi giderildi). Window fonksiyonlari SQLite 3.25+
        # gerektirir; Python 3.11+ bundled surumu (>=3.35) destekler.
        cached = self._tool_usage_cache
        if cached is not None:
            return {key: dict(value) for key, value in cached.items()}
        db = self._require_db()
        with self._lock:
            rows = db.execute(
                """SELECT mcp, tool, call_count, last_used, avg_duration_ms,
                      status AS last_status, client AS last_client
               FROM (
                 SELECT mcp, tool, status, client,
                        COUNT(*)        OVER (PARTITION BY mcp, tool) AS call_count,
                        MAX(ts)         OVER (PARTITION BY mcp, tool) AS last_used,
                        AVG(duration_ms) OVER (PARTITION BY mcp, tool)
                            AS avg_duration_ms,
                        ROW_NUMBER()    OVER (PARTITION BY mcp, tool
                            ORDER BY ts DESC, id DESC) AS rn
                 FROM tool_calls
               ) WHERE rn = 1"""
        ).fetchall()
        result = {
            (mcp, tool): {
                "call_count": call_count,
                "last_used": last_used,
                "last_status": last_status,
                "last_client": last_client,
                "avg_duration_ms": float(avg or 0.0),
            }
            for mcp, tool, call_count, last_used, avg,
            last_status, last_client in rows
        }
        self._tool_usage_cache = result
        return {key: dict(value) for key, value in result.items()}

    def export_tool_calls(self, fmt: str = "json") -> str:
        rows = self.tool_calls(limit=10000)
        if fmt == "csv":
            import csv
            import io
            buf = io.StringIO()
            if rows:
                writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            return buf.getvalue()
        return json.dumps(rows, ensure_ascii=False, indent=2)
