# Changelog

## 2.1.2

- The recommended catalog is now fully translated: in the English interface,
  server descriptions, requirements, form fields and hints were still shown in
  Turkish.
- Catalog search now matches English words. Searching for "database" or
  "browser" used to return nothing from the recommended catalog.
- Translated the remaining Turkish text on the first-run, install, gateway,
  Power-Boost and tool activity screens.
- The project is now open source under the MIT License. The former end user
  license agreement was removed.

## 2.1.1

- Power-Boost is now a first-class release component: the current
  MCP-Power-Boost.exe is built with 2.1.1 version metadata, validated against
  the bundled catalog, included in every installer, exposed from the app's
  Power-Boost page, and added to the Start menu. Its managed-Python discovery
  now follows the application's current LocalAppData runtime root before
  considering legacy ProgramData remnants.
- Power-Boost target discovery now prefers canonical catalog IDs but safely
  accepts exact package/source matches and distinctive localized IDs such as
  `bilgisayar-kontrol-ocr`. Short generic substrings can no longer attach a
  Boost to an unrelated MCP. Missing or malformed extension descriptors are
  reported as broken installations instead of disappearing from inventory,
  and the release audit compiles every embedded Boost server before packaging.
- Live Power-Boost tools are advertised before base tools while preserving the
  complete 237-tool catalog. AI connectors that silently retain only a prefix
  no longer drop all Boost tools; unrestricted clients still receive every
  tool, while the always-first catalog/dispatcher keeps any client-limited base
  tools reachable. Gateway metadata reports the Boost count separately.
- Cancelling an in-flight HTTP MCP request no longer returns its keep-alive
  connection or pool slot while the underlying worker thread is still using
  it. This closes an intermittent protocol-corruption race that could make the
  next invocation fail or appear to route incorrectly after a cancellation.
- A remote `tools/call` is no longer retried after an ambiguous connection
  failure. The server may already have performed the action before the socket
  was lost, so retrying through another connection could execute it twice.
- Backup inventory, backup preview, diagnostics ZIP creation, and Explorer
  launch now run outside the gateway event loop. Large histories and logs no
  longer pause unrelated tool calls; concurrent diagnostics exports use unique
  filenames, and a broken/disappearing archive cannot fail the whole list.
- The explicit unsigned diagnostic build now handles both Windows Application
  Control failure modes: a process-start rejection and a shell that starts but
  exits after its embedded unsigned backend is blocked. Signed release builds
  remain strict and cannot use this fallback.
- Gateway invocation now accepts valid JSON-RPC 2.0 calls on connector or
  reverse-proxy path variants instead of returning HTTP 404 after successful
  discovery on `/mcp`. Public access-key and Origin checks remain identical on
  compatibility routes.
- Power-Boost descriptors added, updated, disabled, or removed while an MCP is
  running are reconciled into the live runtime and tool catalog. Boost Center
  now locates gateways from the active instance lock and configured custom port
  as well as the default range, closing the UI-versus-AI catalog gap without a
  manual MCP restart.
- Remote MCP HTTP errors now include a redacted endpoint, status, and bounded
  response detail. A `tools/call` that receives an HTTP response is never sent
  again through the fallback transport, preventing duplicate side effects.
- Power-Boost changes now propagate through a real Streamable HTTP SSE
  `notifications/tools/list_changed` channel. The gateway no longer advertises
  dynamic tool-list support without delivering the corresponding notification,
  which left AI sessions on their pre-Boost catalog (for example 189 tools
  while the live UI showed 237).
- Two always-first compatibility tools expose bounded search over the complete
  live catalog and dispatch a selected tool. All tools remain reachable when an
  AI client applies its own direct-tool/context limit; destructive dispatches
  retain conservative approval annotations.
- The Gateway page records the exact catalog revision and count most recently
  delivered to each connected AI session and identifies clients that still
  need a refresh. ChatGPT published apps may still require the platform's
  explicit Actions refresh after a server-side tool change.
