# Application screenshots

These are **real in-app screenshots** of MCP-CORE Personal, captured from the
running dashboard. The homepage "Screens" section renders them automatically.

## Included (live captures)

| Filename             | Screen                                  |
|----------------------|-----------------------------------------|
| `dashboard.png`      | Home Dashboard                          |
| `mcp-search.png`     | MCP Search / Discovery (MCP Kataloğu)   |
| `installed-mcps.png` | Installed MCP Servers                   |
| `runtime-center.png` | Runtime Center (Runtime Merkezi)        |
| `ai-apps.png`        | AI Applications                         |
| `gateway.png`        | Local Gateway                           |

## Not auto-captured

- **`tool-calls.png`** — the Tool Calls page opens a live SSE stream, so a
  headless screenshotter never reaches a "page idle" state and the capture
  hangs. Grab it manually from a normal browser at
  `http://127.0.0.1:8787/?page=calls` if you want to add it, then list it in
  `includes/config.php` (`SCREENS`).
- **`updates.png`** — the update center lives inside the Runtime/Settings
  screen (already shown via `runtime-center.png`).
- **`tray-icon.png`** — the tray icon is a Windows desktop element, not a
  browser page; capture it from the system tray if desired.

## How to capture more

1. Run the app (or `python run.py`) and open the dashboard.
2. Navigate to a tab (`?page=home|search|installed|settings|clients|gateway`).
3. Capture at ~1600×1000 (16:10), PNG. The grid uses `object-fit: cover` from
   the top, so a clean top-aligned capture looks best.
4. Save here and add the filename to `SCREENS` in `includes/config.php`.

Real product screenshots only — no generic mockups or stock images.
