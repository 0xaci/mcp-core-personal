"""Uygulama kendi-kendine guncelleme paketi.

Modul haritasi:
  state.py      — faz sabitleri + kalici durum anahtarlari
  helper.py     — bekleyici PowerShell betigi uretimi/baslatma
  verifier.py   — surum karsilastirma + helper sonuc JSON degerlendirme
  downloader.py — latest.json ayristirma + sha256

Koordinator `mcpcore.modules.app_update.AppUpdateModule`dir (kernel modulu;
StateModule/EventBus baglari orada). Ag fonksiyonlari (download/urlopen)
KASITLI olarak koordinatorde kalir: testler o modul adlarini yamalar ve
retry politikasi kullanici-gorunur davranistir.
"""

from .state import (PHASE_AVAILABLE, PHASE_CHECKING,          # noqa: F401
                    PHASE_COMPLETED, PHASE_DOWNLOADED,
                    PHASE_DOWNLOADING, PHASE_FAILED,
                    PHASE_HELPER_STARTED, PHASE_IDLE,
                    PHASE_INSTALLING, PHASE_PREPARING,
                    PHASE_RESTARTING, PHASE_VERIFYING, STATE_NS)
from .helper import (build_helper_script, powershell_exe,     # noqa: F401
                     ps_single_quote)
from .verifier import (helper_failure_reason, is_newer,       # noqa: F401
                       read_helper_result, version_parts)
from .downloader import parse_latest_payload, sha256_file     # noqa: F401
