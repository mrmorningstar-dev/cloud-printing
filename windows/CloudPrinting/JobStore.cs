using System.Text.Json;

namespace CloudPrinting;

internal enum JobStep
{
    /// <summary>Printing may have begun. After a crash nobody knows, so a person must decide.</summary>
    Starting,

    /// <summary>The whole document is in the Windows print queue.</summary>
    InQueue,

    /// <summary>The result is known, but the server may not have heard it yet.</summary>
    Finished,
}

internal sealed record JobRecord(Guid JobId, string ClaimToken, string Printer)
{
    public JobStep Step { get; init; } = JobStep.Starting;
    public uint WindowsJobId { get; init; }
    public string Document { get; init; } = "";
    public string Result { get; init; } = "";
    public string Message { get; init; } = "";
}

/// <summary>
/// One small file for each job that was started and not yet settled with the server. It is on
/// disk before the printer gets anything, so a crash or power cut never prints a job twice.
/// </summary>
internal sealed class JobStore(DataFolder data)
{
    private string FileOf(Guid job) => Path.Combine(data.Jobs, $"{job}.json");

    public void Save(JobRecord record) => DataFolder.WriteSafely(
        FileOf(record.JobId), JsonSerializer.SerializeToUtf8Bytes(record, Json.Default.JobRecord));

    public void Remove(Guid job) => File.Delete(FileOf(job));

    public IReadOnlyList<JobRecord> ReadAll()
    {
        if (!Directory.Exists(data.Jobs)) return [];
        var records = new List<JobRecord>();
        foreach (var file in Directory.EnumerateFiles(data.Jobs, "*.json"))
        {
            try
            {
                records.Add(JsonSerializer.Deserialize(File.ReadAllBytes(file), Json.Default.JobRecord)!);
            }
            catch (JsonException)
            {
                // Damaged by the disk. The server marks the job as unclear when its time runs out.
                File.Move(file, file + ".damaged", overwrite: true);
            }
        }
        return records;
    }
}
