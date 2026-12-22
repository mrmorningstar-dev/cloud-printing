using System.ComponentModel;
using System.Net.WebSockets;
using System.Text.Json;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace CloudPrinting;

/// <summary>
/// The background service: keeps the server informed about the printers and prints what it
/// sends. It must keep running for months without a person, so every fault is logged and
/// tried again.
/// </summary>
internal sealed class AgentService(DataFolder data, IPrinting printing, ILoggerFactory logs) : BackgroundService
{
    private static readonly TimeSpan CheckJobsEvery = TimeSpan.FromSeconds(60);
    private static readonly TimeSpan CheckPrintersEvery = TimeSpan.FromSeconds(30);
    private static readonly TimeSpan SendPrintersEvery = TimeSpan.FromMinutes(10);
    private readonly ILogger _log = logs.CreateLogger<AgentService>();
    private readonly SemaphoreSlim _wake = new(0, 1);
    private volatile bool _resendPrinters;

    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        _log.LogInformation("Started, version {Version}", AppInfo.Version);
        try
        {
            var (server, secret) = await WaitForPairingAsync(stop);
            using var http = NewHttp();
            using var files = NewHttp();
            files.Timeout = Timeout.InfiniteTimeSpan; // each download has its own limit
            var api = new Api(http, server, () => secret);
            var runner = new JobRunner(api, files, new JobStore(data), data, printing, logs.CreateLogger<JobRunner>());
            runner.Resume(stop);
            await Task.WhenAll(
                RepeatAsync("printers", SendPrintersAsync(api, stop), stop),
                RepeatAsync("jobs", TakeJobsAsync(api, runner, stop), stop),
                RepeatAsync("live connection", ListenAsync(api, runner, stop), stop));
        }
        catch (OperationCanceledException) when (stop.IsCancellationRequested)
        {
        }
        _log.LogInformation("Stopped");
    }

    /// <summary>Follows DNS changes, although the program runs for months.</summary>
    private static HttpClient NewHttp() =>
        new(new SocketsHttpHandler { PooledConnectionLifetime = TimeSpan.FromMinutes(5) });

    private async Task<(string Server, string Secret)> WaitForPairingAsync(CancellationToken stop)
    {
        for (var first = true; ; first = false)
        {
            try
            {
                if (data.ReadSettings() is { } settings && data.ReadSecret() is { } secret)
                    return (settings.Server, secret);
                if (first) _log.LogWarning("Not paired yet. Run Cloud Printing setup.");
            }
            catch (Exception e)
            {
                _log.LogError(e, "Could not read the settings");
            }
            await Task.Delay(TimeSpan.FromSeconds(5), stop);
        }
    }

    /// <summary>Runs one step again and again. The step says how long to wait before the next one.</summary>
    private async Task RepeatAsync(string name, Func<Task<TimeSpan>> step, CancellationToken stop)
    {
        var faults = 0;
        while (!stop.IsCancellationRequested)
        {
            TimeSpan wait;
            try
            {
                wait = await step();
                faults = 0;
            }
            catch (OperationCanceledException) when (stop.IsCancellationRequested)
            {
                return;
            }
            catch (ApiException e) when (e.PcRemoved)
            {
                _log.LogWarning("This PC was disconnected from the account. Run Cloud Printing setup to connect it again.");
                wait = TimeSpan.FromMinutes(10);
            }
            catch (Exception e)
            {
                // 2, 4, 8 ... up to 60 seconds, with some chance in it, so that all PCs do not
                // come back in the same second after the server was away.
                wait = TimeSpan.FromSeconds(Math.Min(60, Math.Pow(2, ++faults)) * (0.5 + Random.Shared.NextDouble() / 2));
                if (e is HttpRequestException or WebSocketException)
                    _log.LogWarning("{Name}: {Error} Next try in {Seconds:0} s", name, e.Message, wait.TotalSeconds);
                else
                    _log.LogError(e, "{Name}: unexpected fault. Next try in {Seconds:0} s", name, wait.TotalSeconds);
            }
            try
            {
                await Task.Delay(wait, stop);
            }
            catch (OperationCanceledException)
            {
                return;
            }
        }
    }

    private Func<Task<TimeSpan>> SendPrintersAsync(Api api, CancellationToken stop)
    {
        IReadOnlyList<PrinterInfo>? sent = null;
        var sentAt = DateTime.MinValue;
        return async () =>
        {
            IReadOnlyList<PrinterInfo> printers;
            try
            {
                printers = await Task.Run(printing.ListPrinters, stop); // a driver can be slow
            }
            catch (Win32Exception e) when (sent is not null)
            {
                _log.LogError(e, "Could not list the printers");
                printers = [.. sent.Select(p => p with { Status = "error", StatusMessage = PrinterMessages.NoSpooler })];
            }
            var resend = _resendPrinters;
            if (sent is null || resend || DateTime.UtcNow - sentAt > SendPrintersEvery || !Same(sent, printers))
            {
                _resendPrinters = false;
                await api.SendPrintersAsync(printers, stop);
                if (sent is null || !Same(sent, printers))
                    _log.LogInformation("Sent the list of {Count} printers", printers.Count);
                (sent, sentAt) = (printers, DateTime.UtcNow);
            }
            return CheckPrintersEvery;
        };
    }

    internal static bool Same(IReadOnlyList<PrinterInfo> a, IReadOnlyList<PrinterInfo> b) =>
        Text(a) == Text(b);

    private static string Text(IReadOnlyList<PrinterInfo> printers) =>
        JsonSerializer.Serialize(new PrinterList("", printers), Json.Default.PrinterList);

    private Func<Task<TimeSpan>> TakeJobsAsync(Api api, JobRunner runner, CancellationToken stop) => async () =>
    {
        while (await api.ClaimAsync(stop) is { } job)
            await runner.RunAsync(job, stop);
        await _wake.WaitAsync(CheckJobsEvery, stop);
        return TimeSpan.Zero;
    };

    private void Wake()
    {
        try
        {
            _wake.Release();
        }
        catch (SemaphoreFullException)
        {
            // It is already going to check.
        }
    }

    private Func<Task<TimeSpan>> ListenAsync(Api api, JobRunner runner, CancellationToken stop)
    {
        string? refused = null;
        return async () =>
        {
            var token = await api.TokenAsync(refused, stop);
            refused = token; // forget it if anything goes wrong: it may be too old
            using var socket = new ClientWebSocket();
            socket.Options.SetRequestHeader("Authorization", $"Bearer {token}");
            socket.Options.KeepAliveInterval = TimeSpan.FromSeconds(30);
            socket.Options.KeepAliveTimeout = TimeSpan.FromSeconds(30);
            using (var limit = CancellationTokenSource.CreateLinkedTokenSource(stop))
            {
                limit.CancelAfter(TimeSpan.FromSeconds(30));
                try
                {
                    await socket.ConnectAsync(api.LiveAddress, limit.Token);
                }
                catch (OperationCanceledException) when (!stop.IsCancellationRequested)
                {
                    throw new WebSocketException("The live connection took too long.");
                }
            }
            _log.LogInformation("Live connection open");
            _resendPrinters = true;
            var buffer = new byte[4096];
            while (true)
            {
                var message = await socket.ReceiveAsync(buffer, stop);
                if (message.MessageType == WebSocketMessageType.Close)
                    throw new WebSocketException($"The server closed the live connection ({(int?)socket.CloseStatus}).");
                // Every message means: there may be something new.
                Wake();
                runner.Nudge();
            }
        };
    }
}
