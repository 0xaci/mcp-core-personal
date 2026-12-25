using System.ComponentModel;
using System.IO;
using System.Windows;
using System.Windows.Input;
using Microsoft.Web.WebView2.Core;

namespace McpCorePersonal.Desktop;

/// <summary>
/// Native dashboard penceresi. WebView2 host'u
/// barindirir, guvenlik servisini uygular, X/minimize/cikis yasam dongusunu
/// yonetir. Gercek cikis yalniz <see cref="RequestQuit"/> ile olur.
/// </summary>
public partial class MainWindow : Window
{
    private readonly AppConfig _config;
    private readonly WebViewSecurityService _security;
    private readonly bool _devMode;
    private ShellStrings _strings;

    private bool _reallyClosing;
    private bool _firstHideNoticeShown;
    private bool _webViewReady;

    /// <summary>Tray "Cikis" / app.quit komutu -> gercek shutdown.</summary>
    public event Action? QuitRequested;
    /// <summary>logs.open komutu / tray "Loglari Ac".</summary>
    public event Action? OpenLogsRequested;
    /// <summary>Hata ekranindan "Yeniden Dene" -> backend yeniden baslatma.</summary>
    public event Action? RetryRequested;
    /// <summary>Dashboard dili degistiginde native shell yuzeylerini esitle.</summary>
    public event Action<string>? LanguageChangedRequested;

    /// <summary>Kullanici ayari: minimize'da tray'e gizlen.</summary>
    public bool MinimizeToTray { get; set; }
    /// <summary>Kullanici ayari: X tray'e kucult. Default true.</summary>
    public bool CloseToTray { get; set; } = true;

    public MainWindow(AppConfig config, ShellStrings strings)
    {
        _config = config;
        _strings = strings;
        _devMode = AppConfig.IsDevelopmentMode();
        _security = new WebViewSecurityService(_devMode);
        _security.CommandReceived += OnHostCommand;

        InitializeComponent();

        Title = config.Window.Title;
        Width = config.Window.Width;
        Height = config.Window.Height;
        MinWidth = config.Window.MinWidth;
        MinHeight = config.Window.MinHeight;
        ApplyStrings(strings);
        ApplyWindowIcon();
    }

    public void ApplyStrings(ShellStrings strings)
    {
        _strings = strings;
        LoadingText.Text = strings.Starting;
        ErrorTitle.Text = strings.BackendConnectionFailed;
        ErrorText.Text = strings.BackendNotResponding;
        RetryButton.Content = strings.Retry;
    }

    private void ApplyWindowIcon()
    {
        // Tek-exe: ikon diskte yok -> gomulu kaynaktan yukle (pencere/taskbar).
        try
        {
            using var stream = AppResources.OpenAppIcon();
            if (stream != null)
            {
                Icon = System.Windows.Media.Imaging.BitmapFrame.Create(
                    stream,
                    System.Windows.Media.Imaging.BitmapCreateOptions.None,
                    System.Windows.Media.Imaging.BitmapCacheOption.OnLoad);
            }
        }
        catch
        {
            // Ikon yuklenemezse exe'nin Win32 ikonu kullanilir.
        }
    }

    /// <summary>WebView2'yi baslat ve dashboard URL'ini yukle (backend hazir
    /// olduktan sonra cagrilir).</summary>
    public async Task LoadDashboardAsync(string dashboardUrl)
    {
        // Navigasyon ve chrome.webview mesajlari yalniz bu backend origin'inden
        // kabul edilir. Restart sonrasi port degisebildigi icin her yuklemede
        // yeniden sabitlenir.
        _security.SetDashboardOrigin(dashboardUrl);
        if (!_webViewReady)
        {
            // Kullanici verisini exe yanindan ayri tut (browser-temiz profil).
            var userDataFolder = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "MCPCorePersonal", "WebView2");
            Directory.CreateDirectory(userDataFolder);

            // Yukleme sirasinda beyaz flash olmasin: WebView arka plani
            // pencere arka planiyla ayni renge sabitlenir (0c1626).
            WebView.DefaultBackgroundColor =
                System.Drawing.Color.FromArgb(0x0c, 0x16, 0x26);

            var env = await CoreWebView2Environment
                .CreateAsync(userDataFolder: userDataFolder)
                .ConfigureAwait(true);
            await WebView.EnsureCoreWebView2Async(env).ConfigureAwait(true);

            _security.Apply(WebView.CoreWebView2);
            InjectGuardScript();
            _webViewReady = true;
        }

