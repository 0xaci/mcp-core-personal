"""UI Shell — MCP-CORE Personal masaustu paneli.

Tek sayfalik SPA; gateway GET / uzerinden servis eder. Yerel API'yi
(/api/*) kullanir; kimlik gerektirmez (yalniz 127.0.0.1 dinlenir).

HTML/CSS/JS artik mcpcore/web altinda AYRI dosyalardadir:
  mcpcore/web/templates/dashboard.html  — iskelet (marker'li)
  mcpcore/web/static/css/app.css        — tum stiller
  mcpcore/web/static/js/app.js          — tum uygulama JS'i

Bu modul dosyalari IMPORT sirasinda tek DASHBOARD_HTML metnine birlestirir;
gateway ayni sabiti ayni token degisimleriyle (__MCPCORE_LANG__ vb.) servis
eder. Davranis birebir korunur: sozlesme testleri DASHBOARD_HTML icerigini
dogrulamaya devam eder. PyInstaller build'i mcpcore\\web'i data olarak ekler
(scripts/build_exe.ps1 $DataFiles); pyproject package-data da icerir.
"""

from __future__ import annotations

from pathlib import Path

_WEB_ROOT = Path(__file__).resolve().parent.parent / "web"

#: dashboard.html icindeki yer tutucular (tekil; birlestirmede 1 kez degisir).
_CSS_MARKER = "__MCPCORE_INLINE_CSS__"
_JS_MARKER = "__MCPCORE_INLINE_JS__"


def _read_web(rel: str) -> str:
    path = _WEB_ROOT / rel
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:                      # paketleme hatasi: NET mesaj
        raise RuntimeError(
            f"Dashboard varligi eksik: {path} — kurulum/paketleme "
            "mcpcore/web dosyalarini icermiyor.") from exc


def _assemble_dashboard_html() -> str:
    """Iskelet + CSS + JS'i tek HTML'e birlestir (marker basina 1 degisim)."""
    html = _read_web("templates/dashboard.html")
    html = html.replace(_CSS_MARKER, _read_web("static/css/app.css"), 1)
    html = html.replace(_JS_MARKER, _read_web("static/js/app.js"), 1)
    return html


DASHBOARD_HTML = _assemble_dashboard_html()