- Concurrent Streamable HTTP tool calls now use a bounded persistent connection
  pool instead of serializing behind one HTTP/1.1 socket. Live Tool Calls UI
  updates reconcile SSE rows locally rather than refetching three APIs and
  rerunning history aggregates on every start/finish event.
- Tool-history filters have composite SQLite indexes; client and per-tool usage
  aggregates are cached with write-triggered invalidation.

- A downstream MCP server that sends a request to the gateway (`ping`,
  `roots/list`, `sampling/createMessage`) now always receives a reply. Such
  requests were silently dropped, so a server waiting on the response blocked
  its own handler and the tool call stayed pending until the 300-second
  ceiling. Unsupported methods get a JSON-RPC `-32601` instead of silence.
- stdio writes are now covered by the call timeout. When a server stopped
  reading its stdin (hung handler, full pipe buffer), `drain()` waited
  forever and the call never timed out at all; it now fails within the
  requested timeout. The `notifications/initialized` write is bounded by the
  initialize budget for the same reason.
- Tool-call argument summaries no longer serialize the whole argument tree.
  A 5 MB argument (file content, base64 image, long prompt) cost about 12 ms
  of JSON encoding on the response path *before* the tool RPC, only for the
  first 500 characters to be kept; the summary is now bounded and costs
  microseconds regardless of input size.
- Successful tool calls no longer perform two SQLite reads on the hot path:
  the cached session client short-circuits the lookup it was meant to avoid,
  and the type-coercion retry setting is read only when a retry is actually
  considered.

## 2.1.0

- Manual MCP installation now follows the planned scan-first workflow. The
  app resolves `server.json` and catalog/registry metadata without executing
  target code, presents detected fields and preflight requirements, and installs
  only the reviewed server-side recipe identified by an expiring `scan_id`.
- Remote `server.json` discovery accepts only bounded public HTTPS metadata,
  pins DNS-vetted public IPs to the TLS socket, validates and re-pins every
  redirect, and rejects credentials and local/private targets. Executable
  metadata matches require exact package, URL, or complete command identity.
- Template-only URL/command values no longer become environment variables or
  HTTP headers. Source updates preserve explicit user overrides without
  overwriting changed source defaults with the previous merged environment.
- The detached Windows update helper now repeats both SHA-256 and exact signer
  verification after waiting for app shutdown and immediately before launching
  Setup, closing the replacement window between backend validation and launch.
- Full uninstall cannot recursively erase a drive root, arbitrary custom MCP
  container, or user-selected application directory. External MCP roots are
  cleaned by validated manifest ownership, unrelated files are preserved, and
  incomplete purge now returns a failure instead of silently claiming success.
- Plain npx, pip, and Docker recipes now bind their implied runtime needs into
  the actual install gate, so missing Node/Python/Docker is handled before any
  package mutation instead of failing partway through installation.
- Project-wide Python static typing is now clean and configured as a repeatable
  quality gate. Unattached modules report a deterministic lifecycle error, and
  Windows/POSIX desktop paths no longer rely on ambiguous platform types.
- The base Python package has no legacy desktop UI dependencies; Pillow,
  pystray, and pywebview remain available through the explicit `desktop` extra
  for source compatibility. Wheel metadata and static-data packaging now build
  without setuptools deprecation or namespace warnings.

- Windows shell now extracts embedded backends by SHA-256 content identity,
  preventing an older same-size executable from surviving an application
  update and avoiding replacement failures when an old binary is still locked.
- The tray/window **Open Logs** action now awaits and validates the backend
  request instead of disposing its HTTP client while the request is in flight.
- WebView2 navigation and host messages are pinned to the active dashboard's
  exact local origin, including its port; unrelated localhost services can no
  longer issue privileged shell commands.
- Management routes now verify the actual TCP peer is loopback in addition to
  validating Host and Origin, so a spoofed `Host: localhost` cannot expose the
  dashboard when a development bind address is widened.
