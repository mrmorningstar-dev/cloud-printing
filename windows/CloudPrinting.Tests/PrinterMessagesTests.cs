namespace CloudPrinting.Tests;

public class PrinterMessagesTests
{
    [Theory]
    [InlineData(0u, 0u, "ready", "")]
    [InlineData(0x400u, 0u, "ready", "")] // printing
    [InlineData(0x1000000u, 0u, "ready", "")] // power save
    [InlineData(0x20000u, 0u, "ready", "Toner or ink is low.")]
    [InlineData(0x80u, 0u, "offline", "The printer is offline.")]
    [InlineData(0u, 0x400u, "offline", "The printer is offline.")]
    [InlineData(0x8u, 0u, "error", "Paper jam.")]
    [InlineData(0x10u, 0u, "error", "Out of paper.")]
    [InlineData(0x40000u, 0u, "error", "Out of toner or ink.")]
    [InlineData(0x400000u, 0u, "error", "A door or cover of the printer is open.")]
    [InlineData(0x800u, 0u, "error", "The output tray is full.")]
    [InlineData(0xAu, 0u, "error", "Paper jam.")] // jam and general error together
    public void Printer(uint status, uint attributes, string expected, string message) =>
        Assert.Equal((expected, message), PrinterMessages.StatusOf(status, attributes));

    [Theory]
    [InlineData(0x10u, "", 0u, "")] // printing normally
    [InlineData(0x40u, "", 0u, "Out of paper.")]
    [InlineData(0x2u, "", 0x8u, "Paper jam.")] // the printer knows more than the job
    [InlineData(0x20u, "", 0x2u, "The printer is offline.")] // here the job knows more
    [InlineData(0x2u, "Fuser too hot", 0u, "The printer reports: Fuser too hot")]
    [InlineData(0x2u, "", 0u, "The printer reports an error.")]
    public void Waiting_job(uint job, string driverText, uint printer, string message) =>
        Assert.Equal(new(QueueState.Waiting, message), PrinterMessages.QueueStatusOf(job, driverText, printer, 0));

    [Fact]
    public void Ended_job()
    {
        Assert.Equal(QueueState.Printed, PrinterMessages.QueueStatusOf(0x80, "", 0, 0).State);
        Assert.Equal(QueueState.Removed, PrinterMessages.QueueStatusOf(0x4, "", 0, 0).State);
    }
}
