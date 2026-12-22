using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Extensions.Logging;

namespace CloudPrinting;

/// <summary>Printers and the print queue of this PC.</summary>
internal sealed class WindowsPrinting(DataFolder data, ILogger<WindowsPrinting> log) : IPrinting
{
    /// <summary>Drivers can hang. This long without any progress ends the printing process.</summary>
    private static readonly TimeSpan NoProgress = TimeSpan.FromMinutes(5);

    /// <summary>Names for the usual sizes, equal on all PCs, whatever language the driver uses.</summary>
    private static readonly Dictionary<ushort, string> PaperName = new()
    {
        [1] = "Letter", [3] = "Tabloid", [5] = "Legal", [6] = "Statement", [7] = "Executive", [8] = "A3", [9] = "A4",
        [11] = "A5", [12] = "B4", [13] = "B5", [20] = "Envelope #10", [27] = "Envelope DL", [28] = "Envelope C5",
        [31] = "Envelope C6", [66] = "A2", [70] = "A6",
    };

    /// <summary>
    /// These open a window or do not print. "Microsoft Print to PDF" normally has the port
    /// PORTPROMPT:. With a fixed file as its port it asks nothing, so then it may be used.
    /// </summary>
    private static readonly string[] VirtualPorts = ["PORTPROMPT:", "FILE:", "NUL:", "SHRFAX:", "XPSPORT:"];
    private static readonly string[] VirtualDrivers = ["OneNote", "Microsoft Shared Fax"];

    public unsafe IReadOnlyList<PrinterInfo> ListPrinters()
    {
        const int flags = Native.EnumLocal | Native.EnumConnections;
        var buffer = Array.Empty<byte>();
        while (true)
        {
            fixed (byte* start = buffer)
            {
                if (Native.EnumPrinters(flags, 0, 2, start, buffer.Length, out var needed, out var count))
                {
                    var printers = new List<PrinterInfo>();
                    foreach (var info in new ReadOnlySpan<Native.PrinterInfo2>(start, count))
                        if (Describe(info) is { } printer)
                            printers.Add(printer);
                    return [.. printers.OrderBy(p => p.LocalName, StringComparer.Ordinal)];
                }
                var error = Marshal.GetLastPInvokeError();
                if (error != 122 || needed <= buffer.Length) // 122: the buffer is too small
                    throw new Win32Exception(error, "Windows did not list the printers.");
                buffer = new byte[needed];
            }
        }
    }

    private static PrinterInfo? Describe(in Native.PrinterInfo2 info)
    {
        var name = Marshal.PtrToStringUni(info.PrinterName) ?? "";
        var port = Marshal.PtrToStringUni(info.PortName) ?? "";
        var driver = Marshal.PtrToStringUni(info.DriverName) ?? "";
        if (VirtualPorts.Any(p => port.StartsWith(p, StringComparison.OrdinalIgnoreCase))
            || VirtualDrivers.Any(d => driver.Contains(d, StringComparison.OrdinalIgnoreCase)))
            return null;
        var (status, message) = PrinterMessages.StatusOf(info.Status, info.Attributes);
        return new PrinterInfo(
            name,
            new Capabilities(
                Native.DeviceCapabilities(name, port, Native.ColorDevice, 0, 0) == 1,
                Native.DeviceCapabilities(name, port, Native.Duplex, 0, 0) == 1,
                [.. Papers(name, port).Select(p => p.Name).Distinct().Take(300)],
                [.. Trays(name, port).Select(t => t.Name).Distinct().Take(100)]),
            status, message);
    }

    internal static List<(ushort Id, string Name)> Papers(string printer, string port) =>
        [.. Named(printer, port, Native.Papers, Native.PaperNames, 64)
            .Select(p => (p.Id, PaperName.GetValueOrDefault(p.Id, p.Name)))];

    internal static List<(ushort Id, string Name)> Trays(string printer, string port) =>
        Named(printer, port, Native.Bins, Native.BinNames, 24);

    /// <summary>Two lists from the driver, one with numbers and one with names of a fixed length.</summary>
    private static unsafe List<(ushort Id, string Name)> Named(string printer, string port, ushort ids, ushort names, int length)
    {
        var count = Native.DeviceCapabilities(printer, port, ids, 0, 0);
        if (count <= 0 || Native.DeviceCapabilities(printer, port, names, 0, 0) != count) return [];
        var idBuffer = new ushort[count];
        var nameBuffer = new char[count * length];
        fixed (ushort* id = idBuffer)
        fixed (char* name = nameBuffer)
        {
            if (Native.DeviceCapabilities(printer, port, ids, (nint)id, 0) != count
                || Native.DeviceCapabilities(printer, port, names, (nint)name, 0) != count)
                return [];
        }
        var result = new List<(ushort, string)>();
        for (var i = 0; i < count; i++)
        {
            var text = new string(nameBuffer, i * length, length).Split('\0')[0].Trim();
            if (text != "") result.Add((idBuffer[i], text.Length > 50 ? text[..50] : text));
        }
        return result;
    }

