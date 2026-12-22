namespace CloudPrinting;

internal enum QueueState
{
    Waiting,
    Printed,

    /// <summary>No longer in the queue. Normally that means printed.</summary>
    Gone,
    Removed,
}

/// <param name="Message">What the printer needs, for example "Out of paper."</param>
internal sealed record QueueStatus(QueueState State, string Message = "");

/// <summary>What the separate printing process has to do.</summary>
internal sealed record PrintRequest(string Printer, string Document, string File, PrintSettings Settings);

/// <param name="Error">Null when the whole document is in the Windows print queue.</param>
/// <param name="PagesSent">Paper may have come out, so the job must not be repeated by itself.</param>
internal sealed record PrintResult(uint WindowsJobId, string? Error = null, bool PagesSent = false);

/// <summary>The part that needs Windows. Tests use a pretend one.</summary>
internal interface IPrinting
{
    IReadOnlyList<PrinterInfo> ListPrinters();

    /// <summary>Put the document in the print queue. Returns when Windows has all of it.</summary>
    Task<PrintResult> PrintAsync(PrintRequest request, CancellationToken stop);

    QueueStatus GetQueueStatus(string printer, uint windowsJobId, string document);

    /// <summary>Take the job out of the print queue. Pages that are already in the printer still come out.</summary>
    void Cancel(string printer, uint windowsJobId, string document);
}
