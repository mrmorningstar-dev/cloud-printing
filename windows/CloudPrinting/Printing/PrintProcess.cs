using System.Runtime.InteropServices;
using System.Text.Json;

namespace CloudPrinting;

/// <summary>
/// `CloudPrinting.exe print request.json`: puts one PDF in the Windows print queue and tells
/// the service about its progress, one line at a time: started, page, done or error.
/// </summary>
internal static unsafe class PrintProcess
{
    public static int Run(string requestFile)
    {
        using var output = new StreamWriter(Console.OpenStandardOutput()) { AutoFlush = true };
        try
        {
            var request = JsonSerializer.Deserialize(File.ReadAllBytes(requestFile), Json.Default.PrintRequest)!;
            Print(request, output);
            output.WriteLine("done");
            return 0;
        }
        catch (PrintException e)
        {
            output.WriteLine($"error {e.Message}");
            return 1;
        }
        catch (Exception e) when (e is DllNotFoundException or IOException or OutOfMemoryException)
        {
            output.WriteLine($"error Printing is not possible on this PC: {e.GetType().Name}.");
            return 1;
        }
    }

    private static void Print(PrintRequest request, StreamWriter output)
    {
        var settings = request.Settings;
        Native.PdfInit();
        var document = Native.PdfOpen(request.File, null);
        if (document == 0) throw new PrintException("The file is damaged or protected with a password.");
        var pages = Layout.SelectPages(settings.PageRange, Native.PdfPageCount(document));

        var landscape = Layout.UseLandscape(settings, SizeOf(document, pages[0]));
        var devMode = MakeDevMode(request.Printer, settings, landscape, out var ownCopies);
        nint dc;
        fixed (byte* mode = devMode)
            dc = Native.CreateDC("WINSPOOL", request.Printer, 0, mode);
        if (dc == 0) throw Failed("Windows cannot open the printer");
        try
        {
            var (dpiX, dpiY) = (Caps(dc, Native.LogPixelsX), Caps(dc, Native.LogPixelsY));
            var paper = new Paper(
                Caps(dc, Native.PhysicalWidth) * 72.0 / dpiX, Caps(dc, Native.PhysicalHeight) * 72.0 / dpiY,
                Caps(dc, Native.PhysicalOffsetX) * 72.0 / dpiX, Caps(dc, Native.PhysicalOffsetY) * 72.0 / dpiY,
                Caps(dc, Native.HorzRes) * 72.0 / dpiX, Caps(dc, Native.VertRes) * 72.0 / dpiY);
            var sides = Layout.PlacePages(settings, pages, page => SizeOf(document, page), paper);
            var order = ownCopies
                ? Layout.RepeatSides(sides.Count, settings.Copies, settings.Collate, settings.Duplex != "none")
                : [.. Enumerable.Range(0, sides.Count)];

            fixed (char* name = request.Document)
            {
                var job = Native.StartDoc(dc, new Native.DocInfo { Size = sizeof(Native.DocInfo), DocName = (nint)name });
                if (job <= 0) throw Failed("Windows did not accept the job");
                output.WriteLine($"started {job}");
            }
            try
            {
                foreach (var side in order)
                {
                    if (Native.StartPage(dc) <= 0) throw Failed("Windows stopped the job");
                    if (side >= 0)
                        foreach (var place in sides[side])
                            Draw(dc, document, place, dpiX / 72.0, dpiY / 72.0);
                    if (Native.EndPage(dc) <= 0) throw Failed("Windows stopped the job");
                    output.WriteLine("page");
                }
                if (Native.EndDoc(dc) <= 0) throw Failed("Windows did not finish the job");
            }
            catch (PrintException)
            {
                Native.AbortDoc(dc);
                throw;
            }
        }
        finally
        {
            Native.DeleteDC(dc);
        }
    }

    private static int Caps(nint dc, int index) => Native.GetDeviceCaps(dc, index);

    private static PageSize SizeOf(nint document, int index)
    {
        var page = LoadPage(document, index);
        var size = new PageSize(Native.PdfPageWidth(page), Native.PdfPageHeight(page));
        Native.PdfClosePage(page);
        // A page without a size would make every later sum useless.
        return size is { Width: > 0, Height: > 0 } ? size : throw new PrintException($"Page {index + 1} has no size.");
    }

