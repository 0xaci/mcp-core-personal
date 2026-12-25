# Architecture

MCP Core Personal is a Windows-only, local-first MCP control center for one user.

## Runtime Shape

- `run.py` loads language, chooses a free localhost port and starts the app.
- `mcpcore/__main__.py` lets `py -m mcpcore` use the same launcher.
- `mcpcore/__init__.py` builds the module kernel.
- `mcpcore/kernel.py` starts and stops modules in dependency order.

## Modules

- `state.py`: SQLite key-value settings and tool call history.
- `sources.py`: Generic MCP catalog adapters and install recipes.
- `runtimes.py`: Windows runtime discovery and managed runtime helpers.
- `installer.py`: Generic MCP install, update, backup and restore workflows.
- `runtime.py`: Generic MCP process/session handling, tool discovery and tool calls.
- `aiconfig.py`: Local AI app connection helpers.
- `tunnel.py`: Optional public tunnel helpers.
- `gateway.py`: Local HTTP API, local MCP endpoint and dashboard serving.
- `dashboard.py`: Browser UI shell.

## Build Flow

Source development uses:

```powershell
.\scripts\dev_run.ps1
```

Windows packaging uses:

```powershell
.\scripts\build_windows.ps1
```

`build_windows.ps1` produces an unsigned local developer executable by default.
The distributable installer is built with:

```powershell
$env:MCPCORE_SIGNING_THUMBPRINT = "<CurrentUser\My code-signing certificate>"
.\scripts\build_installer.ps1
```

The release pipeline signs and verifies all three executable trust boundaries:
the PyInstaller backend before embedding, the .NET WebView2 shell, and the Inno
Setup installer. The certificate private key stays in the Windows certificate
store; no PFX password is accepted by the scripts. `-AllowUnsigned` exists only
for local packaging diagnostics.

The embedded backend is always started with `--desktop-mode`, so it excludes the
optional legacy `pywebview`, `pythonnet`, `clr_loader`, `pystray`, Pillow, and
UI-only transitive stack. This reduces package size, startup work, and the set
of native binaries evaluated by Windows Application Control. Source-mode CLI
and tray fallback behavior remains available.

The build includes the curated catalog and app assets. Runtime behavior must
stay generic and must not branch for a named MCP server.

## Update Trust

Update metadata and setup downloads require HTTPS, have explicit size bounds,
and require a complete SHA-256. Before launch, the downloaded setup is checked
again for both that digest and the exact Authenticode signer certificate used by
the installed shell. Remote metadata never supplies installer arguments; the
product owns a fixed silent, no-restart argument set, and the helper terminates
a hung installer process tree after its bounded wait.

The exact-certificate pin deliberately makes signing-key continuity a release
contract. Keep the active certificate available through every supported update
transition. A certificate rotation must first be enabled by an older,
still-trusted release that explicitly recognizes the successor certificate.
