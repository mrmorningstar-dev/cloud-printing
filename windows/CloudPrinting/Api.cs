using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.Json.Serialization.Metadata;

namespace CloudPrinting;

internal sealed record StartPairing(string MachineName, string Version, string Os);
internal sealed record PairingStarted(
    string DeviceCode, string UserCode, string ApproveUrl, int ExpiresIn, int PollSeconds);
internal sealed record TokenRequest(string Grant, string? DeviceCode = null, string? AgentSecret = null);
internal sealed record TokenAnswer(string AccessToken, int ExpiresIn, string? AgentSecret = null);

internal sealed record Capabilities(
    bool Color, bool Duplex, IReadOnlyList<string> PaperSizes, IReadOnlyList<string> Trays);
internal sealed record PrinterInfo(
    string LocalName, Capabilities Capabilities, string Status, string StatusMessage);
internal sealed record PrinterList(string Version, IReadOnlyList<PrinterInfo> Printers);

internal sealed record PrintSettings(
    int Copies = 1, bool Color = false, string Duplex = "none", string? PaperSize = null,
    string Orientation = "auto", string? PageRange = null, string Scale = "shrink", int ScalePercent = 100,
    int PagesPerSheet = 1, bool Collate = true, string Quality = "normal", string? Tray = null);
internal sealed record ClaimedJob(
    Guid JobId, string ClaimToken, string LocalName, string Title, PrintSettings Settings,
    string DownloadUrl);
internal sealed record StatusReport(string ClaimToken, string State, string Message);

/// <param name="Cancel">The user asked on the website to stop the job.</param>
internal sealed record StatusAnswer(bool Cancel = false);

internal sealed record ErrorBody(ErrorDetail? Error);
internal sealed record ErrorDetail(string Code, string Message);

[JsonSourceGenerationOptions(
    PropertyNamingPolicy = JsonKnownNamingPolicy.SnakeCaseLower,
    DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull)]
[JsonSerializable(typeof(Settings))]
[JsonSerializable(typeof(StartPairing))]
[JsonSerializable(typeof(PairingStarted))]
[JsonSerializable(typeof(TokenRequest))]
[JsonSerializable(typeof(TokenAnswer))]
[JsonSerializable(typeof(PrinterList))]
[JsonSerializable(typeof(ClaimedJob))]
[JsonSerializable(typeof(StatusReport))]
[JsonSerializable(typeof(StatusAnswer))]
[JsonSerializable(typeof(ErrorBody))]
[JsonSerializable(typeof(JobRecord))]
[JsonSerializable(typeof(PrintRequest))]
internal sealed partial class Json : JsonSerializerContext;

/// <summary>The server answered, and said no. Sending the same request again will not help.</summary>
internal sealed class ApiException(HttpStatusCode status, string code, string message) : Exception(message)
{
    public HttpStatusCode Status { get; } = status;
    public string Code { get; } = code;

    /// <summary>The PC was disconnected on the website and has to be paired again.</summary>
    public bool PcRemoved => Code == "agent_removed";
}

/// <summary>Calls the backend. Network trouble and server faults appear as HttpRequestException.</summary>
internal sealed class Api
{
    private readonly HttpClient _http;
    private readonly Func<string?> _secret;
    private readonly SemaphoreSlim _renewing = new(1);
    private string? _token;

    public Api(HttpClient http, string server, Func<string?> secret)
    {
        _http = http;
        _secret = secret;
        _http.BaseAddress = new Uri(server.TrimEnd('/') + "/v1/");
        _http.Timeout = TimeSpan.FromSeconds(30);
        _http.DefaultRequestHeaders.UserAgent.Add(new ProductInfoHeaderValue("CloudPrinting", AppInfo.Version));
    }

    public Uri LiveAddress => new UriBuilder(new Uri(_http.BaseAddress!, "live"))
    {
        Scheme = _http.BaseAddress!.Scheme == Uri.UriSchemeHttps ? "wss" : "ws",
    }.Uri;

    public Task<PairingStarted> StartPairingAsync(StartPairing body, CancellationToken stop) =>
        PostAsync("pairings", body, Json.Default.StartPairing, Json.Default.PairingStarted, stop);

    public Task<TokenAnswer> GetTokenAsync(TokenRequest body, CancellationToken stop) =>
        PostAsync("agent/token", body, Json.Default.TokenRequest, Json.Default.TokenAnswer, stop);

