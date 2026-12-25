using System.Drawing;
using System.IO;
using System.Windows.Forms;

namespace McpCorePersonal.Desktop;

/// <summary>
/// Sistem tepsisi (tray) yoneticisi. Tek tray icon; mutex
/// alinmadan olusturulmaz (App orkestrasyonu garanti eder). Sol tik pencereyi
/// gosterir/odaklar, sag tik native menuyu acar.
///
/// Menu:
///   Uygulamayi Ac
///   Loglari Ac
///   ----------
///   Cikis
/// </summary>
public sealed class TrayService : IDisposable
{
    private readonly NotifyIcon _icon;
    private readonly ToolStripItem _openItem;
    private readonly ToolStripItem _logsItem;
    private readonly ToolStripItem _quitItem;

    public event Action? OpenRequested;
    public event Action? OpenLogsRequested;
    public event Action? QuitRequested;

    public TrayService(string title, ShellStrings strings)
    {
        _icon = new NotifyIcon
        {
            Text = title,
            Visible = false,
            Icon = LoadIcon(),
        };

        var menu = new ContextMenuStrip();
        menu.Items.Add(new ToolStripLabel(title) { Enabled = false });
        menu.Items.Add(new ToolStripSeparator());
        _openItem = menu.Items.Add(strings.OpenApp, null, (_, _) => OpenRequested?.Invoke());
        _logsItem = menu.Items.Add(strings.OpenLogs, null, (_, _) => OpenLogsRequested?.Invoke());
        menu.Items.Add(new ToolStripSeparator());
        _quitItem = menu.Items.Add(strings.Quit, null, (_, _) => QuitRequested?.Invoke());
        _icon.ContextMenuStrip = menu;

        // Sol tik: pencereyi goster/odakla.
        _icon.MouseClick += (_, e) =>
        {
            if (e.Button == MouseButtons.Left)
                OpenRequested?.Invoke();
        };
    }

    public void Show() => _icon.Visible = true;

    public void ApplyStrings(ShellStrings strings)
    {
        _openItem.Text = strings.OpenApp;
        _logsItem.Text = strings.OpenLogs;
        _quitItem.Text = strings.Quit;
    }

    private static Icon LoadIcon()
    {
        // Tek-exe: ikon diskte yok -> gomulu kaynaktan yukle (tray cizilsin).
        try
        {
            using var stream = AppResources.OpenAppIcon();
            if (stream != null)
                return new Icon(stream);
        }
        catch
        {
            // Gomulu ikon okunamadi.
        }
        // Yedek: exe yaninda dosya (klasor dagitimi) -> yoksa sistem ikonu.
        try
        {
            var path = Path.Combine(AppContext.BaseDirectory, "AppIcon.ico");
            if (File.Exists(path))
                return new Icon(path);
        }
        catch { }
        return SystemIcons.Application;
    }

    public void Dispose()
    {
        try
        {
            _icon.Visible = false;
            _icon.Dispose();
        }
        catch { }
    }
}
