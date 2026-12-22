using System.Net;
using Microsoft.Extensions.Logging.Abstractions;

namespace CloudPrinting.Tests;

public sealed class JobRunnerTests : IDisposable
{
    private readonly DataFolder _data = new(Path.Combine(Path.GetTempPath(), $"cloud-printing-{Guid.NewGuid()}"));
    private readonly FakeServer _server = new();
    private readonly FakePrinting _printing = new();
    private readonly ClaimedJob _job = new(
        Guid.NewGuid(), "claim", "Office", "Report.pdf", new PrintSettings(Copies: 2), "https://files.test/file");
    private readonly JobStore _store;

    public JobRunnerTests()
    {
        _store = new JobStore(_data);
        Directory.CreateDirectory(_data.Root);
    }

    public void Dispose() => Directory.Delete(_data.Root, recursive: true);

    private JobRunner NewRunner(TimeSpan? giveUp = null) => new(
        new Api(new HttpClient(_server), "https://api.test", () => "secret"), new HttpClient(_server), _store, _data,
        _printing, NullLogger<JobRunner>.Instance)
    {
        QueueCheckEvery = TimeSpan.FromMilliseconds(1),
        RetryEvery = TimeSpan.FromMilliseconds(5),
        GiveUpStartingAfter = giveUp ?? TimeSpan.FromSeconds(20),
    };

    private async Task RunAsync(JobRunner? runner = null)
    {
        runner ??= NewRunner();
        await runner.RunAsync(_job, default);
        await runner.SettledAsync();
    }

    private IEnumerable<string> States => _server.Reports.Select(r => r.State);

    private void AssertNothingLeft()
    {
        Assert.Empty(_store.ReadAll());
        Assert.Empty(Directory.EnumerateFiles(_data.Work));
    }

    [Fact]
    public async Task Prints_and_reports()
    {
        await RunAsync();
        Assert.Equal(["printing", "completed"], States);
        var request = Assert.Single(_printing.Printed);
        Assert.Equal(("Office", 2), (request.Printer, request.Settings.Copies));
        AssertNothingLeft();
    }

    [Fact]
    public async Task Passes_on_what_the_printer_needs()
    {
        foreach (var message in new[] { "", "Out of paper.", "Out of paper.", "" })
            _printing.Queue.Enqueue(new(QueueState.Waiting, message));
        await RunAsync();
        Assert.Equal(
            [("printing", ""), ("printing", ""), ("printing", "Out of paper."), ("printing", ""), ("completed", "")], _server.Reports);
    }

    [Theory]
    [InlineData(false, "failed")]
    [InlineData(true, "needs_attention")]
    public async Task Repeating_is_offered_only_when_no_paper_came_out(bool pagesSent, string expected)
    {
        _printing.OnPrint = () => new(7, "The driver stopped.", pagesSent);
        await RunAsync();
        Assert.Equal(["printing", expected], States);
        AssertNothingLeft();
    }

    [Fact]
    public async Task User_can_cancel_a_job_that_waits_for_paper()
    {
        _printing.Queue.Enqueue(new(QueueState.Waiting, "Out of paper."));
        _printing.OnPrint = () =>
        {
            _server.CancelRequested = true;
            return new(7);
        };
        await RunAsync();
        Assert.True(_printing.Cancelled);
        Assert.Equal("cancelled", States.Last());
        AssertNothingLeft();
    }

    [Fact]
    public async Task Job_that_vanishes_during_a_problem_needs_a_person()
    {
        _printing.Queue.Enqueue(new(QueueState.Waiting, "Paper jam."));
        _printing.Queue.Enqueue(new(QueueState.Gone));
        await RunAsync();
        Assert.Equal("needs_attention", States.Last());
        Assert.Contains("Paper jam.", _server.Reports.Last().Message);
    }

    [Fact]
    public async Task Full_disk_is_explained()
    {
        _server.OnDownload = () => throw new IOException("full", unchecked((int)0x80070070));
        await RunAsync();
        Assert.Equal([("failed", "The disk of the printer PC is full.")], _server.Reports);
        Assert.Empty(_printing.Printed);
    }

