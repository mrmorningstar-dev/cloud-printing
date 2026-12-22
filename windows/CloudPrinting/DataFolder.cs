using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace CloudPrinting;

/// <summary>
/// The program's private files. The installer lets only Windows, administrators and the
/// service open this folder.
/// </summary>
internal sealed class DataFolder(string path)
{
    public string Root { get; } = path;
    public string Logs => Path.Combine(Root, "logs");
    public string Work => Path.Combine(Root, "work");
    public string Jobs => Path.Combine(Root, "jobs");
    private string SettingsFile => Path.Combine(Root, "settings.json");
    private string SecretFile => Path.Combine(Root, "secret.bin");

    public static DataFolder Default => new(
        Environment.GetEnvironmentVariable("CLOUD_PRINTING_DATA")
        ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
            "CloudPrinting"));

    public Settings? ReadSettings() => File.Exists(SettingsFile)
        ? JsonSerializer.Deserialize(File.ReadAllText(SettingsFile), Json.Default.Settings)
        : null;

    public void WriteSettings(Settings settings) =>
        WriteSafely(SettingsFile, JsonSerializer.SerializeToUtf8Bytes(settings, Json.Default.Settings));

    /// <summary>The permanent secret of this PC, or null when it is not paired.</summary>
    public string? ReadSecret()
    {
        if (!File.Exists(SecretFile)) return null;
        var bytes = File.ReadAllBytes(SecretFile);
        if (OperatingSystem.IsWindows())
            bytes = ProtectedData.Unprotect(bytes, null, DataProtectionScope.LocalMachine);
        return Encoding.UTF8.GetString(bytes);
    }

    public void WriteSecret(string secret)
    {
        var bytes = Encoding.UTF8.GetBytes(secret);
        // Machine scope, because an administrator saves it and the service account reads it.
        if (OperatingSystem.IsWindows())
            bytes = ProtectedData.Protect(bytes, null, DataProtectionScope.LocalMachine);
        WriteSafely(SecretFile, bytes);
    }

    /// <summary>Write so that a power cut leaves either the old file or the new one, whole.</summary>
    public static void WriteSafely(string path, byte[] content)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temporary = path + ".new";
        using (var file = new FileStream(temporary, FileMode.Create, FileAccess.Write))
        {
            file.Write(content);
            file.Flush(flushToDisk: true);
        }
        File.Move(temporary, path, overwrite: true);
    }
}

internal sealed record Settings(string Server);
