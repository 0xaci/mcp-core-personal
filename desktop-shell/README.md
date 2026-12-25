# MCP Core Personal — WebView2 Native Shell

Windows WebView2 native desktop shell (WPF + WebView2). Tek
hedef shell teknolojisidir: pywebview / Electron / Tauri / Chrome `--app` /
default-browser fallback **kullanilmaz**.

## Mimari

```
McpCorePersonal.Desktop.exe
├─ SingleInstanceService   (named mutex Local\MCPCorePersonal + named pipe)
├─ TrayService             (tek tray icon, native menu)
├─ PythonBackendService    (mcp-core-backend.exe / python run.py --desktop-mode)
├─ WebViewSecurityService  (context menu/devtools/accelerator off, nav guard)
└─ MainWindow              (WebView2 host, close-to-tray, host messaging)
```

Python tarafi gateway + MCP runtime + dashboard HTML uretir; dashboard tarayicida
degil bu pencerede acilir (`http://127.0.0.1:<port>/`).

## Gelistirme

Onkosul: .NET 8 SDK + WebView2 Runtime (Evergreen).

```powershell
# Backend'i dev modda baslatmak icin appsettings.json -> Backend.Mode = "python"
dotnet build desktop-shell/McpCorePersonal.Desktop.csproj -c Release
dotnet run --project desktop-shell/McpCorePersonal.Desktop.csproj
```

Development modu (DevTools acik): ortam degiskeni `MCPCORE_DEV=1`.

## Backend modu

`appsettings.json` icindeki `Backend.Mode`:

- `exe` (production): exe yaninda `mcp-core-backend.exe` aranir.
- `python` (gelistirme): `PythonExe` + `ScriptPath` (run.py) calistirilir.

Her iki modda da shell backend'i `--desktop-mode --port <port>` ile baslatir;
backend tarayici/tray/native pencere ACMAZ, yalniz gateway servis eder.

## Host messaging (allowlist)

Dashboard JS -> `chrome.webview.postMessage(JSON.stringify({type:...}))`:

```
window.show | window.hide | window.focus | app.quit | logs.open | external.open
```

`external.open` yalniz `http/https` ve yerel-olmayan URL'leri sistem
tarayicisinda acar. Kolaylik icin `window.mcpHost.{show,hide,focus,quit,openLogs,
openExternal}` global'i da enjekte edilir.
