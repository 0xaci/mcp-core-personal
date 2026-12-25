using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace McpCorePersonal.Desktop;

/// <summary>
/// Python backend (gateway + MCP runtime) yasam dongusu.
/// Backend child process olarak baslatilir, hazir olana kadar beklenir ve
/// uygulama cikisinda graceful kapatilir. Dashboard URL'i lock dosyasindan
/// (gercek port) veya yapilandirilan porttan cozumlenir.
/// </summary>
public sealed class PythonBackendService : IDisposable
{
    private readonly BackendConfig _config;
    private readonly HttpClient _http;
    private readonly string _desktopToken;
    private Process? _process;

    public string? DashboardUrl { get; private set; }
    public int Port { get; private set; }

    /// <summary>Shell'e gelen ek argumanlar (or. --lang tr) backend'e iletilir.</summary>
    public string[] ExtraArgs { get; set; } = Array.Empty<string>();

    public PythonBackendService(BackendConfig config)
    {
        _config = config;
        Port = config.Port;
        _http = new HttpClient { Timeout = TimeSpan.FromSeconds(3) };
        _desktopToken = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
    }

    /// <summary>Backend process'i baslat (paketlenmis exe veya python run.py).</summary>
    public void Start()
    {
        var baseDir = AppContext.BaseDirectory;
        var script = Path.GetFullPath(Path.Combine(baseDir, _config.ScriptPath));

        // Mod secimi: "python" -> interpreter (gelistirme). Aksi halde backend
        // exe'yi coz: launcher yaninda VEYA tek-exe icine gomulu kaynaktan cikart.
        // Hicbiri yoksa ve run.py varsa python'a dus (calistir-yerinden senaryosu).
        var exe = ResolveBackendExe(baseDir);
        bool usePython =
            string.Equals(_config.Mode, "python", StringComparison.OrdinalIgnoreCase)
            || (exe == null && File.Exists(script));

        ProcessStartInfo psi;
        if (usePython)
        {
            psi = new ProcessStartInfo
            {
                FileName = _config.PythonExe,
                WorkingDirectory = Path.GetDirectoryName(script) ?? baseDir,
            };
            psi.ArgumentList.Add(script);
        }
        else
        {
            if (exe == null)
                throw new InvalidOperationException(
                    "Backend bulunamadi (ne yaninda ne gomulu mcp-core-backend.exe).");
            psi = new ProcessStartInfo
            {
                FileName = exe,
                WorkingDirectory = Path.GetDirectoryName(exe) ?? baseDir,
            };
        }

        foreach (var argument in _config.Arguments)
            psi.ArgumentList.Add(argument);
        psi.ArgumentList.Add("--port");
        psi.ArgumentList.Add(_config.Port.ToString(CultureInfo.InvariantCulture));
        foreach (var argument in ExtraArgs)
            psi.ArgumentList.Add(argument);

        ConfigureBackendEnvironment(psi, baseDir);
        // Her shell acilisini dogurdugu backend'e baglayan hazirlik nonce'u.
        // Eski lock portunu devralmis ilgisiz bir localhost servisi, yalniz
        // {"app": ...} dondurerek shell tarafindan backend sanilamaz.
        psi.EnvironmentVariables["MCPCORE_DESKTOP_TOKEN"] = _desktopToken;
        psi.RedirectStandardOutput = false;
        psi.RedirectStandardError = false;
        _process = Process.Start(psi)
            ?? throw new InvalidOperationException("Python backend baslatilamadi.");
    }

