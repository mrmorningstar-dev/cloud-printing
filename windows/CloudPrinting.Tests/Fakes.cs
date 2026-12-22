using System.Collections.Concurrent;
using System.Net;
using System.Text;
using System.Text.Json;

namespace CloudPrinting.Tests;

/// <summary>The backend, as far as printing a job needs it.</summary>
internal sealed class FakeServer : HttpMessageHandler
{
    public ConcurrentQueue<(string State, string Message)> Reports { get; } = new();
    public Func<string, HttpResponseMessage?> OnReport { get; set; } = _ => null;
    public Func<HttpResponseMessage> OnDownload { get; set; } = () => new(HttpStatusCode.OK) { Content = new StringContent("%PDF") };
    public bool CancelRequested { get; set; }
    public int Tokens;
    public bool TokenTooOld { get; set; }

    public static HttpResponseMessage Refuse(HttpStatusCode status, string code) => new(status)
    {
        Content = new StringContent($$$"""{"error":{"code":"{{{code}}}","message":"No."}}""", Encoding.UTF8, "application/json"),
    };

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken stop)
    {
        stop.ThrowIfCancellationRequested();
        var path = request.RequestUri!.AbsolutePath;
        if (path == "/file") return OnDownload();
        var body = request.Content is null ? "" : await request.Content.ReadAsStringAsync(stop);
        if (path == "/v1/agent/token")
        {
            var number = Interlocked.Increment(ref Tokens);
            return new(HttpStatusCode.OK)
            {
                Content = new StringContent($$"""{"access_token":"t{{number}}","expires_in":900}""", Encoding.UTF8, "application/json"),
            };
        }
        if (TokenTooOld && request.Headers.Authorization!.Parameter == "t1")
            return Refuse(HttpStatusCode.Unauthorized, "not_signed_in");
        using var json = JsonDocument.Parse(body);
        var state = json.RootElement.GetProperty("state").GetString()!;
        if (OnReport(state) is { } answer) return answer;
        Reports.Enqueue((state, json.RootElement.GetProperty("message").GetString()!));
        return new(HttpStatusCode.OK) { Content = new StringContent($$$"""{"cancel":{{{(CancelRequested ? "true" : "false")}}}}""", Encoding.UTF8, "application/json") };
    }
}

internal sealed class FakePrinting : IPrinting
{
    public ConcurrentQueue<PrintRequest> Printed { get; } = new();
    public Func<PrintResult> OnPrint { get; set; } = () => new(7);
    public ConcurrentQueue<QueueStatus> Queue { get; } = new();

    public IReadOnlyList<PrinterInfo> ListPrinters() => [];

    public Task<PrintResult> PrintAsync(PrintRequest request, CancellationToken stop)
    {
        Assert.True(File.Exists(request.File));
        Printed.Enqueue(request);
        return Task.FromResult(OnPrint());
    }

    public bool Cancelled { get; private set; }

    public void Cancel(string printer, uint windowsJobId, string document) => Cancelled = true;

    public QueueStatus GetQueueStatus(string printer, uint windowsJobId, string document) =>
        Queue.TryDequeue(out var status) ? status : new(QueueState.Printed);
}
