using System.Diagnostics;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;

namespace McpCorePersonal.Desktop;

/// <summary>
/// WebView2 guvenlik politikasi. Tarayici davranisi
/// (sag-tik menu, DevTools, accelerator key, dis navigasyon, yeni pencere)
/// kapatilir; dashboard browser sekmesi gibi gorunmez.
/// </summary>
public sealed class WebViewSecurityService
{
    private readonly bool _devMode;
    private Uri? _dashboardOrigin;

    /// <summary>Dashboard JS'inden gelen allowlist host komutlari.</summary>
    public event Action<HostCommand>? CommandReceived;

    public WebViewSecurityService(bool devMode)
    {
        _devMode = devMode;
    }

    /// <summary>
    /// CoreWebView2 hazir olunca cagrilir: ayarlari uygula + olaylari bagla.
    /// </summary>
    public void Apply(CoreWebView2 core)
    {
        var settings = core.Settings;
        settings.AreDefaultContextMenusEnabled = false;
        settings.AreDevToolsEnabled = _devMode;
        settings.AreBrowserAcceleratorKeysEnabled = false;
        settings.IsStatusBarEnabled = false;
        settings.IsZoomControlEnabled = false;
        settings.IsScriptEnabled = true;
        settings.IsWebMessageEnabled = true;
        settings.IsPasswordAutosaveEnabled = false;
        settings.IsGeneralAutofillEnabled = false;
        // "Bu sayfayi disari kaydet" / surukle-birak gibi tarayici jestleri.
        settings.IsSwipeNavigationEnabled = false;
        settings.IsPinchZoomEnabled = false;

        core.NavigationStarting += OnNavigationStarting;
        core.NewWindowRequested += OnNewWindowRequested;
        core.WebMessageReceived += OnWebMessageReceived;
        // Indirme/permission istekleri: yerel dashboard icin sessizce reddet.
        core.DownloadStarting += (_, e) => e.Cancel = true;
    }

    /// <summary>Calisan backend'in tam origin'ini (scheme + host + port) sabitle.</summary>
    public void SetDashboardOrigin(string dashboardUrl)
    {
        if (!Uri.TryCreate(dashboardUrl, UriKind.Absolute, out var uri) ||
            !IsAllowedLocalDashboardUri(uri))
        {
            throw new ArgumentException("Dashboard URL'i yerel HTTP origin'i olmali.",
                nameof(dashboardUrl));
        }
        _dashboardOrigin = new Uri(uri.GetLeftPart(UriPartial.Authority));
    }

    /// <summary>Yalniz yerel dashboard origin'ine (127.0.0.1 / localhost) izin ver.</summary>
    public static bool IsAllowedLocalDashboardUri(Uri uri)
    {
        if (uri.Scheme != Uri.UriSchemeHttp)
            return false;
        var host = uri.Host;
        return host == "127.0.0.1"
            || host.Equals("localhost", StringComparison.OrdinalIgnoreCase)
            || host is "::1" or "[::1]";
    }

    /// <summary>Sistem tarayicisinda acilabilir guvenli dis URL (yalniz http/https).</summary>
    public static bool IsSafeExternalUri(string raw)
    {
        return Uri.TryCreate(raw, UriKind.Absolute, out var uri) &&
               (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps) &&
               !IsAllowedLocalDashboardUri(uri);
    }

    private bool IsAllowedDashboardUri(Uri uri) =>
        _dashboardOrigin != null &&
        uri.Scheme == _dashboardOrigin.Scheme &&
        uri.Host.Equals(_dashboardOrigin.Host, StringComparison.OrdinalIgnoreCase) &&
        uri.Port == _dashboardOrigin.Port;

    private void OnNavigationStarting(object? sender, CoreWebView2NavigationStartingEventArgs e)
    {
        if (Uri.TryCreate(e.Uri, UriKind.Absolute, out var uri) &&
            IsAllowedDashboardUri(uri))
        {
            return; // Yerel dashboard navigasyonu: izinli.
        }

        // file://, javascript:, data:, ms-appx:// ve dis domain: WebView icinde
        // ACMA. http/https ise sistem tarayicisina yonlendir; digerleri sessiz drop.
        e.Cancel = true;
        if (IsSafeExternalUri(e.Uri))
            OpenInSystemBrowser(e.Uri);
        else
            Debug.WriteLine($"[security] navigation engellendi: {e.Uri}");
    }

    private void OnNewWindowRequested(object? sender, CoreWebView2NewWindowRequestedEventArgs e)
    {
        e.Handled = true; // WebView icinde yeni pencere acma.
        if (IsSafeExternalUri(e.Uri))
            OpenInSystemBrowser(e.Uri);
    }

    private void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!Uri.TryCreate(e.Source, UriKind.Absolute, out var source) ||
            !IsAllowedDashboardUri(source))
        {
            Debug.WriteLine($"[security] web message origin reddedildi: {e.Source}");
            return;
        }
        string? raw = null;
        try { raw = e.TryGetWebMessageAsString(); } catch { }
        if (string.IsNullOrEmpty(raw))
        {
            try { raw = e.WebMessageAsJson; } catch { }
        }
        if (string.IsNullOrEmpty(raw))
            return;

        try
        {
            using var doc = JsonDocument.Parse(raw);
            if (!doc.RootElement.TryGetProperty("type", out var typeEl))
                return;
            var type = typeEl.GetString();
            if (string.IsNullOrEmpty(type) || !IsAllowedCommand(type))
                return;

            string? url = null;
            string? language = null;
            if (type == "external.open" &&
                doc.RootElement.TryGetProperty("url", out var urlEl))
            {
                url = urlEl.GetString();
                // external.open: yalniz guvenli http/https sistem tarayicisinda.
                if (string.IsNullOrEmpty(url) || !IsSafeExternalUri(url))
                {
                    Debug.WriteLine($"[security] external.open reddedildi: {url}");
                    return;
                }
            }
            if (type == "language.set")
            {
                if (!doc.RootElement.TryGetProperty("language", out var languageEl))
                    return;
                language = languageEl.GetString()?.Trim().ToLowerInvariant();
                if (language is not ("tr" or "en"))
                    return;
            }
            CommandReceived?.Invoke(new HostCommand(type, url, language));
        }
        catch (JsonException)
        {
            // Gecersiz mesaj: yok say.
        }
    }

    private static readonly HashSet<string> Allowlist = new(StringComparer.Ordinal)
    {
        "window.show", "window.hide", "window.focus",
        "app.quit", "logs.open", "external.open", "language.set",
    };

    private static bool IsAllowedCommand(string type) => Allowlist.Contains(type);

    public static void OpenInSystemBrowser(string url)
    {
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = url,
                UseShellExecute = true,
            });
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[security] dis tarayici acilamadi: {ex.Message}");
        }
    }
}

/// <summary>Dashboard'dan gelen allowlist host komutu.</summary>
public readonly record struct HostCommand(
    string Type, string? Url, string? Language = null);