    /// <summary>Normal calisma ve uninstaller CLI yolunun ayni veri/runtime
    /// koklerini kullanmasini garanti eden tek environment kurucusu.</summary>
    public static void ConfigureBackendEnvironment(
        ProcessStartInfo psi, string? baseDir = null)
    {
        baseDir ??= AppContext.BaseDirectory;
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        // Backend Turkce ciktisini cp1252 yerine UTF-8 yapsin. Aksi halde GUI
        // launcher'dan miras alinan cp1252 stdout, Turkce say() ciktisinda
        // UnicodeEncodeError ile BACKEND'I COKERTIR (run.py'de de yutulur).
        psi.EnvironmentVariables["PYTHONUTF8"] = "1";
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        // Kurulum dizinini backend'e bildir: backend tek-exe icinden
        // %LOCALAPPDATA%\MCPCorePersonal\bin altina cikarilip ORADAN calisir,
        // bu yuzden sys.executable kurulum dizinini GOSTERMEZ. Bu env ile
        // paths.py taze kurulumu account-private LOCALAPPDATA'ya yazar;
        // eski {app}\data gercek veri iceriyorsa yukseltmede onu korur.
        // MCPCORE_HOME zaten set ise (gelismis override) ona dokunma.
        if (string.IsNullOrEmpty(
                Environment.GetEnvironmentVariable("MCPCORE_HOME")))
        {
            psi.EnvironmentVariables["MCPCORE_INSTALL_DIR"] =
                baseDir.TrimEnd('\\', '/');
            // Installer'in yazdigi KALICI kurulum modunu backend'e bildir:
            // {app}\install-mode.txt -> MCPCORE_INSTALL_MODE (machine|user).
            // Backend yol cozumunu bu kalici secime gore yapar; env zaten
            // set ise (gelismis override) dokunma.
            if (string.IsNullOrEmpty(
                    Environment.GetEnvironmentVariable("MCPCORE_INSTALL_MODE")))
            {
                var mode = ReadPersistedInstallMode(baseDir);
                if (mode != null)
                    psi.EnvironmentVariables["MCPCORE_INSTALL_MODE"] = mode;
            }
        }
    }

    /// <summary>
    /// Backend exe yolunu coz: (1) launcher yaninda (klasor dagitimi),
    /// (2) tek-exe icine gomulu kaynak -> stabil klasore cikart. Bulunamazsa null
    /// (python moduna dusulur). Tek-exe dagitimda backend buradan elde edilir.
    /// </summary>
    public string? ResolveBackendExe(string? baseDir = null)
    {
        baseDir ??= AppContext.BaseDirectory;
        var local = Path.Combine(baseDir, _config.BackendExe);
        if (File.Exists(local))
            return local;
        return TryExtractEmbeddedBackend();
    }

