"""Runtime orkestrasyon paketi.

MCP-CORE bir MCP baslaticisi degil, COK SAYIDA bagimsiz MCP server icin
runtime orkestratoru/kurucusudur. Bu paket, her MCP tarifinin KENDI
runtime gereksinimlerini (Python/Node/uv surumu-araligi, paket yoneticisi,
docker/binary) dinamik cozen, dogrulayan ve guvenli calistiran katmandir.

Modul haritasi:
  versions.py      — surum ayristirma + aralik eslestirme (python/node/semver)
  requirements.py  — RuntimeRequirement modeli + runtime_hash
  validation.py    — runtime yolu dogrulama (ag/OneDrive/reparse/mod kurallari)
  uv.py            — guvenli uv calistirma katmani (env+cwd zorlamali)
  python.py        — surum-bagimsiz Python cozumu (managed/system/uv fallback)
  node.py          — surum-bagimsiz Node cozumu + npm/pnpm/yarn secimi

`mcpcore.modules.runtimes.RuntimesModule` uyumluluk yuzu olarak kalir ve
buradaki fonksiyonlara delege eder. Bu paket `mcpcore.modules.*` import
ETMEZ (dongusel bagimlilik yasak).
"""

from .requirements import (RuntimeRequirement, RuntimeSpec,   # noqa: F401
                           normalize_requirement, runtime_hash)
from .validation import (RuntimePathError,                    # noqa: F401
                         validate_runtime_path)
from .uv import (UvError, UvUntrustedMountError,              # noqa: F401
                 build_safe_uv_env, run_uv, run_uv_pip_install,
                 run_uv_python_install, run_uv_venv, safe_uv_cwd,
                 uv_diagnostics)
from .python import (ResolvedPython, resolve_python,          # noqa: F401
                     validate_venv_interpreter)
from .node import ResolvedNode, resolve_node                  # noqa: F401