- Runtime and update downloads no longer fall back to certificate-free TLS.
  Windows enterprise certificate stores remain supported, but unverifiable
  executable content is rejected. Executable downloads also reject plain HTTP
  and HTTPS redirects that downgrade to an insecure protocol.
- Direct managed-Python archive extraction now rejects links, special members,
  path escapes, and oversized expanded payloads without relying on the
  deprecated `tarfile.extractall` default behavior.
- Python, package, native shell, manifest, and installer fallback versions are
  synchronized at 2.1.0; build scripts explicitly stamp shell file metadata.
- Release builds default to an unobfuscated PyInstaller backend for Windows
  Application Control compatibility; PyArmor is now explicit opt-in. Installer
  switch forwarding is fixed and the backend smoke test has a hard 30-second
  timeout instead of hanging indefinitely behind a hidden error dialog.
- Release installers now require a Windows certificate-store Code Signing
  certificate and Authenticode-sign the embedded backend, outer WebView2 shell,
  and final installer. Every signature is verified before packaging continues;
  unsigned output is available only through an explicit local-test switch.
- The embedded desktop backend no longer bundles the unused legacy `pywebview`,
  `pythonnet`, `pystray`, Pillow, CLR loader, and UI-only transitive stack. The
  distributed UI and tray are provided by the .NET WebView2 shell, so removing
  those native dependencies reduces package size, startup work, and Windows
  Application Control exposure without changing source mode.
- The Windows shell now uses WebView2 SDK 1.0.4129.50. The installer no longer
  reports success when the mandatory .NET Desktop Runtime could not be
  downloaded, installed, or verified; it keeps the user in setup with a clear
  Turkish/English recovery message instead of installing an app that cannot run.
- Self-update now pins the downloaded setup to the exact Authenticode signer of
  the installed shell, and rechecks both that signer and the published SHA-256
  immediately before launch. Metadata and installer downloads are size-bounded,
  installer execution is time-bounded, and remote metadata can no longer inject
  command-line switches.
- Installer-downloaded WebView2 and .NET bootstrapper executables are checked
  against the Windows Authenticode trust chain and Microsoft publisher identity
  before execution. A proxy or download failure cannot turn a prerequisite
  fetch into execution of an untrusted binary.
- Uninstaller `--purge` now receives the same install-mode and data-root
  environment as the normal backend, has a two-minute upper bound, propagates
  its exit code, and kills a stuck process tree instead of hanging uninstall.
  Stale hash-named embedded backends are pruned on later launches, and the
  shell's offline Open Logs fallback resolves the real installation paths.
- Installer builds now discover a standard per-user Inno Setup installation
  under LocalAppData in addition to PATH and system-wide Program Files paths.
- The 2.1 Inno script is compiled as part of the verified packaging path; this
  caught and fixed a Pascal `StringChangeEx` return-type misuse in prerequisite
  signature escaping that source-only checks could not detect.
- Runtime prerequisite detection now checks actual WPF framework files instead
  of trusting any version-named directory, verifies WebView2 again after its
  installer exits, and accepts documented restart-required success outcomes.
- Clean uninstall/purge no longer spends up to roughly 22 seconds probing eleven
  unused ports serially. It uses the authoritative instance lock first and a
  concurrent short legacy compatibility scan only when necessary.
- Fresh installs no longer grant all local Windows users modify access to a
  shared `{app}\data` directory. MCP credentials and state are account-private
  under LocalAppData; upgrades preserve legacy `{app}\data` with real content.
- Update metadata now requires both an HTTPS installer URL and a complete
  64-hex SHA-256 value; missing or malformed integrity metadata fails closed.
- Extracted embedded-backend caches use the full SHA-256 identity and verify
  cached and newly written bytes before execution; a corrupt or replaced cache
  is never trusted merely because its filename exists.
- Packaging smoke-tests the final outer shell after signing by exercising its
  embedded-backend extraction and `--version-file` CLI chain, with a hard
  30-second bound.