    private static nint LoadPage(nint document, int index)
    {
        var page = Native.PdfLoadPage(document, index);
        return page != 0 ? page : throw new PrintException($"Page {index + 1} cannot be read.");
    }

    private static void Draw(nint dc, nint document, Placement place, double unitX, double unitY)
    {
        var page = LoadPage(document, place.Page);
        Native.PdfRenderPage(
            dc, page,
            (int)Math.Round(place.X * unitX), (int)Math.Round(place.Y * unitY),
            (int)Math.Round(place.Width * unitX), (int)Math.Round(place.Height * unitY),
            place.Turned ? 1 : 0,
            Native.PdfAnnotations | Native.PdfPrinting);
        Native.PdfClosePage(page);
    }

    /// <summary>The user's settings in the form that the printer driver understands.</summary>
    /// <param name="ownCopies">The driver cannot make these copies, so the pages must be sent again.</param>
    private static byte[] MakeDevMode(string printer, PrintSettings settings, bool landscape, out bool ownCopies)
    {
        const int copyOut = 2, copyIn = 8;
        if (!Native.OpenPrinter(printer, out var handle, 0)) throw Failed("Windows cannot find the printer");
        try
        {
            var size = Native.DocumentProperties(0, handle, printer, null, null, 0);
            if (size <= 0) throw Failed("The printer driver did not answer");
            var buffer = new byte[size];
            fixed (byte* bytes = buffer)
            {
                if (Native.DocumentProperties(0, handle, printer, bytes, null, copyOut) < 0)
                    throw Failed("The printer driver did not answer");
                ref var mode = ref *(Native.DevMode*)bytes;

                mode.Orientation = (short)(landscape ? 2 : 1);
                mode.Color = (short)(settings.Color ? 2 : 1);
                mode.Duplex = settings.Duplex switch { "long_edge" => 2, "short_edge" => 3, _ => 1 };
                mode.Fields |= Native.DevMode.HasOrientation | Native.DevMode.HasColor | Native.DevMode.HasDuplex;

                // Without a choice the printer keeps its own paper, such as a label or a receipt roll.
                if (settings.PaperSize is not null)
                {
                    mode.PaperSize = (short)(Find(WindowsPrinting.Papers(printer, ""), settings.PaperSize)
                        ?? throw new PrintException($"The printer does not have the paper size {settings.PaperSize}."));
                    mode.Fields |= Native.DevMode.HasPaperSize;
                    mode.Fields &= ~(Native.DevMode.HasPaperLength | Native.DevMode.HasPaperWidth | Native.DevMode.HasPaperName);
                }

                if (settings.Tray is not null)
                {
                    mode.Source = (short)(Find(WindowsPrinting.Trays(printer, ""), settings.Tray)
                        ?? throw new PrintException($"The printer does not have the tray {settings.Tray}."));
                    mode.Fields |= Native.DevMode.HasSource;
                }

                if (settings.Quality != "normal")
                {
                    mode.Quality = (short)(settings.Quality == "high" ? -4 : -1);
                    mode.Fields |= Native.DevMode.HasQuality;
                    mode.Fields &= ~Native.DevMode.HasYResolution;
                }

                var most = Native.DeviceCapabilities(printer, "", Native.Copies, 0, 0);
                var canCollate = Native.DeviceCapabilities(printer, "", Native.Collate, 0, 0) == 1;
                ownCopies = settings.Copies > 1 && (settings.Copies > most || (settings.Collate && !canCollate));
                mode.Copies = (short)(ownCopies ? 1 : settings.Copies);
                mode.Collate = (short)(settings.Collate ? 1 : 0);
                mode.Fields |= Native.DevMode.HasCopies | Native.DevMode.HasCollate;

                // Let the driver check the result and adjust its own part.
                if (Native.DocumentProperties(0, handle, printer, bytes, bytes, copyIn | copyOut) < 0)
                    throw Failed("The printer driver refused the settings");
            }
            return buffer;
        }
        finally
        {
            Native.ClosePrinter(handle);
        }
    }

    private static ushort? Find(List<(ushort Id, string Name)> list, string name)
    {
        foreach (var (id, itsName) in list)
            if (itsName == name)
                return id;
        return null;
    }

    private static PrintException Failed(string what)
    {
        var code = Marshal.GetLastPInvokeError();
        return new(PrinterMessages.Explain(code) is { Length: > 0 } reason ? reason : $"{what} (code {code}).");
    }
}