        WebView.CoreWebView2.Navigate(dashboardUrl);
        WebView.Visibility = Visibility.Visible;
        LoadingOverlay.Visibility = Visibility.Collapsed;
        // Collapsed tek basina yetmez: IsIndeterminate storyboard'u gizliyken
        // de calisir ve uygulama acik kaldigi surece bosta CPU/GPU tuketir.
        LoadingProgress.IsIndeterminate = false;
        ErrorOverlay.Visibility = Visibility.Collapsed;
    }

    /// <summary>
    /// Dashboard yuklenmeden once sag-tik koruma + dis-link/window.open
    /// yonlendirme JS'ini enjekte et (host tarafi asil kontrol; bu ek
    /// katman). chrome.webview.postMessage allowlist'e baglanir.
    /// </summary>
    private void InjectGuardScript()
    {
        const string js = @"
(function(){
  document.addEventListener('contextmenu', function(e){
    var a = e.target.closest && e.target.closest(""[data-allow-context-menu='true'],input,textarea,pre,code"");
    if(!a){ e.preventDefault(); }
  }, {capture:true});
  function host(type, url){
    try {
      if(window.chrome && window.chrome.webview){
        window.chrome.webview.postMessage(JSON.stringify(url ? {type:type,url:url} : {type:type}));
      }
    } catch(e){}
  }
  function isExternal(href){
    try { var u = new URL(href, location.href);
      return u.origin !== location.origin && /^https?:/.test(u.protocol); }
    catch(e){ return false; }
  }
  document.addEventListener('click', function(e){
    var a = e.target.closest && e.target.closest('a[href]');
    if(!a) return;
    if(a.target === '_blank' || isExternal(a.getAttribute('href'))){
      e.preventDefault(); host('external.open', a.href);
    }
  }, true);
  window.open = function(u){ if(u) host('external.open', String(u)); return null; };
  window.mcpHost = {
    show:  function(){ host('window.show'); },
    hide:  function(){ host('window.hide'); },
    focus: function(){ host('window.focus'); },
    quit:  function(){ host('app.quit'); },
    openLogs: function(){ host('logs.open'); },
    openExternal: function(u){ host('external.open', String(u)); },
    setLanguage: function(l){
      try { window.chrome.webview.postMessage(JSON.stringify(
        {type:'language.set',language:String(l)})); } catch(e){}
    }
  };
})();";
        _ = WebView.CoreWebView2.AddScriptToExecuteOnDocumentCreatedAsync(js);
    }

    /// <summary>Loading ekraninda ilerleme metni guncelle.</summary>
    public void SetLoadingText(string text)
    {
        Dispatcher.Invoke(() => LoadingText.Text = text);
    }

    /// <summary>Hata ekranini goster (timeout / backend crash).</summary>
    public void ShowError(string message)
    {
        Dispatcher.Invoke(() =>
        {
            ErrorText.Text = message;
            ErrorOverlay.Visibility = Visibility.Visible;
            LoadingOverlay.Visibility = Visibility.Collapsed;
            LoadingProgress.IsIndeterminate = false;
            WebView.Visibility = Visibility.Collapsed;
            ShowAndFocus();
        });
    }

    // -- host komutlari (allowlist) -----------------------------------------
    private void OnHostCommand(HostCommand cmd)
    {
        Dispatcher.Invoke(() =>
        {
            switch (cmd.Type)
            {
                case "window.show": ShowAndFocus(); break;
                case "window.hide": HideToTray(); break;
                case "window.focus": ShowAndFocus(); break;
                case "app.quit": RequestQuit(); break;
                case "logs.open": OpenLogsRequested?.Invoke(); break;
                case "language.set":
                    if (!string.IsNullOrEmpty(cmd.Language))
                        LanguageChangedRequested?.Invoke(cmd.Language!);
                    break;
                case "external.open":
                    if (!string.IsNullOrEmpty(cmd.Url))
                        WebViewSecurityService.OpenInSystemBrowser(cmd.Url!);
                    break;
            }
        });
    }

    // -- pencere kontrolu ----------------------------------------------------
    public void ShowAndFocus()
    {
        // Tray'de askiya alinmis WebView'i uyandir (bkz. HideToTray).
        try
        {
            if (_webViewReady && WebView.CoreWebView2 != null)
                WebView.CoreWebView2.Resume();
        }
        catch
        {
            // Resume destegi/durumu yoksa sessiz gec: pencere yine acilir.
        }
        Show();
        if (WindowState == WindowState.Minimized)
            WindowState = WindowState.Normal;
        ShowInTaskbar = true;
        Activate();
        Topmost = true;
        Topmost = false;
        Focus();
    }

    public void HideToTray()
    {
        Hide();
        ShowInTaskbar = false;
        _ = SuspendWebViewWhileHiddenAsync();
    }

    /// <summary>
    /// Tray'e kuculunce WebView2 renderer'ini askiya al: dashboard gorunmezken
    /// de animasyon/timer'lariyla GPU-CPU tuketmeye devam ediyordu.
    /// TrySuspendAsync Edge sekme uykusuyla ayni mekanizmadir; pencere tekrar
    /// gosterilirken Resume() cagrilir (ShowAndFocus).
    /// </summary>
    private async Task SuspendWebViewWhileHiddenAsync()
    {
        try
        {
            if (!_webViewReady || WebView.CoreWebView2 == null)
                return;
            // Gorunurluk degisiminin WebView'e islenmesi icin kisa bekleme;
            // gorunur durumda TrySuspendAsync zaten false doner.
            await Task.Delay(500).ConfigureAwait(true);
            if (!IsVisible && WebView.CoreWebView2 != null)
                await WebView.CoreWebView2.TrySuspendAsync().ConfigureAwait(true);
        }
        catch
        {
            // Askiya alma basarisiz olsa da davranis bozulmaz (eski durum).
        }
    }

    /// <summary>Gercek cikis: kapanmaya izin ver ve QuitRequested tetikle.</summary>
    public void RequestQuit()
    {
        _reallyClosing = true;
        QuitRequested?.Invoke();
        Close();
    }

    /// <summary>
    /// Tray/restart gibi pencere DISI bir yoldan cikis baslatildiginda cagrilir:
    /// boylece Application.Shutdown() pencereyi kapatirken Closing handler'i
    /// onu tray'e kucultmez (close-to-tray atlanir).
    /// </summary>
    public void PrepareForShutdown() => _reallyClosing = true;

    // -- olaylar -------------------------------------------------------------
    private void Window_Closing(object? sender, CancelEventArgs e)
    {
        // X butonu: kapatma yerine tray'e kucult.
        if (!_reallyClosing && CloseToTray)
        {
            e.Cancel = true;
            HideToTray();
            if (!_firstHideNoticeShown)
            {
                _firstHideNoticeShown = true;
                MessageBox.Show(
                    _strings.BackgroundNotice,
                    "MCP Core Personal",
                    MessageBoxButton.OK, MessageBoxImage.Information);
            }
        }
    }

    private void Window_StateChanged(object? sender, EventArgs e)
    {
        // minimize_to_tray=true ise minimize -> gizle.
        if (MinimizeToTray && WindowState == WindowState.Minimized)
            HideToTray();
    }

    private void Window_PreviewKeyDown(object? sender, KeyEventArgs e)
    {
        if (_devMode)
            return;
        // Production: tarayici/devtools tuslari (ek savunma; AreBrowserAccelerator
        // KeysEnabled=false zaten kapatir).
        if (e.Key == Key.F12)
        {
            e.Handled = true;
            return;
        }
        bool ctrl = (Keyboard.Modifiers & ModifierKeys.Control) == ModifierKeys.Control;
        bool shift = (Keyboard.Modifiers & ModifierKeys.Shift) == ModifierKeys.Shift;
        if (ctrl && shift && (e.Key == Key.I || e.Key == Key.J || e.Key == Key.C))
            e.Handled = true;
        else if (ctrl && (e.Key == Key.L || e.Key == Key.R || e.Key == Key.T ||
                          e.Key == Key.N || e.Key == Key.P || e.Key == Key.U))
            e.Handled = true;
        else if ((Keyboard.Modifiers & ModifierKeys.Alt) == ModifierKeys.Alt &&
                 (e.SystemKey == Key.Left || e.SystemKey == Key.Right))
            e.Handled = true;
    }

    private void RetryButton_Click(object sender, RoutedEventArgs e)
    {
        ErrorOverlay.Visibility = Visibility.Collapsed;
        LoadingOverlay.Visibility = Visibility.Visible;
        LoadingProgress.IsIndeterminate = true;
        LoadingText.Text = _strings.Retrying;
        RetryRequested?.Invoke();
    }
}