- Silent/enterprise uninstall no longer blocks behind an invisible data-purge
  prompt; it safely preserves user data, while interactive uninstall retains
  the explicit full-purge choice.
- Native WPF loading, error, retry, background notice, and tray-menu surfaces
  now follow the same Turkish/English setting as the dashboard. The shell uses
  `--lang` or the Windows UI culture before backend startup, then adopts the
  persisted backend language as soon as settings are available and switches
  live when the dashboard language changes.
- The single-instance named pipe is restricted to the current Windows user,
  accepts only exact bounded JSON messages, and times out stalled clients so one
  local process cannot indefinitely block instance activation.
- Backend arguments are represented with Windows-safe structured process
  arguments, malformed or null shell settings recover to bounded defaults, and
  shell readiness requires a fresh 256-bit startup token echoed by the child
  backend rather than accepting a stale unrelated localhost process.
- Backup previews cap manifest expansion at 1 MiB and report exact totals plus
  truncation state instead of presenting the first 500 entries as the full
  archive. Long MCP tool aliases now use a 64-bit SHA-256 suffix rather than a
  collision-prone 32-bit suffix.
- MCP install, update, repair, and removal operations are serialized per MCP
  and transactionally rolled back. Stable source IDs prevent duplicate
  installs, actual npm/pip package versions are recorded, and failed updates
  no longer silently discard the last known-good manifest or running state.
- Application update checks, downloads, and launches are serialized and use a
  single validated metadata snapshot. Staged files are bounded and cleaned,
  the helper requires the real parent PID, and installation fails closed if
  the application or shell process does not actually exit.
- MCP startup cancellation and stop races now close partially opened streams
  and processes deterministically. Stdio calls reject closed transports, tool
  concurrency is bounded, and tunnel open/close/download operations cannot
  race or leak log tasks and failed processes.
- Backup restore now accepts its own metadata while rejecting executable
  package injection, duplicate destinations, oversized streaming payloads,
  and partial multi-file replacement. AI-client configuration backups are
  validated and atomically restored with bounded retention.
- The local HTTP gateway rejects ambiguous duplicate framing headers and all
  unsupported transfer encodings, closing a request-smuggling/keep-alive
  desynchronization path. API JSON bodies must be objects and failed Node
  runtime updates restore MCPs that were running before the attempt.
- Public website counters now use a dedicated shared/exclusive lock and atomic
  replacement. Rating cookies are range-validated and Secure/HttpOnly, failed
  writes do not consume a vote, and download/rating endpoints enforce their
  advertised HTTP methods.
- The bilingual public website now presents the 2.1 product accurately with
  stronger search-intent content, canonical/hreflang metadata, Organization,
  WebSite, SoftwareApplication and Breadcrumb JSON-LD, crawl-safe endpoint
  rules, fixed image dimensions, accessible navigation and a more complete
  responsive conversion flow. Structured claims remain tied to visible real
  data; the signed stable download channel is not misrepresented as 2.1.
- Package-managed MCPs never fall back to network `npx` downloads or guessed
  Python module names during `initialize`. Updates must resolve the installed
  package's declared local npm `bin` or Python `console_scripts` entry and pass
  the protocol probe, otherwise the previous version is restored immediately.
- Update checks reconcile legacy manifest versions with the package actually
  installed, compare unconstrained packages against npm/PyPI rather than
  unrelated catalog display versions, detect source-recipe drift separately,
  and understand common PEP 440 alpha/rc/dev/post versions. Same-version repair
  can no longer downgrade a package because of a stale catalog label.

## 2.0.6