    /// <summary>Gomulu backend exe'yi LocalAppData\MCPCorePersonal\bin'e cikart.</summary>
    private string? TryExtractEmbeddedBackend()
    {
        try
        {
            var asm = System.Reflection.Assembly.GetExecutingAssembly();
            var resName = asm.GetManifestResourceNames().FirstOrDefault(
                n => n.EndsWith(_config.BackendExe, StringComparison.OrdinalIgnoreCase));
            if (resName == null)
                return null;
            using var stream = asm.GetManifestResourceStream(resName);
            if (stream == null)
                return null;
            var dir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "MCPCorePersonal", "bin");
            Directory.CreateDirectory(dir);
            // Yalniz dosya boyutunu karsilastirmak guvenli degildi: iki farkli
            // surum ayni boyutta olabilir ve shell eski backend'i calistirirdi.
            // Icerik hash'i dosya adina girer; calisan eski exe kilitli olsa bile
            // yeni surum yanina atomik olarak cikartilabilir.
            var hash = Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
            stream.Position = 0;
            var stem = Path.GetFileNameWithoutExtension(_config.BackendExe);
            var ext = Path.GetExtension(_config.BackendExe);
            var target = Path.Combine(dir, $"{stem}-{hash}{ext}");
            if (File.Exists(target))
            {
                try
                {
                    using var existing = File.OpenRead(target);
                    var existingHash = Convert.ToHexString(
                        SHA256.HashData(existing)).ToLowerInvariant();
                    if (CryptographicOperations.FixedTimeEquals(
                        Convert.FromHexString(existingHash),
                        Convert.FromHexString(hash)))
                    {
                        PruneOldEmbeddedBackends(dir, stem, ext, target);
                        return target;
                    }
                    File.Delete(target);
                }
                catch (IOException)
                {
                    // Bozuk ve kilitli cache guvenle degistirilemiyor.
                    return null;
                }
            }
            var temporary = target + $".{Environment.ProcessId}.tmp";
            try
            {
                using (var fs = new FileStream(
                    temporary, FileMode.Create, FileAccess.Write, FileShare.None,
                    1024 * 1024, FileOptions.WriteThrough))
                {
                    stream.CopyTo(fs);
                    fs.Flush(flushToDisk: true);
                }
                try { File.Move(temporary, target); }
                catch (IOException) when (File.Exists(target)) { }
            }
            finally
            {
                try { File.Delete(temporary); } catch { }
            }
            using (var written = File.OpenRead(target))
            {
                var writtenHash = SHA256.HashData(written);
                if (!CryptographicOperations.FixedTimeEquals(
                    writtenHash, Convert.FromHexString(hash)))
                {
                    try { File.Delete(target); } catch { }
                    return null;
                }
            }
            PruneOldEmbeddedBackends(dir, stem, ext, target);
            return target;
        }
        catch
        {
            return null;
        }
    }

    private static void PruneOldEmbeddedBackends(
        string directory, string stem, string extension, string current)
    {
        try
        {
            foreach (var candidate in Directory.EnumerateFiles(
                directory, $"{stem}-*{extension}", SearchOption.TopDirectoryOnly))
            {
                if (candidate.Equals(current, StringComparison.OrdinalIgnoreCase))
                    continue;
                try { File.Delete(candidate); }
                catch { /* eski process hala kilitliyse sonraki acilista denenir */ }
            }
        }
        catch { }
    }

    /// <summary>Backend erisilemiyorken Open Logs icin gercek kurulum
    /// konumlarini oncelik sirasiyla coz.</summary>
    public static string ResolveLogsDirectory(string? baseDir = null)
    {
        baseDir ??= AppContext.BaseDirectory;
        var candidates = new List<string>();
        var overrideHome = Environment.GetEnvironmentVariable("MCPCORE_HOME");
        if (!string.IsNullOrWhiteSpace(overrideHome))
            candidates.Add(Path.Combine(overrideHome, "logs"));
        candidates.Add(Path.Combine(baseDir, "data", "logs"));
        var local = Environment.GetFolderPath(
            Environment.SpecialFolder.LocalApplicationData);
        if (!string.IsNullOrWhiteSpace(local))
            candidates.Add(Path.Combine(local, "MCP-CORE Personal", "logs"));
        candidates.Add(Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
            ".mcp-core-personal", "logs"));
        return candidates.FirstOrDefault(Directory.Exists) ?? candidates[0];
    }

    /// <summary>
    /// Installer'in {app} yanina yazdigi kalici kurulum modunu oku
    /// (install-mode.txt: "machine" | "user"). Yok/gecersiz -> null.
    /// </summary>
    public static string? ReadPersistedInstallMode(string baseDir)
    {
        try
        {
            var file = Path.Combine(baseDir, "install-mode.txt");
            if (!File.Exists(file))
                return null;
            var mode = File.ReadAllText(file).Trim().ToLowerInvariant();
            return mode is "machine" or "user" ? mode : null;
        }
        catch
        {
            return null;
        }
    }

    /// <summary>True -> backend dis acidan oldu/cikti (crash tespiti).</summary>
    public bool HasExited => _process?.HasExited ?? true;

    /// <summary>
    /// Gateway hazir olana kadar bekle (max ReadyTimeoutSeconds, her
    /// PollIntervalMs'de /api/desktop/status). Hazir olunca dashboard URL'i set
    /// edilir. Timeout/crash -> false.
    /// </summary>
    public async Task<bool> WaitForReadyAsync(CancellationToken token = default)
    {
        var deadline = DateTime.UtcNow.AddSeconds(_config.ReadyTimeoutSeconds);
        while (DateTime.UtcNow < deadline)
        {
            if (token.IsCancellationRequested)
                return false;
            if (_process != null && _process.HasExited)
                return false;

            var url = await ResolveDashboardUrlAsync().ConfigureAwait(false);
            if (url != null && await ProbeStatusAsync(url).ConfigureAwait(false))
            {
                DashboardUrl = url;
                return true;
            }
            try
            {
                await Task.Delay(_config.PollIntervalMs, token).ConfigureAwait(false);
            }
            catch (OperationCanceledException)
            {
                return false;
            }
        }
        return false;
    }

    /// <summary>
    /// Dashboard URL'ini coz: once lock dosyasindaki gercek portu (pick_port
    /// kaydirmis olabilir) dene, yoksa yapilandirilan porta dus.
    /// </summary>
    private Task<string?> ResolveDashboardUrlAsync()
    {
        // Backend home'u (dolayisiyla lock yolu) paths.py ile AYNI oncelikte
        // cozulmeli: {app}\data (Start'ta MCPCORE_INSTALL_DIR ile bildirilir),
        // sonra %LOCALAPPDATA%\MCP-CORE Personal, en son legacy ~/.mcp-core-
        // personal. Aksi halde backend {app}\data'ya yazar ama launcher legacy'e
        // bakar; gercek port bulunamaz.
        foreach (var lockPath in CandidateLockPaths())
        {
            try
            {
                if (!File.Exists(lockPath))
                    continue;
                using var doc = JsonDocument.Parse(File.ReadAllText(lockPath));
                if (doc.RootElement.TryGetProperty("dashboard_url", out var u))
                {
                    var s = u.GetString();
                    if (!string.IsNullOrEmpty(s)
                        && Uri.TryCreate(s, UriKind.Absolute, out var uri)
                        && WebViewSecurityService.IsAllowedLocalDashboardUri(uri))
                    {
                        return Task.FromResult<string?>(
                            uri.GetLeftPart(UriPartial.Authority) + "/");
                    }
                }
                if (doc.RootElement.TryGetProperty("port", out var p) &&
                    p.TryGetInt32(out var port) && port is >= 1 and <= 65535)
                {
                    Port = port;
                    return Task.FromResult<string?>($"http://127.0.0.1:{port}/");
                }
            }
            catch
            {
                // Bu aday lock okunamadi: sonraki adaya / yapilandirilan porta dus.
            }
        }
        return Task.FromResult<string?>($"http://127.0.0.1:{_config.Port}/");
    }

    /// <summary>Backend'in yazabilecegi app.lock.json konumlari (paths.py
    /// oncelik sirasiyla). ONEMLI: runtime/ (lock dahil) artik PAYLASILAN
    /// makine kokunde (%PROGRAMDATA%\MCP-CORE Personal) tutulur; geri kalan veri
    /// {app}\data ya da LOCALAPPDATA altindadir. MCPCORE_HOME set ise her sey o
    /// kokte toplanir.</summary>
    private static IEnumerable<string> CandidateLockPaths() =>
        CandidateRuntimeFiles("app.lock.json");

    /// <summary>Backend'in runtime/ dizinine yazabilecegi bir dosyanin aday
    /// konumlari (paths.py oncelik sirasiyla; lock ve update-restart isareti
    /// ayni dizindedir).</summary>
    private static IEnumerable<string> CandidateRuntimeFiles(string fileName)
    {
        string InRuntime(string home) =>
            Path.Combine(home, "runtime", fileName);

        var env = Environment.GetEnvironmentVariable("MCPCORE_HOME");
        if (!string.IsNullOrEmpty(env))
        {
            yield return InRuntime(env);
            yield break;
        }
        // Gercek kurulumda runtime/ (lock dahil) artik LOCALAPPDATA altindadir
        // (ProgramData 448/izin sorunlari nedeniyle terk edildi).
        var local = Environment.GetFolderPath(
            Environment.SpecialFolder.LocalApplicationData);
        if (!string.IsNullOrEmpty(local))
            yield return InRuntime(Path.Combine(local, "MCP-CORE Personal"));
        // Geriye uyum: eski surumler PROGRAMDATA ya da {app}\data kullaniyordu.
        var programData = Environment.GetFolderPath(
            Environment.SpecialFolder.CommonApplicationData);
        if (!string.IsNullOrEmpty(programData))
            yield return InRuntime(Path.Combine(programData, "MCP-CORE Personal"));
        var install = Environment.GetEnvironmentVariable("MCPCORE_INSTALL_DIR");
        if (!string.IsNullOrEmpty(install))
            yield return InRuntime(Path.Combine(install.TrimEnd('\\', '/'), "data"));
        yield return InRuntime(Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
            ".mcp-core-personal"));
    }

    /// <summary>
    /// Backend kapanisi bir GUNCELLEME kapanisi mi? Backend, installer
    /// bekleyicisini dogurmadan hemen once runtime/update-restart.json yazar
    /// (mcpcore/update/state.py ile senkron dosya adi). Isaret TAZE ise
    /// (15 dk) kabuk hata ekrani GOSTERMEZ; sessizce tam kapanir ki mutex ve
    /// EXE dosya kilidi installer'a birakilsin. Bayat isaret yok sayilir
    /// (gercek crash guncelleme sanilmasin).
    /// </summary>
    public static bool IsUpdateRestartPending()
    {
        foreach (var path in CandidateRuntimeFiles("update-restart.json"))
        {
            try
            {
                if (!File.Exists(path))
                    continue;
                var age = DateTime.UtcNow - File.GetLastWriteTimeUtc(path);
                if (age <= TimeSpan.FromMinutes(15))
                    return true;
            }
            catch
            {
                // okunamayan aday: sonrakine bak
            }
        }
        return false;
    }

    private async Task<bool> ProbeStatusAsync(string baseUrl)
    {
        try
        {
            using var resp = await _http
                .GetAsync(baseUrl.TrimEnd('/') + "/api/desktop/status")
                .ConfigureAwait(false);
            if (!resp.IsSuccessStatusCode)
                return false;
            var body = await resp.Content.ReadAsStringAsync().ConfigureAwait(false);
            using var doc = JsonDocument.Parse(body);
            return doc.RootElement.TryGetProperty("app", out _)
                && doc.RootElement.TryGetProperty("desktop_token", out var token)
                && string.Equals(
                    token.GetString(), _desktopToken, StringComparison.Ordinal);
        }
        catch
        {
            return false;
        }
    }

    /// <summary>
    /// Backend'i kapat: once /api/desktop/shutdown ile
    /// graceful dene, sure asarsa process tree kill.
    /// </summary>
    public async Task StopAsync(int gracefulTimeoutMs = 6000)
    {
        if (_process == null)
            return;
        try
        {
            if (!string.IsNullOrEmpty(DashboardUrl))
            {
                try
                {
                    var content = new StringContent("{}", Encoding.UTF8, "application/json");
                    await _http
                        .PostAsync(DashboardUrl!.TrimEnd('/') + "/api/desktop/shutdown", content)
                        .ConfigureAwait(false);
                }
                catch
                {
                    // Graceful istek basarisiz: kill'e dus.
                }
            }

            var deadline = DateTime.UtcNow.AddMilliseconds(gracefulTimeoutMs);
            while (DateTime.UtcNow < deadline)
            {
                if (_process.HasExited)
                    return;
                await Task.Delay(150).ConfigureAwait(false);
            }
            if (!_process.HasExited)
                _process.Kill(entireProcessTree: true);
        }
        catch
        {
            try { if (!_process.HasExited) _process.Kill(entireProcessTree: true); }
            catch { }
        }
    }

    public void Dispose()
    {
        try { _http.Dispose(); } catch { }
        try { _process?.Dispose(); } catch { }
    }
}
