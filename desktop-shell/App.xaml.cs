using System.Diagnostics;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Threading;

namespace McpCorePersonal.Desktop;

/// <summary>
/// Uygulama orkestrasyonu. Sirayla: AppUserModelID
/// -> single instance -> tray -> backend baslat -> hazir bekle -> dashboard
/// yukle. Backend crash/timeout izlenir; cikis sirasi graceful yonetilir.
/// </summary>
public partial class App : Application
{
    private AppConfig _config = null!;
    private SingleInstanceService? _instance;
    private TrayService? _tray;
    private PythonBackendService? _backend;
    private MainWindow? _window;
    private DispatcherTimer? _crashTimer;
    private bool _shuttingDown;
    private bool _startMinimized;
    private bool _startMinimizedArg;
    private string[] _backendPassthrough = Array.Empty<string>();
    private ShellStrings _strings = ShellStrings.For(null);

    [DllImport("shell32.dll", SetLastError = true)]
    private static extern void SetCurrentProcessExplicitAppUserModelID(
        [MarshalAs(UnmanagedType.LPWStr)] string appID);

    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        _config = AppConfig.Load();

        // Installer/autostart argumanlari: --background -> pencereyi acmadan
        // tray'e basla (otostart kisayolu). Diger argumanlar (or. --lang tr)
        // Python backend'e iletilir; --background shell'e ozeldir, gecirilmez.
        var rawArgs = e.Args ?? Array.Empty<string>();
        _strings = ShellStrings.FromArgs(rawArgs);

        // CLI passthrough (uninstaller): --purge/--keep-data UI ACMADAN backend'e
        // iletilir (tek-exe'de backend gomulu; cikartilip calistirilir), beklenir,
        // cikilir. Boylece kaldirma kalintisiz temizlik yapabilir.
        if (rawArgs.Any(a =>
            a.Equals("--purge", StringComparison.OrdinalIgnoreCase) ||
            a.Equals("--version-file", StringComparison.OrdinalIgnoreCase)))
        {
            RunBackendCliAndExit(rawArgs);
            return;
        }

        _startMinimizedArg = rawArgs.Any(
            a => a.Equals("--background", StringComparison.OrdinalIgnoreCase));
        _backendPassthrough = rawArgs.Where(
            a => !a.Equals("--background", StringComparison.OrdinalIgnoreCase)).ToArray();

        // Taskbar gruplama/ikon kimligi (installer kisayolu ile ayni olmali).
        try { SetCurrentProcessExplicitAppUserModelID(_config.AppUserModelId); }
        catch { }

        // 1) Tek instance: mutex alinamazsa mevcut pencereyi one getir ve cik.
        _instance = new SingleInstanceService(_config.SingleInstance);
        if (!_instance.TryAcquire())
        {
            _instance.NotifyExisting();
            Shutdown();
            return;
        }
        _instance.ShowRequested += () => Dispatcher.Invoke(() => _window?.ShowAndFocus());

        // 2) Tray (yalniz mutex alindiktan sonra — tek tray garanti).
        _tray = new TrayService(_config.Window.Title, _strings);
        _tray.OpenRequested += () => Dispatcher.Invoke(() => _window?.ShowAndFocus());
        _tray.OpenLogsRequested += () => _ = OpenLogsAsync();
        _tray.QuitRequested += () => _ = QuitAsync();
        _tray.Show();

        // 3) Pencere (gizli baslar; backend hazir olunca gosterilir/yuklenir).
        _window = new MainWindow(_config, _strings);
        _window.QuitRequested += () => _ = QuitAsync();
        _window.OpenLogsRequested += () => _ = OpenLogsAsync();
        _window.RetryRequested += () => _ = RestartBackendAsync();
        _window.LanguageChangedRequested += ApplyShellLanguage;

