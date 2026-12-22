using System.Collections.Concurrent;
using System.Net;
using Microsoft.Extensions.Logging;

namespace CloudPrinting;

/// <summary>
/// Takes one claimed job to its end. The rule that everything here protects: paper comes out
/// at most once, and the server always learns what happened, also after a crash or an
/// internet cut.
/// </summary>
internal sealed class JobRunner(
    Api api, HttpClient files, JobStore store, DataFolder data, IPrinting printing, ILogger<JobRunner> log)
{
    private readonly ConcurrentDictionary<Guid, Task> _following = new();
    private volatile int _news;

    // Shorter in tests.
    internal TimeSpan RenewEvery { get; init; } = TimeSpan.FromSeconds(40);
    internal TimeSpan GiveUpStartingAfter { get; init; } = TimeSpan.FromSeconds(90);
    internal TimeSpan QueueCheckEvery { get; init; } = TimeSpan.FromSeconds(1);
    internal TimeSpan RetryEvery { get; init; } = TimeSpan.FromSeconds(5);

    /// <summary>The server has news, perhaps that a job was cancelled. Ask now, not only at the next report.</summary>
    public void Nudge() => Interlocked.Increment(ref _news);

    /// <summary>Continue with what an earlier run of the program left behind.</summary>
    public void Resume(CancellationToken stop)
    {
        foreach (var record in store.ReadAll())
        {
            log.LogInformation("Job {Job}: continuing after a restart, step {Step}", record.JobId, record.Step);
            var next = record.Step == JobStep.Starting
                ? Finish(record, "needs_attention",
                    "The PC restarted while printing. Check the printer before you retry.")
                : record;
            Follow(next, stop);
        }
        if (Directory.Exists(data.Work))
            foreach (var file in Directory.EnumerateFiles(data.Work))
                File.Delete(file);
    }

    /// <summary>Returns when the document is in the Windows queue, so the next job can start.</summary>
    public async Task RunAsync(ClaimedJob job, CancellationToken stop)
    {
        log.LogInformation("Job {Job}: received", job.JobId);
        var file = Path.Combine(data.Work, $"{job.JobId}.pdf");
        Directory.CreateDirectory(data.Work);
        try
        {
            if (!await DownloadAsync(job, file, stop)) return;

            var record = new JobRecord(job.JobId, job.ClaimToken, job.LocalName)
            {
                Document = $"{job.Title} [{job.JobId.ToString()[..8]}]",
            };
            store.Save(record);
            if (!await MayStartAsync(record, stop)) return;

            var request = new PrintRequest(record.Printer, record.Document, file, job.Settings);
            // Not cancelled when the service stops: Windows gives it some time to finish.
            var work = printing.PrintAsync(request, CancellationToken.None);
            var result = await KeepReservedAsync(work, record, "printing", stop);

            record = record with { WindowsJobId = result.WindowsJobId };
            if (result.Error is null)
            {
                record = record with { Step = JobStep.InQueue };
                store.Save(record);
                log.LogInformation("Job {Job}: in the Windows queue as {Id}", job.JobId, result.WindowsJobId);
            }
            else
            {
                log.LogWarning("Job {Job}: {Error}", job.JobId, result.Error);
                record = result.PagesSent
                    ? Finish(record, "needs_attention",
                        $"{result.Error} Some pages may have printed. Check the printer before you retry.")
                    : Finish(record, "failed", result.Error);
            }
            Follow(record, stop);
        }
        finally
        {
            File.Delete(file);
        }
    }

    /// <summary>Wait until all followed jobs are settled. For tests.</summary>
    internal Task SettledAsync() => Task.WhenAll(_following.Values);

    private async Task<bool> DownloadAsync(ClaimedJob job, string path, CancellationToken stop)
    {
        var claim = new JobRecord(job.JobId, job.ClaimToken, job.LocalName);
        for (var attempt = 1; ; attempt++)
        {
            try
            {
                await KeepReservedAsync(DownloadOnceAsync(job.DownloadUrl, path, stop), claim, "claimed", stop);
                return true;
            }
            catch (HttpRequestException e) when (e.StatusCode is
                HttpStatusCode.Forbidden or HttpStatusCode.NotFound or HttpStatusCode.Gone)
            {
                log.LogWarning("Job {Job}: the file is not available ({Status})", job.JobId, e.StatusCode);
                await TryReportAsync(claim, "failed", "The file could not be downloaded.", stop);
                return false;
            }
            catch (IOException e) when ((e.HResult & 0xFFFF) is 112 or 39) // Windows codes for a full disk
            {
                log.LogError("Job {Job}: the disk is full", job.JobId);
                await TryReportAsync(claim, "failed", "The disk of the printer PC is full.", stop);
                return false;
            }
            catch (Exception e) when (e is HttpRequestException or IOException)
            {
                log.LogWarning("Job {Job}: download attempt {Attempt} failed: {Error}", job.JobId, attempt, e.Message);
                if (attempt == 3)
                {
                    // Nothing was printed, so the server can safely offer it again.
                    await TryReportAsync(claim, "queued", "The download was interrupted. Trying again.", stop);
                    return false;
                }
                await Task.Delay(RetryEvery, stop);
            }
        }
    }

    private async Task<bool> DownloadOnceAsync(string url, string path, CancellationToken stop)
    {
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(stop);
        limit.CancelAfter(TimeSpan.FromMinutes(10));
        try
        {
            using var answer = await files.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, limit.Token);
            answer.EnsureSuccessStatusCode();
            await using var target = File.Create(path);
            await answer.Content.CopyToAsync(target, limit.Token);
            return true;
        }
        catch (OperationCanceledException e) when (!stop.IsCancellationRequested)
        {
            throw new HttpRequestException("The download took too long.", e);
        }
    }

    /// <summary>
    /// Ask the server for permission to print. Without a clear yes, nothing is printed.
    /// </summary>
    private async Task<bool> MayStartAsync(JobRecord record, CancellationToken stop)
    {
        var giveUp = DateTime.UtcNow + GiveUpStartingAfter;
        while (true)
        {
            try
            {
                await api.ReportAsync(record.JobId, record.ClaimToken, "printing", "", stop);
                return true;
            }
            catch (OperationCanceledException)
            {
                Finish(record, "failed", "The PC was turned off before printing. Nothing was printed.");
                throw;
            }
            catch (ApiException e)
            {
                log.LogInformation("Job {Job}: not printed, the server said {Code}", record.JobId, e.Code);
                store.Remove(record.JobId);
                return false;
            }
            catch (HttpRequestException) when (DateTime.UtcNow < giveUp && !stop.IsCancellationRequested)
            {
                await Task.WhenAny(Task.Delay(RetryEvery, stop)); // a stop is noticed by the next report
            }
            catch (HttpRequestException)
            {
                // The server may have noted "printing" although its answer never arrived.
                log.LogWarning("Job {Job}: not printed, the server cannot be reached", record.JobId);
                Follow(Finish(record, "failed", "The PC lost its connection before printing. Nothing was printed."), stop);
                return false;
            }
        }
    }

    /// <summary>Tell the server regularly that the job is still being worked on.</summary>
    private async Task<T> KeepReservedAsync<T>(Task<T> work, JobRecord record, string state, CancellationToken stop)
    {
        while (await Task.WhenAny(work, Task.Delay(RenewEvery, stop)) != work && !stop.IsCancellationRequested)
            await TryReportAsync(record, state, "", stop);
        return await work;
    }

    private async Task TryReportAsync(JobRecord record, string state, string message, CancellationToken stop)
    {
        try
        {
            await api.ReportAsync(record.JobId, record.ClaimToken, state, message, stop);
        }
        catch (Exception e) when (e is HttpRequestException or ApiException)
        {
            log.LogWarning("Job {Job}: could not report {State}: {Error}", record.JobId, state, e.Message);
        }
    }

    private JobRecord Finish(JobRecord record, string result, string message = "")
    {
        record = record with { Step = JobStep.Finished, Result = result, Message = message };
        store.Save(record);
        return record;
    }

    private void Follow(JobRecord record, CancellationToken stop) =>
        _following[record.JobId] = Task.Run(async () =>
        {
            try
            {
                if (record.Step == JobStep.InQueue)
                {
                    var finished = await WatchQueueAsync(record, stop);
                    if (finished is null) return;
                    record = finished;
                }
                await SettleAsync(record, stop);
            }
            catch (OperationCanceledException)
            {
                // The service is stopping. The record on disk lets the next start continue.
            }
            catch (Exception e)
            {
                log.LogError(e, "Job {Job}: following it failed", record.JobId);
            }
            finally
            {
                _following.TryRemove(record.JobId, out _);
            }
        }, CancellationToken.None);

    /// <summary>Follow the job in the Windows queue until it leaves.</summary>
    private async Task<JobRecord?> WatchQueueAsync(JobRecord record, CancellationToken stop)
    {
        var (told, toldAt, news) = ("", DateTime.UtcNow, -1); // -1: a cancel may already be waiting
        while (true)
        {
            var status = printing.GetQueueStatus(record.Printer, record.WindowsJobId, record.Document);
            switch (status.State)
            {
                case QueueState.Gone when told != "":
                    // It vanished while the printer had a problem. Perhaps a person deleted it.
                    return Finish(record, "needs_attention",
                        $"The job left the Windows print queue after a problem: {told} Check the printer before you retry.");
                case QueueState.Gone or QueueState.Printed:
                    return Finish(record, "completed");
                case QueueState.Removed:
                    return Finish(record, "failed", "The job was removed from the Windows print queue.");
            }
            if (status.Message != told || news != _news || DateTime.UtcNow - toldAt > RenewEvery)
            {
                news = _news;
                try
                {
                    var answer = await api.ReportAsync(
                        record.JobId, record.ClaimToken, "printing", status.Message, stop);
                    if (answer.Cancel)
                    {
                        printing.Cancel(record.Printer, record.WindowsJobId, record.Document);
                        return Finish(record, "cancelled", "Cancelled by you. Some pages may already have printed.");
                    }
                }
                catch (ApiException e)
                {
                    // For example, the PC was disconnected on the website.
                    log.LogInformation("Job {Job}: no longer followed, the server said {Code}", record.JobId, e.Code);
                    store.Remove(record.JobId);
                    return null;
                }
                catch (HttpRequestException)
                {
                    // Printing goes on without the internet.
                }
                (told, toldAt) = (status.Message, DateTime.UtcNow);
            }
            await Task.Delay(QueueCheckEvery, stop);
        }
    }

    /// <summary>Deliver the result, however long the internet is away.</summary>
    private async Task SettleAsync(JobRecord record, CancellationToken stop)
    {
        for (var wait = RetryEvery; ; wait = TimeSpan.FromSeconds(Math.Min(wait.TotalSeconds * 2, 300)))
        {
            try
            {
                await api.ReportAsync(record.JobId, record.ClaimToken, record.Result, record.Message, stop);
                log.LogInformation("Job {Job}: {Result}", record.JobId, record.Result);
                break;
            }
            catch (ApiException e)
            {
                log.LogInformation("Job {Job}: result not needed, the server said {Code}", record.JobId, e.Code);
                break;
            }
            catch (HttpRequestException)
            {
                await Task.Delay(wait, stop);
            }
        }
        store.Remove(record.JobId);
    }
}
