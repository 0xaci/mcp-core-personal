using System.IO;
using System.Reflection;

namespace McpCorePersonal.Desktop;

/// <summary>
/// Gomulu kaynak erisimi. Tek-exe (PublishSingleFile) dagitimda AppIcon.ico
/// diskte exe yaninda BULUNMAZ; tray/pencere ikonu bu gomulu kaynaktan yuklenir
/// (aksi halde tray icon cizilmez). Bkz. csproj EmbeddedResource AppIcon.ico.
/// </summary>
internal static class AppResources
{
    private const string IconName = "AppIcon.ico";

    /// <summary>Gomulu AppIcon.ico akisi (yoksa null). Cagiran dispose etmeli.</summary>
    public static Stream? OpenAppIcon()
    {
        var asm = Assembly.GetExecutingAssembly();
        var name = asm.GetManifestResourceNames().FirstOrDefault(
            n => n.EndsWith(IconName, StringComparison.OrdinalIgnoreCase));
        return name == null ? null : asm.GetManifestResourceStream(name);
    }
}
