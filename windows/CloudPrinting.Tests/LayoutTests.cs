namespace CloudPrinting.Tests;

public class LayoutTests
{
    // A4 with margins of 12 points that the printer cannot use.
    private static readonly Paper A4 = new(595, 842, 12, 12, 571, 818);
    private static readonly Paper A4Sideways = new(842, 595, 12, 12, 818, 571);

    private static Placement Alone(PrintSettings settings, PageSize page, Paper paper) =>
        Layout.PlacePages(settings, [0], _ => page, paper).Single().Single();

    [Theory]
    [InlineData(null, "0,1,2,3,4")]
    [InlineData("2", "1")]
    [InlineData("1-3,5", "0,1,2,4")]
    public void Selects_pages(string? range, string expected) =>
        Assert.Equal(expected, string.Join(",", Layout.SelectPages(range, 5)));

    [Theory]
    [InlineData("4-6")]
    [InlineData("0")]
    public void Refuses_pages_that_do_not_exist(string range) =>
        Assert.Throws<PrintException>(() => Layout.SelectPages(range, 5));

    [Theory]
    [InlineData("shrink", 100, 571)] // a full A4 page has to become a little smaller
    [InlineData("fit", 100, 571)]
    [InlineData("actual", 100, 595)]
    [InlineData("custom", 50, 297.5)]
    [InlineData("custom", 200, 1190)]
    public void Scales_a_full_page(string scale, int percent, double width) =>
        Assert.Equal(width, Alone(new(Scale: scale, ScalePercent: percent), new(595, 842), A4).Width, 0.5);

    [Theory]
    [InlineData("shrink", 200)] // a small page keeps its size
    [InlineData("actual", 200)]
    [InlineData("fit", 571)]
    public void Scales_a_small_page(string scale, double width) =>
        Assert.Equal(width, Alone(new(Scale: scale), new(200, 200), A4).Width, 0.5);

    [Fact]
    public void Puts_the_page_in_the_middle_of_the_paper()
    {
        var place = Alone(new(Scale: "actual"), new(200, 200), A4);
        Assert.Equal((595 - 200) / 2.0 - 12, place.X, 0.01);
        Assert.Equal((842 - 200) / 2.0 - 12, place.Y, 0.01);
    }

    [Theory]
    [InlineData("auto", 1, false, false)]
    [InlineData("auto", 1, true, true)]
    [InlineData("auto", 2, false, true)]
    [InlineData("auto", 4, false, false)]
    [InlineData("portrait", 2, true, false)]
    [InlineData("landscape", 1, false, true)]
    public void Chooses_the_orientation(string orientation, int perSheet, bool landscapePage, bool expected) =>
        Assert.Equal(expected, Layout.UseLandscape(
            new(Orientation: orientation, PagesPerSheet: perSheet),
            landscapePage ? new(842, 595) : new(595, 842)));

    [Fact]
    public void Turns_a_sideways_page_only_when_the_orientation_is_automatic()
    {
        Assert.True(Alone(new(), new(842, 595), A4).Turned);
        Assert.False(Alone(new(Orientation: "portrait"), new(842, 595), A4).Turned);
    }

    [Theory]
    [InlineData(2)]
    [InlineData(4)]
    [InlineData(6)]
    [InlineData(9)]
    [InlineData(16)]
    public void Shares_a_sheet_without_overlap(int perSheet)
    {
        var paper = perSheet is 2 or 6 ? A4Sideways : A4;
        var sides = Layout.PlacePages(
            new(PagesPerSheet: perSheet), [.. Enumerable.Range(0, perSheet + 1)], _ => new(595, 842), paper);

        Assert.Equal([perSheet, 1], sides.Select(s => s.Count));
        foreach (var a in sides[0])
        {
            Assert.False(a.Turned);
            Assert.InRange(a.X, -0.01, paper.PrintWidth - a.Width + 0.01);
            Assert.InRange(a.Y, -0.01, paper.PrintHeight - a.Height + 0.01);
            Assert.DoesNotContain(sides[0], b => b != a
                && a.X < b.X + b.Width && b.X < a.X + a.Width && a.Y < b.Y + b.Height && b.Y < a.Y + a.Height);
        }
    }

    [Theory]
    [InlineData(true, false, "0,1,2,0,1,2")]
    [InlineData(false, false, "0,0,1,1,2,2")]
    [InlineData(true, true, "0,1,2,-1,0,1,2")]
    [InlineData(false, true, "0,1,0,1,2,-1,2")]
    public void Repeats_sides_for_copies(bool collate, bool duplex, string expected) =>
        Assert.Equal(expected, string.Join(",", Layout.RepeatSides(3, 2, collate, duplex)));
}
