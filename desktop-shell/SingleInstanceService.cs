using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Text.Json;
using System.Threading;

namespace McpCorePersonal.Desktop;

/// <summary>
/// Tek instance kontrolu. Windows named mutex ile tek
/// kopya garanti edilir; ikinci kopya named pipe uzerinden mevcut pencereye
/// "show" komutu gonderip cikar.
///
/// Mutex adi kullanici scope'unda (Local\) ve urun-specific'tir; bu sistem-wide
/// guvenlik kontrolu DEGILDIR, yalniz tek instance icindir.
/// </summary>
public sealed class SingleInstanceService : IDisposable
{
    private const string ShowPayload = "{\"command\":\"show\"}";
    private const int MaxPayloadChars = 1024;

    private readonly string _mutexName;
    private readonly string _pipeName;
    private Mutex? _mutex;
    private CancellationTokenSource? _serverCts;
    private bool _ownsMutex;

    /// <summary>Baska kopyadan "show" istegi gelince tetiklenir (UI thread'e
    /// marshal etmek cagiranin sorumlulugundadir).</summary>
    public event Action? ShowRequested;

    public SingleInstanceService(SingleInstanceConfig config)
    {
        _mutexName = config.MutexName;
        _pipeName = config.PipeName;
    }

    /// <summary>
    /// Mutex'i almaya calis. true -> bu ilk/tek instance (pipe sunucusu baslar).
    /// false -> zaten calisan instance var (cagiran NotifyExisting cagirmali).
    /// </summary>
    public bool TryAcquire()
    {
        _mutex = new Mutex(initiallyOwned: true, _mutexName, out _ownsMutex);
        if (_ownsMutex)
        {
            StartPipeServer();
            return true;
        }
        return false;
    }

    /// <summary>Calisan instance'a "show" komutu gonder (ikinci acilis akisi).</summary>
    public bool NotifyExisting(int timeoutMs = 2000)
    {
        try
        {
            using var client = new NamedPipeClientStream(
                ".", _pipeName, PipeDirection.Out);
            client.Connect(timeoutMs);
            var bytes = Encoding.UTF8.GetBytes(ShowPayload);
            client.Write(bytes, 0, bytes.Length);
            client.Flush();
            return true;
        }
        catch
        {
            return false;
        }
    }

    private void StartPipeServer()
    {
        _serverCts = new CancellationTokenSource();
        var token = _serverCts.Token;
        _ = Task.Run(() => ServerLoopAsync(token), token);
    }

    private async Task ServerLoopAsync(CancellationToken token)
    {
        while (!token.IsCancellationRequested)
        {
            try
            {
                using var server = new NamedPipeServerStream(
                    _pipeName, PipeDirection.In, 1,
                    PipeTransmissionMode.Byte,
                    PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                await server.WaitForConnectionAsync(token).ConfigureAwait(false);
                using var reader = new StreamReader(server, Encoding.UTF8);
                using var readCts = CancellationTokenSource.CreateLinkedTokenSource(token);
                readCts.CancelAfter(TimeSpan.FromSeconds(2));
                var payload = new StringBuilder();
                var buffer = new char[256];
                while (payload.Length <= MaxPayloadChars)
                {
                    var count = await reader
                        .ReadAsync(buffer.AsMemory(), readCts.Token)
                        .ConfigureAwait(false);
                    if (count == 0)
                        break;
                    payload.Append(buffer, 0, count);
                }
                if (payload.Length > MaxPayloadChars)
                    continue;
                if (TryParseShow(payload.ToString()))
                {
                    ShowRequested?.Invoke();
                }
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested)
            {
                break;
            }
            catch (OperationCanceledException)
            {
                // Bir istemci baglanip veri/EOF gondermezse onu dusur ve yeni
                // show isteklerini dinlemeye devam et.
            }
            catch
            {
                // Bozuk baglanti: dongu devam etsin.
            }
        }
    }

    private static bool TryParseShow(string payload)
    {
        if (string.IsNullOrWhiteSpace(payload))
            return false;
        try
        {
            using var doc = JsonDocument.Parse(payload);
            return doc.RootElement.TryGetProperty("command", out var cmd) &&
                   cmd.GetString() == "show";
        }
        catch { return false; }
    }

    public void Dispose()
    {
        try { _serverCts?.Cancel(); } catch { }
        try
        {
            if (_mutex != null)
            {
                if (_ownsMutex)
                {
                    try { _mutex.ReleaseMutex(); } catch { }
                }
                _mutex.Dispose();
            }
        }
        catch { }
        _serverCts?.Dispose();
    }
}
