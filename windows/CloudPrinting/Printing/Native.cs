using System.Runtime.InteropServices;

namespace CloudPrinting;

/// <summary>The parts of Windows and PDFium that printing needs.</summary>
internal static unsafe partial class Native
{
    public const int EnumLocal = 2, EnumConnections = 4;

    // DeviceCapabilities
    public const ushort Papers = 2, Bins = 6, Duplex = 7, BinNames = 12, PaperNames = 16, Copies = 18,
        Collate = 22, ColorDevice = 32;

    // GetDeviceCaps
    public const int HorzRes = 8, VertRes = 10, LogPixelsX = 88, LogPixelsY = 90, PhysicalWidth = 110,
        PhysicalHeight = 111, PhysicalOffsetX = 112, PhysicalOffsetY = 113;

    [StructLayout(LayoutKind.Sequential)]
    public struct PrinterInfo2
    {
        public nint ServerName, PrinterName, ShareName, PortName, DriverName, Comment, Location, DevMode, SepFile,
            PrintProcessor, Datatype, Parameters, SecurityDescriptor;
        public uint Attributes, Priority, DefaultPriority, StartTime, UntilTime, Status, Jobs, AveragePpm;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct JobInfo1
    {
        public uint JobId;
        public nint PrinterName, MachineName, UserName, Document, Datatype, StatusText;
        public uint Status, Priority, Position, TotalPages, PagesPrinted;
        public fixed ushort Submitted[8];
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct DocInfo
    {
        public int Size;
        public nint DocName, Output, Datatype;
        public uint Type;
    }

    /// <summary>The start of DEVMODEW. The driver's own data follows it.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct DevMode
    {
        public const uint HasOrientation = 0x1, HasPaperSize = 0x2, HasPaperLength = 0x4, HasPaperWidth = 0x8,
            HasScale = 0x10, HasCopies = 0x100, HasSource = 0x200, HasQuality = 0x400, HasColor = 0x800,
            HasDuplex = 0x1000, HasYResolution = 0x2000, HasCollate = 0x8000, HasPaperName = 0x10000;

        public fixed ushort DeviceName[32];
        public ushort SpecVersion, DriverVersion, Size, DriverExtra;
        public uint Fields;
        public short Orientation, PaperSize, PaperLength, PaperWidth, Scale, Copies, Source, Quality, Color, Duplex,
            YResolution, TrueType, Collate;
    }

    [LibraryImport("winspool.drv", EntryPoint = "EnumPrintersW", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool EnumPrinters(
        int flags, nint name, int level, byte* buffer, int size, out int needed, out int count);

    [LibraryImport("winspool.drv", EntryPoint = "OpenPrinterW", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool OpenPrinter(string name, out nint printer, nint defaults);

    [LibraryImport("winspool.drv")]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool ClosePrinter(nint printer);

    [LibraryImport("winspool.drv", EntryPoint = "GetJobW", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool GetJob(nint printer, uint job, int level, byte* buffer, int size, out int needed);

    [LibraryImport("winspool.drv", EntryPoint = "SetJobW", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool SetJob(nint printer, uint job, int level, nint data, int command);

    [LibraryImport("winspool.drv", EntryPoint = "GetPrinterW", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool GetPrinter(nint printer, int level, byte* buffer, int size, out int needed);

    [LibraryImport("winspool.drv", EntryPoint = "DeviceCapabilitiesW", StringMarshalling = StringMarshalling.Utf16)]
    public static partial int DeviceCapabilities(string printer, string port, ushort what, nint output, nint devMode);

    [LibraryImport("winspool.drv", EntryPoint = "DocumentPropertiesW", StringMarshalling = StringMarshalling.Utf16)]
    public static partial int DocumentProperties(
        nint window, nint printer, string name, byte* output, byte* input, int mode);

    [LibraryImport("gdi32.dll", EntryPoint = "CreateDCW", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    public static partial nint CreateDC(string? driver, string device, nint port, byte* devMode);

    [LibraryImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool DeleteDC(nint dc);

    [LibraryImport("gdi32.dll")]
    public static partial int GetDeviceCaps(nint dc, int index);

    [LibraryImport("gdi32.dll", EntryPoint = "StartDocW", SetLastError = true)]
    public static partial int StartDoc(nint dc, in DocInfo info);

    [LibraryImport("gdi32.dll", SetLastError = true)]
    public static partial int EndDoc(nint dc);

    [LibraryImport("gdi32.dll")]
    public static partial int AbortDoc(nint dc);

    [LibraryImport("gdi32.dll", SetLastError = true)]
    public static partial int StartPage(nint dc);

    [LibraryImport("gdi32.dll", SetLastError = true)]
    public static partial int EndPage(nint dc);

    [LibraryImport("pdfium.dll", EntryPoint = "FPDF_InitLibrary")]
    public static partial void PdfInit();

    [LibraryImport("pdfium.dll", EntryPoint = "FPDF_LoadDocument", StringMarshalling = StringMarshalling.Utf8)]
    public static partial nint PdfOpen(string path, string? password);

    [LibraryImport("pdfium.dll", EntryPoint = "FPDF_GetPageCount")]
    public static partial int PdfPageCount(nint document);

    [LibraryImport("pdfium.dll", EntryPoint = "FPDF_LoadPage")]
    public static partial nint PdfLoadPage(nint document, int index);

    [LibraryImport("pdfium.dll", EntryPoint = "FPDF_ClosePage")]
    public static partial void PdfClosePage(nint page);

    [LibraryImport("pdfium.dll", EntryPoint = "FPDF_GetPageWidthF")]
    public static partial float PdfPageWidth(nint page);

    [LibraryImport("pdfium.dll", EntryPoint = "FPDF_GetPageHeightF")]
    public static partial float PdfPageHeight(nint page);

    [LibraryImport("pdfium.dll", EntryPoint = "FPDF_RenderPage")]
    public static partial void PdfRenderPage(
        nint dc, nint page, int x, int y, int width, int height, int rotate, int flags);

    public const int PdfAnnotations = 0x01, PdfPrinting = 0x800;
}
