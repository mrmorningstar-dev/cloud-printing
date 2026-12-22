namespace CloudPrinting;

/// <summary>Turns everything that Windows can report about a printer into text for the user.</summary>
internal static class PrinterMessages
{
    public const string NoSpooler = "The Windows print service is not running on the printer PC.";

    /// <summary>The problems of a printer, the most useful text first.</summary>
    private static readonly (uint Flag, string Text)[] PrinterProblems =
    [
        (0x8, "Paper jam."),
        (0x400000, "A door or cover of the printer is open."),
        (0x10, "Out of paper."),
        (0x40, "There is a problem with the paper."),
        (0x20, "The printer waits for paper in the manual feed."),
        (0x40000, "Out of toner or ink."),
        (0x800, "The output tray is full."),
        (0x200000, "The printer is out of memory."),
        (0x80000, "The printer cannot print this page."),
        (0x4000000, "The printer driver needs an update."),
        (0x80, "The printer is offline."),
        (0x2000000, "The print server is offline."),
        (0x800000, "The state of the print server is unknown."),
        (0x1000, "The printer is not available."),
        (0x100000, "The printer needs attention."),
        (0x4, "The printer is being removed from Windows."),
        (0x1, "The printer is paused in Windows."),
        (0x2, "The printer reports an error."),
    ];

    private static readonly (uint Flag, string Text)[] JobProblems =
    [
        (0x40, "Out of paper."),
        (0x20, "The printer is offline."),
        (0x400, "The printer needs attention."),
        (0x200, "The printer driver cannot print this job."),
        (0x1, "The job is paused in Windows."),
        (0x2, "The printer reports an error."),
    ];

    private const uint Offline = 0x80 | 0x1000 | 0x2000000, TonerLow = 0x20000, WorkOffline = 0x400;
    private const string General = "The printer reports an error.";

    private static string Find((uint Flag, string Text)[] problems, uint status) =>
        problems.FirstOrDefault(p => status.HasAny(p.Flag)).Text ?? "";

    private static string PrinterProblem(uint status, uint attributes)
    {
        var problem = Find(PrinterProblems, status);
        return problem is "" or General && attributes.HasAny(WorkOffline) ? "The printer is offline." : problem;
    }

    /// <summary>For the list of printers: ready, offline or error.</summary>
    public static (string Status, string Message) StatusOf(uint status, uint attributes)
    {
        var problem = PrinterProblem(status, attributes);
        if (problem == "") return ("ready", status.HasAny(TonerLow) ? "Toner or ink is low." : "");
        return (status.HasAny(Offline) || attributes.HasAny(WorkOffline) ? "offline" : "error", problem);
    }

    /// <summary>For one job in the Windows queue.</summary>
    public static QueueStatus QueueStatusOf(uint job, string driverText, uint printer, uint attributes)
    {
        if (job.HasAny(0x80 | 0x1000)) return new(QueueState.Printed); // printed, or complete
        if (job.HasAny(0x4 | 0x100)) return new(QueueState.Removed); // being deleted
        var (own, general) = (Find(JobProblems, job), PrinterProblem(printer, attributes));
        // The printer usually knows more exactly what is wrong than the job does.
        var message = general is not ("" or General) ? general : own != "" ? own : general;
        // Some drivers explain it in their own words.
        if (message == General && driverText.Trim() is { Length: > 0 and <= 200 } text)
            message = $"The printer reports: {text}";
        return new(QueueState.Waiting, message);
    }

    /// <summary>Windows error codes that a person can do something about.</summary>
    public static string Explain(int code) => code switch
    {
        5 => "The program is not allowed to use this printer.",
        8 or 14 => "The printer PC does not have enough free memory.",
        39 or 112 => "The disk of the printer PC is full.",
        53 or 64 or 67 or 1231 => "The printer cannot be reached over the network.",
        1722 or 1717 or 1062 => NoSpooler,
        1795 or 1797 => "The printer driver is missing. Install the printer again in Windows.",
        1801 => "The printer was removed from Windows.",
        1905 => "The printer is being removed from Windows.",
        3012 => "No printers were found in Windows.",
        _ => "",
    };
}