    public unsafe QueueStatus GetQueueStatus(string printer, uint windowsJobId, string document)
    {
        if (!Native.OpenPrinter(printer, out var handle, 0))
            return Marshal.GetLastPInvokeError() == 1801 // the printer was removed from Windows, with its queue
                ? new(QueueState.Removed)
                : new(QueueState.Waiting, PrinterMessages.NoSpooler);
        try
        {
            Native.GetJob(handle, windowsJobId, 1, null, 0, out var needed);
            if (needed == 0)
                return Marshal.GetLastPInvokeError() is 87 or 0 // no such job
                    ? new(QueueState.Gone)
                    : new(QueueState.Waiting, PrinterMessages.NoSpooler);
            var buffer = new byte[needed + 1024];
            uint status;
            string text;
            fixed (byte* start = buffer)
            {
                if (!Native.GetJob(handle, windowsJobId, 1, start, buffer.Length, out _))
                    return new(QueueState.Waiting);
                ref var job = ref *(Native.JobInfo1*)start;
                // Windows uses numbers again after a restart. Another document is not our job.
                if (Marshal.PtrToStringUni(job.Document) != document) return new(QueueState.Gone);
                status = job.Status;
                text = Marshal.PtrToStringUni(job.StatusText) ?? "";
            }
            var (printerStatus, attributes) = ReadStatus(handle);
            return PrinterMessages.QueueStatusOf(status, text, printerStatus, attributes);
        }
        finally
        {
            Native.ClosePrinter(handle);
        }
    }

    private static unsafe (uint Status, uint Attributes) ReadStatus(nint printer)
    {
        Native.GetPrinter(printer, 2, null, 0, out var needed);
        if (needed == 0) return (0, 0);
        var buffer = new byte[needed + 1024];
        fixed (byte* start = buffer)
        {
            if (!Native.GetPrinter(printer, 2, start, buffer.Length, out _)) return (0, 0);
            ref var info = ref *(Native.PrinterInfo2*)start;
            return (info.Status, info.Attributes);
        }
    }

    public void Cancel(string printer, uint windowsJobId, string document)
    {
        const int delete = 5;
        // Never touch a job of another program that got the same number.
        if (GetQueueStatus(printer, windowsJobId, document).State != QueueState.Waiting) return;
        if (!Native.OpenPrinter(printer, out var handle, 0)) return;
        if (!Native.SetJob(handle, windowsJobId, 0, 0, delete))
            log.LogWarning("Windows did not remove job {Id} (code {Code})", windowsJobId, Marshal.GetLastPInvokeError());
        Native.ClosePrinter(handle);
    }

    /// <summary>
    /// Printing runs in a separate process, because printer drivers and damaged files can
    /// crash or hang, and that must not stop the service.
    /// </summary>
    public async Task<PrintResult> PrintAsync(PrintRequest request, CancellationToken stop)
    {
        var file = Path.Combine(data.Work, $"{Guid.NewGuid()}.json");
        DataFolder.WriteSafely(file, JsonSerializer.SerializeToUtf8Bytes(request, Json.Default.PrintRequest));
        var (jobId, pagesSent) = (0u, false);
        try
        {
            using var process = Process.Start(new ProcessStartInfo(Environment.ProcessPath!, ["print", file])
            {
                RedirectStandardOutput = true,
                UseShellExecute = false,
                CreateNoWindow = true,
            })!;
            try
            {
                while (true)
                {
                    var line = await process.StandardOutput.ReadLineAsync(stop).AsTask().WaitAsync(NoProgress, stop);
                    var (word, rest) = line?.Split(' ', 2) switch
                    {
                        [var a, var b] => (a, b),
                        [var a] => (a, ""),
                        _ => ("", ""),
                    };
                    switch (word)
                    {
                        case "started":
                            jobId = uint.Parse(rest, CultureInfo.InvariantCulture);
                            break;
                        case "page":
                            pagesSent = true;
                            break;
                        case "done":
                            return new(jobId);
                        case "error":
                            return new(jobId, rest, pagesSent);
                        case "" when line is null:
                            log.LogError("The printing process ended without a result");
                            return new(jobId, "Printing stopped unexpectedly.", pagesSent);
                    }
                }
            }
            catch (TimeoutException)
            {
                log.LogError("The printing process made no progress and was ended");
                return new(jobId, "The printer driver stopped responding.", pagesSent);
            }
            finally
            {
                // After "done" the process ends by itself.
                using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
                try
                {
                    await process.WaitForExitAsync(limit.Token);
                }
                catch (OperationCanceledException)
                {
                    process.Kill(entireProcessTree: true);
                }
            }
        }
        finally
        {
            File.Delete(file);
        }
    }
}

internal static class Flags
{
    public static bool HasAny(this uint value, uint flags) => (value & flags) != 0;
}