    /// <summary>A valid access token. Pass the one that was refused to get a new one.</summary>
    public async Task<string> TokenAsync(string? refused, CancellationToken stop)
    {
        await _renewing.WaitAsync(stop);
        try
        {
            if (_token is null || _token == refused)
            {
                var secret = _secret() ?? throw new ApiException(
                    HttpStatusCode.Unauthorized, "agent_removed", "This PC is not paired.");
                _token = (await GetTokenAsync(new TokenRequest("secret", AgentSecret: secret), stop)).AccessToken;
            }
            return _token;
        }
        finally
        {
            _renewing.Release();
        }
    }

    public async Task SendPrintersAsync(IReadOnlyList<PrinterInfo> printers, CancellationToken stop)
    {
        var list = new PrinterList(AppInfo.Version, printers);
        using var _ = await SendAsync(
            () => new(HttpMethod.Put, "agent/printers")
            {
                Content = JsonContent.Create(list, Json.Default.PrinterList),
            }, stop);
    }

    public async Task<ClaimedJob?> ClaimAsync(CancellationToken stop)
    {
        using var answer = await SendAsync(() => new(HttpMethod.Post, "agent/jobs/claim"), stop);
        return answer.StatusCode == HttpStatusCode.NoContent
            ? null
            : await answer.Content.ReadFromJsonAsync(Json.Default.ClaimedJob, stop);
    }

    public async Task<StatusAnswer> ReportAsync(
        Guid job, string claimToken, string state, string message, CancellationToken stop)
    {
        var body = new StatusReport(claimToken, state, message);
        using var answer = await SendAsync(
            () => new(HttpMethod.Post, $"agent/jobs/{job}/status")
            {
                Content = JsonContent.Create(body, Json.Default.StatusReport),
            }, stop);
        return (await answer.Content.ReadFromJsonAsync(Json.Default.StatusAnswer, stop))!;
    }

    private async Task<HttpResponseMessage> SendAsync(Func<HttpRequestMessage> make, CancellationToken stop)
    {
        string? token = null;
        for (var attempt = 0; ; attempt++)
        {
            token = await TokenAsync(token, stop);
            using var request = make();
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            var answer = await SendOnceAsync(request, stop);
            if (answer.StatusCode == HttpStatusCode.Unauthorized && attempt == 0)
            {
                answer.Dispose();
                continue;
            }
            await CheckAsync(answer, stop);
            return answer;
        }
    }

    private async Task<TOut> PostAsync<TIn, TOut>(
        string path, TIn body, JsonTypeInfo<TIn> input, JsonTypeInfo<TOut> output, CancellationToken stop)
    {
        using var request = new HttpRequestMessage(HttpMethod.Post, path)
        {
            Content = JsonContent.Create(body, input),
        };
        using var answer = await SendOnceAsync(request, stop);
        await CheckAsync(answer, stop);
        return (await answer.Content.ReadFromJsonAsync(output, stop))!;
    }

    private async Task<HttpResponseMessage> SendOnceAsync(HttpRequestMessage request, CancellationToken stop)
    {
        try
        {
            return await _http.SendAsync(request, stop);
        }
        catch (TaskCanceledException e) when (!stop.IsCancellationRequested)
        {
            throw new HttpRequestException("The server did not answer in time.", e);
        }
    }

    private static async Task CheckAsync(HttpResponseMessage answer, CancellationToken stop)
    {
        if (answer.IsSuccessStatusCode) return;
        using (answer)
        {
            var status = answer.StatusCode;
            if ((int)status >= 500 || status is HttpStatusCode.TooManyRequests or HttpStatusCode.RequestTimeout)
                throw new HttpRequestException($"The server answered {(int)status}.", null, status);
            ErrorDetail? error = null;
            try
            {
                error = (await answer.Content.ReadFromJsonAsync(Json.Default.ErrorBody, stop))?.Error;
            }
            catch (JsonException)
            {
            }
            // Our server always explains a refusal. Anything else comes from something in
            // between, such as a proxy or a hotel login page, so it counts as network trouble.
            if (error is null)
                throw new HttpRequestException($"Unexpected answer {(int)status}.", null, status);
            throw new ApiException(status, error.Code, error.Message);
        }
    }
}
