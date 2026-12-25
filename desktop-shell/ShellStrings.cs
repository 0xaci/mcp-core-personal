using System.Globalization;

namespace McpCorePersonal.Desktop;

/// <summary>User-visible native-shell strings. The dashboard owns web UI
/// localization; this catalog keeps WPF/tray/error surfaces in the same TR/EN
/// language without introducing a second resource framework.</summary>
public sealed record ShellStrings(
    string Language,
    string Starting,
    string BackendPreparing,
    string BackendConnectionFailed,
    string BackendNotResponding,
    string Retry,
    string Retrying,
    string OpenApp,
    string OpenLogs,
    string Quit,
    string BackgroundNotice,
    string BackendStartFailed,
    string BackendExitedUnexpectedly,
    string BackendReadyTimeout,
    string WebViewFailed,
    string BackendConnectionLost)
{
    public static ShellStrings FromArgs(IEnumerable<string> args)
    {
        var values = args.ToArray();
        string? requested = null;
        for (var i = 0; i < values.Length; i++)
        {
            if (values[i].StartsWith("--lang=", StringComparison.OrdinalIgnoreCase))
                requested = values[i][7..];
            else if (values[i].Equals("--lang", StringComparison.OrdinalIgnoreCase)
                     && i + 1 < values.Length)
                requested = values[++i];
        }
        return For(requested ?? CultureInfo.CurrentUICulture.TwoLetterISOLanguageName);
    }

    public static ShellStrings For(string? language) =>
        string.Equals(language?.Trim(), "tr", StringComparison.OrdinalIgnoreCase)
            ? Turkish
            : English;

    private static readonly ShellStrings English = new(
        "en",
        "Starting...",
        "Preparing backend...",
        "Could not connect to the backend",
        "The Python backend is not responding.",
        "Try Again",
        "Retrying...",
        "Open MCP Core",
        "Open Logs",
        "Exit",
        "MCP Core is still running in the background. To exit, select “Exit” from the tray menu.",
        "Could not start the Python backend: {0}",
        "The Python backend exited unexpectedly.",
        "The backend was not ready within 30 seconds.",
        "Could not start WebView2. The WebView2 Runtime may not be installed.",
        "The Python backend connection was lost because its process exited. Use the button below to try again.");

    private static readonly ShellStrings Turkish = new(
        "tr",
        "Başlatılıyor...",
        "Backend hazırlanıyor...",
        "Backend bağlantısı kurulamadı",
        "Python backend yanıt vermiyor.",
        "Yeniden Dene",
        "Yeniden deneniyor...",
        "MCP Core'u Aç",
        "Logları Aç",
        "Çıkış",
        "MCP Core arka planda çalışmaya devam ediyor. Çıkmak için tepsi menüsünden “Çıkış”ı seçin.",
        "Python backend başlatılamadı: {0}",
        "Python backend beklenmedik şekilde kapandı.",
        "Backend 30 saniye içinde hazır olmadı.",
        "WebView2 başlatılamadı. WebView2 Runtime kurulu olmayabilir.",
        "Python backend bağlantısı koptu çünkü işlemi kapandı. Yeniden denemek için aşağıdaki düğmeyi kullanın.");
}
