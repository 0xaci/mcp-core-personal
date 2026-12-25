"""Package entrypoint for ``py -m mcpcore``.

CLI mantigi ``run.py`` (depo kokunde top-level modul, pyproject'te
``py-modules = ["run"]`` ile paketlenir) icindedir. ``python -m mcpcore``
farkli bir calisma dizininden cagrildiginda ``run`` sys.path'te olmayabilir
(``ModuleNotFoundError: run``); bu yuzden paketin UST dizinini
(kaynak yerlesiminde ``run.py``'nin durdugu yer) ice aktarmadan once yola
ekleriz. Kurulu (wheel) ortamda ``run`` zaten top-level modul oldugu icin
dogrudan bulunur.
"""

from __future__ import annotations

import os
import sys


def _import_cli():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        from run import cli
    except ModuleNotFoundError as exc:
        if exc.name != "run":
            raise
        raise SystemExit(
            "MCP Core baslatici (run) bulunamadi. Depo kokunden "
            "'python -m mcpcore' veya 'python run.py' calistirin."
        ) from exc
    return cli


def main() -> int:
    cli = _import_cli()
    return cli()


if __name__ == "__main__":
    sys.exit(main())