### Performance
- Dashboard GPU usage reduced substantially: all `backdrop-filter` blur layers (cards, sidebar, drawer, sticky table headers, sticky save bar) were replaced with equivalent opaque backgrounds. Blur forced the GPU to re-composite on every paint — especially while scrolling tables. Infinite animations were simplified: the busy-bar now animates with `transform` (compositor-only) instead of `left`, live tool-call rows no longer pulse per-row, and the OS "reduce motion" preference now disables all animations.
- Desktop shell no longer consumes idle CPU/GPU forever after startup: the loading screen's indeterminate progress bar is now actually stopped when hidden (a known WPF issue — the animation keeps running even when collapsed), and the WebView2 renderer is suspended while the app sits in the tray (same mechanism as Edge tab sleep) and resumed when the window is reopened.
- Tool-call recording (SQLite writes + JSON serialization) moved off the event loop onto a worker thread: heavy tool-call traffic no longer stalls the dashboard and the MCP proxy.
- Faster startup: the tool-call history pruning no longer runs before the first window paint (it now runs in the background with an index-friendly query), and MCP autostart is bounded so many enabled MCPs no longer spawn all at once and briefly overload the machine.
- Dashboard page and overview statistics are now cached server-side; the live tool-call table refreshes with a short debounce instead of a full rebuild per event; background polling pauses while the window is hidden.

### Changed
- Default MCP `initialize` timeout lowered from 120 s to 45 s (an unresponsive MCP no longer hangs around for minutes at startup; genuinely slow servers can still override this per-recipe up to 600 s).

## 2.0.5

### Fixed
- "Install and Restart" (and other confirmation-gated actions: quit, remove/repair/rollback MCP, restore backup, move install directory, update all runtimes) no longer silently do nothing. The dashboard used the native `confirm()` dialog, which is unreliable inside the WebView2/WPF host (known script-dialog reentrancy issue) — it could return false without ever showing, so the button appeared dead. All confirmations now use an in-page modal that works everywhere (Enter = continue, Esc = cancel).
- Errors thrown by button actions are no longer silently swallowed: any unhandled failure now surfaces as a visible error toast.

### Added
- On launch, when a new version is available, a 5-second notification toast is shown ("New version available: vX — you can install it from the Settings page"). Shown once per session; respects "Remind me later".

## 2.0.4

### Fixed
- In-app self-update now completes cleanly end to end. Previously only the Python backend exited before the installer started, while the desktop shell (`MCP-CORE-Personal.exe`) kept running: it held the single-instance mutex and the EXE file lock, showed a misleading "backend connection lost" error during the update, and its Retry button could launch a new backend mid-install and corrupt the update. The backend now writes an update-restart marker before spawning the installer helper; the shell recognizes it and exits silently, and the helper waits for the shell process to fully exit (releasing all locks) before starting the installer. The installer's force-close remains as a safety net only.

## 2.0.3

### Fixed
- MCP installs no longer fail when a community package's unpinned dependency releases a breaking version after the MCP was published (e.g. an OCR library removing a class the MCP imports). The install verification now detects the import-failure signature, automatically downgrades the offending dependency to the newest version that existed on the MCP's own release date (the combination its developer actually tested), and re-verifies. Fully package-agnostic; works on every machine, including uv-blocked (os error 448) systems, and if the repair is not applicable the original error is reported unchanged.

## 2.0.2

### Fixed
- Installer no longer appears frozen: process kill/cleanup now runs only when the app is actually running, previous-version cleanup shows a visible progress page, and the wizard detects update vs fresh install (update flow skips already-answered pages and shows "vX -> vY" on the welcome page).
- Uninstaller now removes the extracted backend cache under `%LOCALAPPDATA%\MCPCorePersonal` and shows status text during long steps; full purge also covers the user-mode data root.
- Windows "untrusted mount point (os error 448)" is now solved definitively: the first 448 marks the machine as uv-incompatible (junction traversal is blocked system-wide there); all later MCP installs skip uv entirely — an existing Python matching the package's `requires-python` range is used, or the requested CPython is downloaded directly from python-build-standalone (plain folder, no junctions), the venv is created with stdlib `-m venv` and packages install via the venv's own pip. Fully version- and MCP-agnostic.
- App self-update is now verified end-to-end: a helper process records the installer PID and exit code to a result JSON, and the next launch reports the exact failure reason instead of treating "installer launched" as success.
- English UI no longer shows Turkish text: all remaining UI strings and backend-generated error messages are translated (server-side i18n catalog + client-side dictionaries), locked by regression tests.

