namespace CloudPrinting;

/// <summary>The paper as the printer describes it. Lengths are in points (1/72 inch).</summary>
/// <param name="Left">The margin that the printer cannot print on, left and top.</param>
internal sealed record Paper(double Width, double Height, double Left, double Top, double PrintWidth, double PrintHeight);

internal readonly record struct PageSize(double Width, double Height)
{
    public bool Landscape => Width > Height;
}

/// <summary>One page of the document on a side of paper, measured from the printable corner.</summary>
/// <param name="Turned">Turned a quarter clockwise. Width and height are those after turning.</param>
internal sealed record Placement(int Page, double X, double Y, double Width, double Height, bool Turned);

/// <summary>Works out where each page goes. It does not touch Windows, so tests can cover it.</summary>
internal static class Layout
{
    private const double Gap = 9; // between pages that share a sheet

    /// <summary>The page numbers to print, counted from 0.</summary>
    public static List<int> SelectPages(string? range, int pageCount)
    {
        if (string.IsNullOrEmpty(range)) return [.. Enumerable.Range(0, pageCount)];
        var pages = new List<int>();
        foreach (var part in range.Split(','))
        {
            var ends = part.Split('-');
            var (first, last) = (int.Parse(ends[0]), int.Parse(ends[^1]));
            if (first < 1 || last < first || last > pageCount)
                throw new PrintException($"The file does not have the pages {part}.");
            pages.AddRange(Enumerable.Range(first - 1, last - first + 1));
        }
        return pages;
    }

    /// <summary>Whether the paper is used sideways.</summary>
    public static bool UseLandscape(PrintSettings settings, PageSize firstPage) => settings.Orientation switch
    {
        "portrait" => false,
        "landscape" => true,
        // Two or six upright pages fit best on a sheet that lies sideways.
        _ => settings.PagesPerSheet is 2 or 6 ? !firstPage.Landscape : firstPage.Landscape,
    };

    /// <summary>All sides of paper of one copy.</summary>
    public static List<List<Placement>> PlacePages(
        PrintSettings settings, IReadOnlyList<int> pages, Func<int, PageSize> sizeOf, Paper paper) =>
        [.. pages.Chunk(settings.PagesPerSheet).Select(group => group.Length == 1 && settings.PagesPerSheet == 1
            ? [PlaceAlone(settings, group[0], sizeOf(group[0]), paper)]
            : PlaceTogether(settings, group, sizeOf, paper))];

    private static Placement PlaceAlone(PrintSettings settings, int page, PageSize size, Paper paper)
    {
        var turned = settings.Orientation == "auto" && size.Landscape != paper.Width > paper.Height;
        if (turned) size = new(size.Height, size.Width);
        var fit = Math.Min(paper.PrintWidth / size.Width, paper.PrintHeight / size.Height);
        var scale = settings.Scale switch
        {
            "fit" => fit,
            "actual" => 1,
            "custom" => settings.ScalePercent / 100.0,
            _ => Math.Min(1, fit),
        };
        var (width, height) = (size.Width * scale, size.Height * scale);
        // In the middle of the paper, but moved when that would cut off a page that fits.
        var x = Centre(paper.Width, width, paper.Left, paper.PrintWidth);
        var y = Centre(paper.Height, height, paper.Top, paper.PrintHeight);
        return new(page, x, y, width, height, turned);
    }

    private static double Centre(double paper, double length, double margin, double printable)
    {
        var start = (paper - length) / 2 - margin;
        return length <= printable ? Math.Clamp(start, 0, printable - length) : start;
    }

    private static List<Placement> PlaceTogether(
        PrintSettings settings, int[] group, Func<int, PageSize> sizeOf, Paper paper)
    {
        var landscape = paper.Width > paper.Height;
        var (columns, rows) = settings.PagesPerSheet switch
        {
            2 => landscape ? (2, 1) : (1, 2),
            6 => landscape ? (3, 2) : (2, 3),
            var n => ((int)Math.Sqrt(n), (int)Math.Sqrt(n)),
        };
        var cellWidth = (paper.PrintWidth - Gap * (columns - 1)) / columns;
        var cellHeight = (paper.PrintHeight - Gap * (rows - 1)) / rows;
        // Only a smaller custom scale makes sense here: larger pages would cover each other.
        var percent = settings.Scale == "custom" ? Math.Min(1, settings.ScalePercent / 100.0) : 1;
        return [.. group.Select((page, i) =>
        {
            var size = sizeOf(page);
            var turned = size.Landscape != cellWidth > cellHeight && size.Width != size.Height;
            if (turned) size = new(size.Height, size.Width);
            var scale = Math.Min(cellWidth / size.Width, cellHeight / size.Height) * percent;
            var (width, height) = (size.Width * scale, size.Height * scale);
            return new Placement(
                page,
                i % columns * (cellWidth + Gap) + (cellWidth - width) / 2,
                i / columns * (cellHeight + Gap) + (cellHeight - height) / 2,
                width, height, turned);
        })];
    }

    /// <summary>
    /// The order of the sides when the printer cannot make the copies itself. -1 is an empty
    /// side, so that with duplex every copy starts on a new sheet.
    /// </summary>
    public static List<int> RepeatSides(int sides, int copies, bool collate, bool duplex)
    {
        var sheets = Enumerable.Range(0, sides).Chunk(duplex ? 2 : 1)
            .Select(sheet => duplex && sheet.Length == 1 ? [sheet[0], -1] : sheet).ToList();
        var all = collate
            ? Enumerable.Repeat(sheets, copies).SelectMany(copy => copy)
            : sheets.SelectMany(sheet => Enumerable.Repeat(sheet, copies));
        var order = all.SelectMany(sheet => sheet).ToList();
        if (order[^1] == -1) order.RemoveAt(order.Count - 1);
        return order;
    }
}

/// <summary>The job cannot be printed. The text is shown to the user.</summary>
internal sealed class PrintException(string message) : Exception(message);
