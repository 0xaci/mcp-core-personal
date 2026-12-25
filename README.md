# MCP-CORE Personal

[Türkçe](README.tr.md) · [Website](https://mcpcorestudio.com/) · [Download](https://github.com/0xaci/mcp-core-personal/releases/latest) · [Changelog](CHANGELOG.md)

An open-source, local-first control center for MCP (Model Context Protocol)
servers on Windows. Find MCP servers, install them, and connect Claude, Cursor,
VS Code, Codex and other AI apps to all of them through one gateway URL.

![Dashboard](web%20page/assets/img/screens/dashboard.png)

## Features

- **Catalog and manual install:** search several sources, or scan a command,
  package, Docker recipe or `server.json` URL and review it before installing.
- **One gateway:** every installed server is served from
  `http://localhost:8787/mcp`.
- **AI app connections:** writes the client configuration for you and backs up
  the existing file first.
- **Managed runtimes:** installs and updates Node.js, Python and uv when needed.
- **Tool activity:** live tool calls, durations and errors.
- **Safe updates:** a failed MCP update rolls back to the last working version.
- **Power-Boost:** optional extra tools for supported MCP servers.
- **Local data:** no account; settings, credentials and history stay on your PC.
- **Turkish and English** interface.

## Install

Windows 10/11 x64. Get the installer from
[GitHub Releases](https://github.com/0xaci/mcp-core-personal/releases/latest).
It is not code-signed, so Windows may show a warning; compare its SHA-256 with
the value in the release notes.

The installer and this source are MIT licensed. If your 2.1.1 installer shows an
older end user license agreement, it was built before the project became open
source; download the current build.

## Run from source

Python 3.11 or newer; the core has no third-party Python dependencies.

```powershell
git clone https://github.com/0xaci/mcp-core-personal.git
cd mcp-core-personal
py run.py
```

The panel opens at `http://127.0.0.1:8787/`, or on the next free port.

| Option | Purpose |
| --- | --- |
| `--port 8787` | Choose the port |
| `--no-browser` | Do not open the panel automatically |
| `--lang en` | Interface language (`tr` or `en`) |

Set `MCPCORE_HOME` to use a separate data folder. Logs are in `logs/app.log`
under the app's data folder.

## Build

```powershell
# Unsigned local executable (needs the .NET 8 SDK or newer)
.\scripts\build_windows.ps1

# Unsigned installer (also needs Inno Setup 6)
.\scripts\build_installer.ps1 -AllowUnsigned
```

For signed releases, set `MCPCORE_SIGNING_THUMBPRINT` to a code-signing
certificate in your Windows certificate store and omit `-AllowUnsigned`. See
[Architecture](docs/dev/ARCHITECTURE.md) for the build and update trust model.

## Repository layout

| Path | Contents |
| --- | --- |
| `mcpcore/` | Python core: gateway, installer, runtimes, dashboard |
| `desktop-shell/` | .NET WebView2 desktop window and tray |
| `tools/` | Power-Boost manager and asset generators |
| `installer/`, `scripts/` | Packaging |
| `web page/` | Source of mcpcorestudio.com |
| `tests/` | Test suite |

More: [Quickstart](docs/user/QUICKSTART_EN.md) ·
[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## Support development

MCP-CORE Personal is free, and you can help it grow:

- **Star the repository** so more people can find it.
- **[Report a bug or suggest a feature](https://github.com/0xaci/mcp-core-personal/issues).**
- **Contribute** code, tests, translations or documentation; start with the
  [contributing guide](CONTRIBUTING.md).
- **Share it** with people who use MCP on Windows.

## Developed with AI

This project was built largely with AI coding assistants, including Claude and
Codex, under human direction. That covers code, tests and documentation. An
automated test suite is included, but the code has not had an independent
security audit, so review it before relying on it in sensitive environments.

The public repository starts from a clean snapshot; earlier development history
is not included.

## License

[MIT](LICENSE.txt) © 2026 MCP-CORE Studio. MCP servers and runtimes installed
through the app keep their own licenses. Product names and browser logos belong
to their respective owners; this project is not affiliated with them.
