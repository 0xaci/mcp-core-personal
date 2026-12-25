# MCP Core Personal Quickstart

## Install

Use Windows 10/11 64-bit with Python 3.11 or newer. For source development, open a shell in the project folder.

## First Run

```powershell
py run.py
```

If the panel does not open automatically, open `http://127.0.0.1:8787/` in your browser.

## Runtime Check

Open Runtime & Settings and check Node, Python, uv/uvx and Windows Build Tools.

## Install an MCP

Search from MCP Catalog or use the manual install wizard. Installs use generic recipes; there is no special code for a named MCP server.

## Connect an AI App

Open AI Apps and choose the target app. For supported apps, review the config preview before applying it. For manual apps, copy the Gateway URL.

## Copy Gateway URL

Copy the local MCP URL from the Gateway page:

```text
http://localhost:8787/mcp
```

## Backup

Use `Backup Now` from Backup & Restore. Before restoring, check the selected backup date and contents.