### Changed
- Install mode (per-machine / per-user) is now persisted by the installer and honored by all path resolution; per-user installs never touch Program Files/ProgramData.
- Dashboard UI refreshed (V11): consistent content width on every page, modern navigation with active indicators, unified card/button/table styling, keyboard focus outlines.
- Managed Node/uv downloads now stage on the same volume as the runtime root and are activated atomically after validation.
- Internal restructuring: dashboard HTML/CSS/JS split into `mcpcore/web/`, update flow split into `mcpcore/update/`, runtime resolution into `mcpcore/runtimes/` (behavior preserved; 280+ tests).

## 2.0.1

### Fixed
- Boost Center (`MCP-Power-Boost.exe`) could not find installed MCPs: the standalone tool now discovers the real data root even when it runs from a different folder — it reads the Inno Setup install location from the registry and probes `{install}\data`, `%LOCALAPPDATA%\MCP-CORE Personal`, the co-located `<exe>\data`, and the legacy home, picking the location that actually holds installed MCPs (honoring a custom `mcps_dir`).
- The install directory's `\data` folder no longer stays empty: the .NET launcher now passes the install directory to the backend (`MCPCORE_INSTALL_DIR`), so application data (mcps, configs, logs, history) is written to `{app}\data` next to the executable as the installer intends. The backend runs from an extracted temp location and previously could not know the install path.
- The frozen backend now writes a `home-redirect.txt` pointer when it auto-selects a data root, so external tools can locate it without guessing.
- Full uninstall (`--purge`) now also removes the shared machine root, preventing orphaned managed runtimes.

### Changed
- Managed language runtimes (`runtimes/` — node/python/uv/binaries) and application runtime state (`runtime/` — lock files) now live in the shared machine root `%PROGRAMDATA%\MCP-CORE Personal`; the rest of the data (mcps, configs, logs, history) lives in `{app}\data`. Shared runtimes survive app reinstalls/updates and are reused across users instead of being re-downloaded. In dev/test (`MCPCORE_HOME` set) everything stays under one root.

## 2.0

### Added
- Catalog entries now carry machine-readable structured requirements (runtime/system/platform requirements, postinstall) processed by preflight.
- Tool call detail shows which arguments were coerced to the schema type.
- AI client connect now reports config validity, gateway reachability, mcp-remote bridge readiness and warnings instead of assuming success.
- Diagnosis-driven repair (`repair_mcp`): distinct from update — only reinstalls on broken package/runtime, otherwise returns a clear user action (configure / start Docker / check URL).

### Changed
- `python -m mcpcore` resolves the launcher regardless of working directory.
- Node `engines.node` compatibility now understands `^`, `~`, `x` and `||` ranges.
- Graceful shutdown prefers a clean process unwind; `os._exit` is now only a watchdog last resort.

## 1.8

### Added
- Windows tray icon with Open Dashboard / Start All / Stop All / Restart / Show Logs / Settings / Quit actions.
- Browser app manifest (`/manifest.webmanifest`), multi-size icons and app-style (Edge/Chrome `--app`) launch support.
- Windows launcher lifecycle: single-instance reuse, `--open`, `--background`, `--quit`, `--restart`, `--status`.
- Redesigned Dashboard command center with status KPIs, quick actions, "Needs Attention" and "Next Best Action".
- Improved Discover MCPs page and generic 4-step install wizard with progress and result guidance.
- Improved Installed MCPs management with a detail drawer and generic tool inventory.
- MCP Profiles for grouping installed MCPs by personal task and starting/stopping them together.
- Improved Gateway and AI Apps connection center with a generic connection test and browser-app guidance.
- Activity view with event filters and a Help/Diagnostics page with diagnostic-bundle export.
- Hardened Runtime Center: install missing runtimes, update individual runtimes and a deterministic queued "Update All" with per-runtime results and partial-failure reporting.
- Boost Center page over existing generic boost descriptors, and Backup & Move polish (preview, reminder, open folder, move directory).
- Full Turkish/English text coverage for all new v2.0 UI.