        await StartBackendAndLoadAsync();
    }

    /// <summary>
    /// UI acmadan backend'i verilen CLI argumanlariyla calistir ve bekle
    /// (uninstaller --purge akisi). Backend exe yaninda yoksa gomulu kaynaktan
    /// cikartilir. Sonra uygulamadan cik.
    /// </summary>
    private void RunBackendCliAndExit(string[] args)
    {
        var exitCode = 1;
        try
        {
            using var svc = new PythonBackendService(_config.Backend);
            var exe = svc.ResolveBackendExe();
            if (exe != null)
            {
                var psi = new ProcessStartInfo
                {
                    FileName = exe,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                foreach (var argument in args)
                    psi.ArgumentList.Add(argument);
                PythonBackendService.ConfigureBackendEnvironment(
                    psi, AppContext.BaseDirectory);
                using var process = Process.Start(psi);
                if (process == null)
                    exitCode = 2;
                else if (!process.WaitForExit(120_000))
                {
                    try { process.Kill(entireProcessTree: true); } catch { }
                    exitCode = 3;
                }
                else
                    exitCode = process.ExitCode;
            }
        }
        catch { /* uninstaller takilmasin */ }
        Shutdown(exitCode);
    }

    private async Task StartBackendAndLoadAsync()
    {
        _backend = new PythonBackendService(_config.Backend)
        {
            ExtraArgs = _backendPassthrough,
        };
        try
        {
            _backend.Start();
        }
        catch (Exception ex)
        {
            ShowStartupError(string.Format(_strings.BackendStartFailed, ex.Message));
            return;
        }

        _window!.SetLoadingText(_strings.BackendPreparing);
        _window.Show();          // loading ekrani
        _window.Activate();

        var ready = await _backend.WaitForReadyAsync();
        if (!ready || string.IsNullOrEmpty(_backend.DashboardUrl))
        {
            var reason = _backend.HasExited
                ? _strings.BackendExitedUnexpectedly
                : _strings.BackendReadyTimeout;
            ShowStartupError(reason);
            return;
        }

        // Baslangic ayarlarini backend'den oku.
        await ApplyDesktopSettingsAsync(_backend.DashboardUrl!);

        try
        {
            await _window.LoadDashboardAsync(_backend.DashboardUrl!);
        }
        catch (Exception ex)
        {
            ShowStartupError(
                _strings.WebViewFailed + "\n\n" + ex.Message);
            return;
        }

        // start_minimized_to_tray=true -> pencereyi gosterme.
        if (_startMinimized)
            _window.HideToTray();
        else
            _window.ShowAndFocus();

        StartCrashMonitor();
    }

    /// <summary>Backend /api/desktop/settings'ten close/minimize/start ayarlari.</summary>
    private async Task ApplyDesktopSettingsAsync(string baseUrl)
    {
        // Ayar okunamasa bile --background (otostart) tray'e basla garantisi.
        _startMinimized = _startMinimizedArg;
        try
        {
            using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(3) };
            var body = await http
                .GetStringAsync(baseUrl.TrimEnd('/') + "/api/desktop/settings");
            using var doc = JsonDocument.Parse(body);
            var root = doc.RootElement;
            // --background (otostart) VEYA ayar -> tray'e basla.
            _startMinimized = _startMinimizedArg
                || GetBool(root, "start_minimized_to_tray", false);
            _window!.CloseToTray = GetBool(root, "close_to_tray", true);
            _window.MinimizeToTray = GetBool(root, "minimize_to_tray", false);
            if (root.TryGetProperty("language", out var language)
                && language.ValueKind == JsonValueKind.String)
            {
                ApplyShellLanguage(language.GetString() ?? "en");
            }
        }
        catch
        {
            // Ayar okunamazsa guvenli varsayilanlar (close_to_tray=true).
        }
    }

    private static bool GetBool(JsonElement root, string name, bool fallback)
    {
        if (root.TryGetProperty(name, out var el))
        {
            if (el.ValueKind == JsonValueKind.True) return true;
            if (el.ValueKind == JsonValueKind.False) return false;
        }
        return fallback;
    }

    private void ApplyShellLanguage(string language)
    {
        _strings = ShellStrings.For(language);
        _window?.ApplyStrings(_strings);
        _tray?.ApplyStrings(_strings);
    }

    private void ShowStartupError(string message)
    {
        if (_window == null)
        {
            MessageBox.Show(message, "MCP Core Personal",
                MessageBoxButton.OK, MessageBoxImage.Error);
            _ = QuitAsync();
            return;
        }
        _window.ShowError(message);
    }

    // -- backend crash izleme ---------------------------------
    private void StartCrashMonitor()
    {
        _crashTimer?.Stop();
        _crashTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(2) };
        _crashTimer.Tick += (_, _) =>
        {
            if (_shuttingDown || _backend == null)
                return;
            if (_backend.HasExited)
            {
                _crashTimer!.Stop();
                // GUNCELLEME kapanisi mi? Backend, installer bekleyicisini
                // dogurmadan once update-restart isareti yazar. Oyleyse bu
                // bir crash DEGILDIR: hata ekrani gosterme (kullanici
                // "Yeniden dene" ile kurulum SIRASINDA yeni backend acip
                // dosya kilitleriyle guncellemeyi bozabilirdi). Kabuk tam
                // kapanir; mutex + EXE kilidi installer'a birakilir, yeni
                // surumu bekleyici yeniden baslatir.
                if (PythonBackendService.IsUpdateRestartPending())
                {
                    _ = QuitAsync();
                    return;
                }
                _window?.ShowError(_strings.BackendConnectionLost);
            }
        };
        _crashTimer.Start();
    }

    // -- yasam dongusu eylemleri --------------------------------------------
    private async Task OpenLogsAsync()
    {
        var url = _backend?.DashboardUrl;
        if (!string.IsNullOrEmpty(url))
        {
            try
            {
                using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(3) };
                var content = new StringContent("{}", Encoding.UTF8, "application/json");
                using var response = await http.PostAsync(
                    url!.TrimEnd('/') + "/api/desktop/logs/open", content);
                if (response.IsSuccessStatusCode)
                    return;
            }
            catch { }
        }
        // Fallback: lokal log klasoru.
        try
        {
            var dir = PythonBackendService.ResolveLogsDirectory();
            if (System.IO.Directory.Exists(dir))
                Process.Start(new ProcessStartInfo { FileName = dir, UseShellExecute = true });
        }
        catch { }
    }

    private async Task RestartBackendAsync()
    {
        _crashTimer?.Stop();
        if (_backend != null)
        {
            await _backend.StopAsync();
            _backend.Dispose();
        }
        await StartBackendAndLoadAsync();
    }

    private async Task QuitAsync()
    {
        // Cift cagriya karsi korumali; HER yoldan (tray "Cikis" + GUI app.quit)
        // TAM kapanis garanti edilir: backend process AGACI oldurulur, tray
        // kaldirilir, ardindan process KESIN sonlandirilir (Environment.Exit).
        if (_shuttingDown)
            return;
        _shuttingDown = true;
        try
        {
            _crashTimer?.Stop();
            // Pencereyi close-to-tray'den muaf tut (Shutdown gercekten kapatsin).
            try { Dispatcher.Invoke(() => _window?.PrepareForShutdown()); } catch { }

            // Backend graceful stop (/api/desktop/shutdown -> kernel.stop); sure
            // asarsa StopAsync process AGACINI kill eder (MCP cocuklari dahil).
            if (_backend != null)
            {
                try { await _backend.StopAsync(); } catch { }
                try { _backend.Dispose(); } catch { }
                _backend = null;
            }
            try { _tray?.Dispose(); } catch { }        // tray ikonunu kaldir
            try { _instance?.Dispose(); } catch { }    // mutex/pipe serbest
        }
        catch { }
        // Kesin tam kapanis: WPF Shutdown bir nedenle takilirsa bile process
        // olmeli (kullanici "tam kapatmiyor" sorunu). Kaynaklar yukarida
        // birakildi; burada process'i sonlandiririz.
        Environment.Exit(0);
    }

    protected override void OnExit(ExitEventArgs e)
    {
        // Guvenlik agi: herhangi bir yoldan cikilirsa kaynaklari serbest birak.
        try { _backend?.Dispose(); } catch { }
        try { _tray?.Dispose(); } catch { }
        try { _instance?.Dispose(); } catch { }
        base.OnExit(e);
    }
}
