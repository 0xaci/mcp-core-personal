using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace McpCorePersonal.Desktop;

/// <summary>
/// Shell ayarlari. Varsayilanlar koddadir (tek-exe dagitimda
/// ayri dosya gerekmez). Exe yaninda OPSIYONEL bir appsettings.json varsa
/// uzerine biner (guc kullanicisi override'i; System.Text.Json ile okunur).
/// </summary>
public sealed class AppConfig
{
    public WindowConfig Window { get; set; } = new();
    public SingleInstanceConfig SingleInstance { get; set; } = new();
    public BackendConfig Backend { get; set; } = new();
    public string AppUserModelId { get; set; } = "com.mcpcore.personal";

    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        PropertyNameCaseInsensitive = true,
        ReadCommentHandling = JsonCommentHandling.Skip,
        AllowTrailingCommas = true,
    };

    public static AppConfig Load()
    {
        try
        {
            var path = Path.Combine(AppContext.BaseDirectory, "appsettings.json");
            if (File.Exists(path))
            {
                var cfg = JsonSerializer.Deserialize<AppConfig>(
                    File.ReadAllText(path), JsonOpts);
                if (cfg != null)
                    return Normalize(cfg);
            }
        }
        catch
        {
            // Bozuk/eksik override -> koddaki varsayilanlar.
        }
        return new AppConfig();
    }

    private static AppConfig Normalize(AppConfig cfg)
    {
        cfg.Window ??= new WindowConfig();
        cfg.SingleInstance ??= new SingleInstanceConfig();
        cfg.Backend ??= new BackendConfig();

        var window = cfg.Window;
        if (string.IsNullOrWhiteSpace(window.Title))
            window.Title = "MCP Core Personal";
        if (!double.IsFinite(window.MinWidth) || window.MinWidth < 320)
            window.MinWidth = 1024;
        if (!double.IsFinite(window.MinHeight) || window.MinHeight < 240)
            window.MinHeight = 720;
        if (!double.IsFinite(window.Width) || window.Width < window.MinWidth)
            window.Width = Math.Max(1280, window.MinWidth);
        if (!double.IsFinite(window.Height) || window.Height < window.MinHeight)
            window.Height = Math.Max(820, window.MinHeight);

        var single = cfg.SingleInstance;
        if (string.IsNullOrWhiteSpace(single.MutexName))
            single.MutexName = "Local\\MCPCorePersonal";
        if (string.IsNullOrWhiteSpace(single.PipeName))
            single.PipeName = "MCPCorePersonal.CurrentUser";

        var backend = cfg.Backend;
        var mode = backend.Mode?.Trim().ToLowerInvariant();
        backend.Mode = mode is "exe" or "python" ? mode : "exe";
        if (string.IsNullOrWhiteSpace(backend.BackendExe))
            backend.BackendExe = "mcp-core-backend.exe";
        if (string.IsNullOrWhiteSpace(backend.PythonExe))
            backend.PythonExe = "python";
        if (string.IsNullOrWhiteSpace(backend.ScriptPath))
            backend.ScriptPath = "..\\run.py";
        backend.Arguments = (backend.Arguments ?? Array.Empty<string>())
            .Where(argument => !string.IsNullOrWhiteSpace(argument))
            .ToArray();
        if (!backend.Arguments.Contains("--desktop-mode", StringComparer.Ordinal))
            backend.Arguments = [.. backend.Arguments, "--desktop-mode"];
        if (backend.Port is < 1 or > 65535)
            backend.Port = 8787;
        backend.ReadyTimeoutSeconds = backend.ReadyTimeoutSeconds <= 0
            ? 30
            : Math.Min(backend.ReadyTimeoutSeconds, 300);
        backend.PollIntervalMs = backend.PollIntervalMs <= 0
            ? 250
            : Math.Clamp(backend.PollIntervalMs, 50, 5000);
        if (string.IsNullOrWhiteSpace(cfg.AppUserModelId))
            cfg.AppUserModelId = "com.mcpcore.personal";
        return cfg;
    }

    /// <summary>MCPCORE_DEV=1 ise development modu (DevTools acik).</summary>
    public static bool IsDevelopmentMode()
    {
        var v = Environment.GetEnvironmentVariable("MCPCORE_DEV");
        return !string.IsNullOrEmpty(v) && v != "0" &&
               !v.Equals("false", StringComparison.OrdinalIgnoreCase);
    }
}

public sealed class WindowConfig
{
    public string Title { get; set; } = "MCP Core Personal";
    public double Width { get; set; } = 1280;
    public double Height { get; set; } = 820;
    public double MinWidth { get; set; } = 1024;
    public double MinHeight { get; set; } = 720;
}

public sealed class SingleInstanceConfig
{
    // Local\ scope: tek kullanici oturumu icinde tek instance.
    public string MutexName { get; set; } = "Local\\MCPCorePersonal";
    public string PipeName { get; set; } = "MCPCorePersonal.CurrentUser";
}

public sealed class BackendConfig
{
    // "exe" -> paketlenmis backend; "python" -> dev interpreter + run.py.
    public string Mode { get; set; } = "exe";
    public string BackendExe { get; set; } = "mcp-core-backend.exe";
    public string PythonExe { get; set; } = "python";
    public string ScriptPath { get; set; } = "..\\run.py";
    [JsonConverter(typeof(StringOrArrayConverter))]
    public string[] Arguments { get; set; } = ["--desktop-mode"];
    public int Port { get; set; } = 8787;
    public int ReadyTimeoutSeconds { get; set; } = 30;
    public int PollIntervalMs { get; set; } = 250;
}

public sealed class StringOrArrayConverter : JsonConverter<string[]>
{
    public override string[] Read(
        ref Utf8JsonReader reader,
        Type typeToConvert,
        JsonSerializerOptions options)
    {
        if (reader.TokenType == JsonTokenType.String)
            return (reader.GetString() ?? "").Split(
                ' ', StringSplitOptions.RemoveEmptyEntries);
        if (reader.TokenType == JsonTokenType.Null)
            return Array.Empty<string>();
        if (reader.TokenType != JsonTokenType.StartArray)
            throw new JsonException("Backend Arguments string veya dizi olmali.");
        var values = new List<string>();
        while (reader.Read() && reader.TokenType != JsonTokenType.EndArray)
        {
            if (reader.TokenType != JsonTokenType.String)
                throw new JsonException("Backend Arguments yalniz string icermeli.");
            values.Add(reader.GetString() ?? "");
        }
        return values.ToArray();
    }

    public override void Write(
        Utf8JsonWriter writer,
        string[] value,
        JsonSerializerOptions options)
    {
        writer.WriteStartArray();
        foreach (var argument in value)
            writer.WriteStringValue(argument);
        writer.WriteEndArray();
    }
}
