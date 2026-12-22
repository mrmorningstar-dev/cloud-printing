namespace CloudPrinting;

internal static class AppInfo
{
    public const string Name = "Cloud Printing";
    public const string ServiceName = "CloudPrinting";
    public static string Version { get; } = typeof(AppInfo).Assembly.GetName().Version!.ToString(3);
}
