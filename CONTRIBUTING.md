# Contributing

Issues and pull requests are welcome, in English or Turkish.

## Setup

Windows 10/11 x64 and Python 3.11 or newer.

```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python run.py
```

The desktop shell also needs the .NET 8 SDK or newer; see
[desktop-shell/README.md](desktop-shell/README.md). Set `MCPCORE_HOME` to a
scratch folder to keep test data away from a real installation.

## Before opening a pull request

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m ruff check .
```

- Runtime behaviour stays generic: no branches for a named MCP server.
- User-visible text needs both Turkish and English versions.
- Add or update a test when behaviour changes.
- Keep the default binding on localhost.
- Never commit credentials, personal paths, logs or databases.

AI-assisted contributions are fine. You are responsible for understanding and
testing what you submit; please leave assistant notes, prompts and session
files out of the commit.

By contributing you agree that your work is released under the
[MIT License](LICENSE.txt).