### Changed
- Centralized app metadata (`mcpcore/appmeta.py`); version, name and identity read from one place.
- Improved Windows-only startup and lifecycle behavior.
- Improved packaging and installer identity (icon, shortcuts target `--open`, startup task uses `--background`).

### Removed
- Boost Center page and its API/backend (`/api/boosts*`); Power-Boost extension
  *execution* (already-installed extensions still load and merge tools) is
  unaffected, only the catalog/install/manage UI is gone.
- MCP Profiles (grouping, filtering, auto-start-profile setting) and its
  `/api/profiles` backend.
- Dead legacy page code unreachable from the router: `renderHomeLegacy`,
  the v1 `renderSettings` (and its Node/uv/Build Tools install helpers,
  superseded by Runtime Center's generic install/update actions) and the
  v1 `renderBackup`.

### Fixed
- Duplicate app-instance handling on repeated launches.
- Clean quit behavior from app UI and tray (gateway, MCP processes and background tasks stopped).
- First Run tab now hides once the wizard is completed (completion derived from `completed_at` instead of an unset flag).
- Browser tab/app icon now loads reliably (cache-busted icon links + apple-touch-icon); no more default globe.
- Boost Center descriptor catalog (`tools/mcp_extender.py`) is bundled into the packaged EXE, so the built app no longer shows an empty Boost Center.
- Removed the redundant "use like an app / pin to taskbar" guidance cards from the Gateway page (the app already opens app-style).
- Faster perceived navigation with an instant loading indicator on page switches.
- Removed a duplicate `openAppWindow` definition, the dead legacy Update-All branch and orphaned Gateway i18n entries.
- Reorganized the Runtime Center & Settings page into a clean Turkish card grid with a dedicated save bar; removed the "Open in App Window" button and its now-dead `openAppWindow` helper.
- Turkish UI consistency pass across menus: replaced stray English section titles, labels and filters with Turkish (Runtime Center/Settings, Boost Center, Activity filters, Diagnostics, Backup, MCP detail) while keeping the English translations for EN mode.
- Long file paths in the runtime table and settings cards now truncate with a tooltip instead of forcing wide horizontal scroll.
- Slow page navigation: `RuntimesModule.info()`/`runtime_updates()` ran
  `--version` subprocesses and online update checks synchronously on the
  asyncio event loop on nearly every Home/Runtime Center load, blocking all
  other requests; now short-TTL cached and run off-thread.
- App icon not showing reliably (Explorer/taskbar): the 256px ICO frame was
  stored as raw BMP, which some Windows icon caches fail to load; it is now
  stored PNG-compressed as the format requires.
- `build_installer.ps1` read the version with a regex that could never match
  `mcpcore/__init__.py` (`__version__ = APP_VERSION`, not a literal string),
  so every installer build failed at the version-detection step; it now reads
  `mcpcore/appmeta.py:APP_VERSION` and cross-checks `pyproject.toml`.
- Tool Calls page now streams new calls via SSE (`/api/toolcalls/stream`)
  instead of polling every 5 seconds.
- Runtime Center's table merges installed/latest version into one column and
  is now visually separated from the General Settings section below it.
- `build_exe.ps1`/`build_installer.ps1` now emit a SHA-256 checksum next to
  the raw EXE (not just the installer), run the test suite before building
  by default (`-SkipTests` to opt out), and the `.bat` wrappers surface a
  clear failure message and non-zero exit code instead of silently pausing.

## 1.0.0

- Initial personal Windows application baseline.
- Local MCP gateway, generic catalog, install flow, runtime checks, AI app connection helpers and backup support exist as the starting point for the v1.0 to v2.0 plan.
