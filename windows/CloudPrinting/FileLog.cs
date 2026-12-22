using System.Globalization;
using Microsoft.Extensions.Logging;

namespace CloudPrinting;

/// <summary>A text log with one file a day, kept for two weeks. It never holds file names.</summary>
internal sealed class FileLog(string folder) : ILoggerProvider
{
    private const int KeepDays = 14;
    private readonly Lock _lock = new();
    private DateOnly _day;

    public ILogger CreateLogger(string category) => new Logger(this, category[(category.LastIndexOf('.') + 1)..]);

    public void Dispose()
    {
    }

    private void Write(string line)
    {
        lock (_lock)
        {
            try
            {
                Directory.CreateDirectory(folder);
                var today = DateOnly.FromDateTime(DateTime.Now);
                if (today != _day)
                {
                    _day = today;
                    foreach (var old in Directory.EnumerateFiles(folder, "log-*.txt"))
                        if (File.GetLastWriteTime(old) < DateTime.Now.AddDays(-KeepDays))
                            File.Delete(old);
                }
                File.AppendAllText(Path.Combine(folder, $"log-{today:yyyy-MM-dd}.txt"), line + Environment.NewLine);
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            {
                // A full disk or a locked log file must not stop the printing.
            }
        }
    }

    private sealed class Logger(FileLog log, string category) : ILogger
    {
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(LogLevel level) => level != LogLevel.None;

        public void Log<TState>(
            LogLevel level, EventId id, TState state, Exception? error, Func<TState, Exception?, string> format)
        {
            var time = DateTime.Now.ToString("HH:mm:ss.fff", CultureInfo.InvariantCulture);
            log.Write($"{time} {level,-11} {category}: {format(state, error)}{(error is null ? "" : $"\n{error}")}");
        }
    }
}