    [Fact]
    public async Task Job_deleted_in_Windows_is_a_failure()
    {
        _printing.Queue.Enqueue(new(QueueState.Removed));
        await RunAsync();
        Assert.Equal(["printing", "failed"], States);
    }

    [Theory]
    [InlineData("claim_lost")]
    [InlineData("wrong_state")]
    public async Task Never_prints_when_the_server_says_no(string code)
    {
        _server.OnReport = _ => FakeServer.Refuse(HttpStatusCode.Conflict, code);
        await RunAsync();
        Assert.Empty(_printing.Printed);
        AssertNothingLeft();
    }

    [Fact]
    public async Task Never_prints_when_the_server_cannot_be_reached()
    {
        _server.OnReport = state => state == "printing" ? new(HttpStatusCode.BadGateway) : null;
        await RunAsync(NewRunner(giveUp: TimeSpan.FromMilliseconds(30)));
        Assert.Empty(_printing.Printed);
        Assert.Equal(["failed"], States);
        AssertNothingLeft();
    }

    [Fact]
    public async Task Delivers_the_result_after_an_internet_cut()
    {
        var cuts = 3;
        _server.OnReport = state =>
            state == "completed" && Interlocked.Decrement(ref cuts) >= 0 ? throw new HttpRequestException("cut") : null;
        await RunAsync();
        Assert.Equal(["printing", "completed"], States);
        Assert.Single(_printing.Printed);
        AssertNothingLeft();
    }

    [Fact]
    public async Task Interrupted_download_goes_back_to_the_queue()
    {
        _server.OnDownload = () => throw new HttpRequestException("cut");
        await RunAsync();
        Assert.Equal(["queued"], States);
        Assert.Empty(_printing.Printed);
        AssertNothingLeft();
    }

    [Fact]
    public async Task Missing_file_is_a_failure()
    {
        _server.OnDownload = () => new(HttpStatusCode.NotFound);
        await RunAsync();
        Assert.Equal(["failed"], States);
    }

    [Theory]
    [InlineData(0, "needs_attention")] // the PC lost power while printing
    [InlineData(1, "completed")] // the document was already in the Windows queue
    [InlineData(2, "failed")] // only the report was missing
    public async Task Continues_after_a_restart_without_printing_again(int step, string expected)
    {
        _store.Save(new(_job.JobId, "claim", "Office") { Step = (JobStep)step, Result = step == 2 ? "failed" : "" });
        Directory.CreateDirectory(_data.Work);
        File.WriteAllText(Path.Combine(_data.Work, "left-over.pdf"), "");
        var runner = NewRunner();
        runner.Resume(default);
        await runner.SettledAsync();
        Assert.Equal([expected], States);
        Assert.Empty(_printing.Printed);
        AssertNothingLeft();
    }

    [Fact]
    public async Task Stopping_the_service_keeps_the_job_for_the_next_start()
    {
        using var stop = new CancellationTokenSource();
        _printing.Queue.Enqueue(new(QueueState.Waiting));
        _printing.OnPrint = () =>
        {
            stop.Cancel();
            return new(7);
        };
        var runner = NewRunner();
        await runner.RunAsync(_job, stop.Token);
        await runner.SettledAsync();
        Assert.Equal(JobStep.InQueue, Assert.Single(_store.ReadAll()).Step);
    }

    [Fact]
    public async Task Gets_a_new_token_when_the_old_one_is_refused()
    {
        _server.TokenTooOld = true;
        await RunAsync();
        Assert.Equal(["printing", "completed"], States);
        Assert.Equal(2, _server.Tokens);
    }

    [Fact]
    public void Damaged_job_file_does_not_stop_the_program()
    {
        Directory.CreateDirectory(_data.Jobs);
        File.WriteAllText(Path.Combine(_data.Jobs, "x.json"), "\0\0");
        Assert.Empty(_store.ReadAll());
    }
}
