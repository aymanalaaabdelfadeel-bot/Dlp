using System.Security.Cryptography;
using System.Net.Http.Json;
using System.Text.Json;

namespace FileGuard.Recovery;

public sealed record RecoveryOptions
{
    public required string ProtectedRoot { get; init; }
    public required string RepositoryRoot { get; init; }
    public required string StateRoot { get; init; }
    public bool AutoRestore { get; init; }
    public int ScanSeconds { get; init; } = 2;
    public int SettleMilliseconds { get; init; } = 500;
    public long MaxFileBytes { get; init; } = 100 * 1024 * 1024;
    public int MaxRestoresPerMinute { get; init; } = 3;
    /// <summary>0 keeps every version (default, previous behaviour). A positive value keeps only the newest N versions per file and removes blobs nothing references.</summary>
    public int MaxVersionsPerFile { get; init; }
    /// <summary>0 keeps copies without a disposal date, which is the default and what a record folder needs. A positive value expires copies older than N days, never the newest copy of a file.</summary>
    public int RetentionDays { get; init; }
    /// <summary>Folders under the protected root that are never captured. The verification folder is here by default: a restored test copy is not evidence and must not become history.</summary>
    public string[]? ExcludedFolders { get; init; } = ["FileGuard-Verification"];
    /// <summary>Optional allowlist of file extensions to capture, for example [".docx", ".xlsx"]. Empty captures every type.</summary>
    public string[]? IncludeExtensions { get; init; }
    /// <summary>File extensions never captured, whatever the allowlist says. Video by default on a managed install.</summary>
    public string[]? ExcludeExtensions { get; init; }
    public string? ServerUrl { get; init; }
    public string? EnrollmentToken { get; init; }
    public string Hostname { get; init; } = Environment.MachineName;
    public bool AllowInsecureLoopback { get; init; }
    /// <summary>Encrypted copy of the repository somewhere else. Absent or disabled means no copy runs.</summary>
    public OffsiteOptions? Offsite { get; init; }
}

public sealed record FileVersion(string Id, string Sha256, long Bytes, DateTime ModifiedUtc, DateTime CapturedUtc);
public sealed class FileHistory
{
    public List<FileVersion> Versions { get; set; } = [];
    public List<DateTime> Restores { get; set; } = [];
    public bool MissingReported { get; set; }
    public string? ProtectionSuspended { get; set; }
}
public sealed record RecoveryEvent(string EventId, string Ts, string Kind, string RelativePath,
    string? VersionId, string? Sha256, long? Bytes, string Message, string? GrantId = null,
    double? Entropy = null);

/// <summary>A file left out by configuration (size limit or extension allowlist), not by a fault. Policy skips are
/// counted and summarised; they never make the agent report degraded and never emit one event per file.</summary>
internal sealed class PolicySkipException : Exception
{
    public PolicySkipException(string kind) : base(kind) { Kind = kind; }
    public string Kind { get; }
}

/// <summary>A console-approved delete for one path. The console never deletes files; the agent stops protecting this one.</summary>
public sealed record PurgeGrant(string Id, string Path, DateTime ExpiresUtc);

/// <summary>A restore a person asked for on the console, to be performed here and nowhere else.</summary>
public sealed record RestoreRequest(string Id, string RelativePath, string Destination);

/// <summary>What became of one request, reported back to the console that queued it.</summary>
public sealed record RestoreOutcome(string Id, string Status, string Message);

/// <summary>What survives a restart: the requests already applied, and the results not yet reported.</summary>
public sealed record RestoreJournal(List<string> Applied, List<RestoreOutcome> Results);

/// <summary>Lab content recovery. Never claims pre-delete blocking or complete NTFS metadata recovery.</summary>
public sealed class RecoveryEngine : IDisposable
{
    public static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web) { WriteIndented = true };
    /// <summary>The longest relative path the console can record. Longer paths are skipped and reported, never captured silently.</summary>
    public const int MaxRelativePath = 4000;
    private readonly RecoveryOptions options;
    private readonly string root, repository, state, manifest;
    private readonly FileStream instanceLock;
    private readonly Dictionary<string, FileHistory> histories;
    public IReadOnlyDictionary<string, FileHistory> Histories => histories;
    private readonly Dictionary<string, string> skipped = new(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);
    private HashSet<string> extensions;
    private HashSet<string> excludedFolders;
    private int retentionDays;
    private HashSet<string> excluded;
    private readonly Dictionary<string, string> policySkips = new(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);
    private readonly Dictionary<string, int> policyNew = new(StringComparer.Ordinal);
    private readonly Dictionary<string, DateTime> policySummaryAt = new(StringComparer.Ordinal);
    /// <summary>A policy summary is written at most this often per kind, so a busy share cannot flood the console.</summary>
    public const int PolicySummaryMinutes = 15;
    private bool dirty;
    private readonly List<FileVersion> pruned = [];
    private readonly string purgesPath;
    private readonly Dictionary<string, PurgeGrant> purges = new(StringComparer.Ordinal);
    private readonly object purgeLock = new();
    private readonly List<PurgeGrant> incomingPurges = [];
    private readonly object restoreLock = new();
    private readonly List<RestoreRequest> incomingRestores = [];
    private readonly HashSet<string> appliedRestores = new(StringComparer.Ordinal);
    // Insertion order of the applied requests, so the journal can be trimmed without losing the newest.
    private readonly List<string> appliedOrder = [];
    private readonly string restoresPath;
    private readonly Dictionary<string, RestoreOutcome> restoreResults = new(StringComparer.Ordinal);
    private bool purgesDirty;
    public string Status { get; private set; } = "starting";
    /// <summary>Last off-site copy result, shown beside the agent status so a failing copy is never invisible.</summary>
    private string? offsiteNote;
    public void NoteOffsite(string? note) => offsiteNote = note;
    public string StatusMessage { get; private set; } = "Waiting for the first complete scan.";
    private static StringComparison Comparison => OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;

    /// <summary>Windows only reaches paths beyond the legacy 260-character limit through the extended-length prefix.</summary>
    internal static string Native(string path) => OperatingSystem.IsWindows() && path.Length >= 240 && !path.StartsWith(@"\\?\", StringComparison.Ordinal)
        ? @"\\?\" + path : path;
    internal static string Plain(string path) => path.StartsWith(@"\\?\", StringComparison.Ordinal) ? path[4..] : path;

    public RecoveryEngine(RecoveryOptions options)
    {
        this.options = options;
        if (options.ScanSeconds < 1 || options.SettleMilliseconds < 0 || options.MaxFileBytes < 1 || options.MaxRestoresPerMinute < 1 || options.MaxVersionsPerFile is < 0 or 1)
            throw new ArgumentException("Invalid recovery limits.");
        extensions = NormalizeExtensions(options.IncludeExtensions);
        excludedFolders = NormalizeFolders(options.ExcludedFolders);
        retentionDays = options.RetentionDays < 0 ? 0 : options.RetentionDays;
        excluded = NormalizeExtensions(options.ExcludeExtensions);
        root = Normalize(options.ProtectedRoot); repository = Normalize(options.RepositoryRoot); state = Normalize(options.StateRoot);
        if (root == Path.GetPathRoot(root) || Within(root, repository) || Within(repository, root) || Within(root, state) || Within(state, root)
            || Within(state, repository) || Within(repository, state))
            throw new ArgumentException("Use three separate directories; never protect a volume root or put state/backups inside protected data.");
        foreach (string dir in new[] { root, repository, state })
        {
            RejectLinks(dir);
            if (!Directory.Exists(Native(dir))) throw new DirectoryNotFoundException("Prepare the lab directories explicitly before starting the agent: " + dir);
        }
        instanceLock = new(Native(Path.Combine(state, "instance.lock")), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        manifest = Path.Combine(state, "manifest.json");
        purgesPath = Path.Combine(state, "purges.json");
        restoresPath = Path.Combine(state, "restores.json");
        try
        {
            if (File.Exists(Native(restoresPath)))
            {
                // A restart used to forget which requests it had already applied, so a request the
                // console re-sent was run again: the destination existed by then and a successful
                // restore was reported as a failure. The applied ids and the unreported results are
                // reloaded here instead.
                var journal = JsonSerializer.Deserialize<RestoreJournal>(File.ReadAllText(Native(restoresPath)), Json);
                foreach (var id in journal?.Applied ?? [])
                {
                    if (string.IsNullOrWhiteSpace(id) || !appliedRestores.Add(id)) continue;
                    appliedOrder.Add(id);
                }
                foreach (var result in journal?.Results ?? [])
                    if (!string.IsNullOrWhiteSpace(result.Id)) restoreResults[result.Id] = result;
            }
            if (File.Exists(Native(purgesPath)))
            {
                foreach (var grant in JsonSerializer.Deserialize<List<PurgeGrant>>(File.ReadAllText(Native(purgesPath)), Json) ?? [])
                {
                    if (grant.ExpiresUtc <= DateTime.UtcNow) continue;
                    try { SafePath(grant.Path); purges[grant.Id] = grant; }
                    catch (Exception ex) when (ex is InvalidDataException or ArgumentException) { }
                }
            }
            var loaded = File.Exists(Native(manifest))
                ? JsonSerializer.Deserialize<Dictionary<string, FileHistory>>(File.ReadAllText(Native(manifest)), Json) ?? throw new InvalidDataException("Empty recovery manifest")
                : new Dictionary<string, FileHistory>();
            histories = new(loaded, OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);
            foreach (var entry in histories)
            {
                SafePath(entry.Key);
                if (entry.Value.Versions.Count == 0 || entry.Value.Versions.Any(v => !ValidHash(v.Sha256))) throw new InvalidDataException("Invalid recovery manifest");
            }
            Directory.CreateDirectory(Native(Path.Combine(repository, "objects")));
            Directory.CreateDirectory(Native(Path.Combine(state, "outbox")));
            RejectLinks(Path.Combine(repository, "objects")); RejectLinks(Path.Combine(state, "outbox"));
        }
        catch { instanceLock.Dispose(); throw; }
    }

    private static HashSet<string> NormalizeExtensions(string[]? values)
    {
        var set = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string? raw in values ?? [])
        {
            string value = (raw ?? "").Trim();
            if (value.Length == 0) continue;
            if (value is "*" or ".*") throw new ArgumentException("List the extensions explicitly: an empty includeExtensions already captures every type.");
            if (!value.StartsWith('.')) value = "." + value;
            if (value.Length < 2 || value.Any(c => char.IsWhiteSpace(c) || c is '/' or '\\' or ':'))
                throw new ArgumentException("Invalid extension in includeExtensions: " + raw);
            set.Add(value.ToLowerInvariant());
        }
        return set;
    }

    /// <summary>Folder names that are never captured, compared by whole path segment.</summary>
    private static HashSet<string> NormalizeFolders(IReadOnlyCollection<string>? folders)
    {
        var set = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        if (folders is null) return set;
        foreach (var raw in folders)
        {
            var value = (raw ?? "").Trim().Replace('\\', '/').Trim('/');
            if (value.Length == 0) continue;
            if (value.Contains("..", StringComparison.Ordinal)) throw new ArgumentException("Excluded folders stay below the protected root: " + raw);
            set.Add(value);
        }
        return set;
    }

    private bool FolderExcluded(string relative)
    {
        if (excludedFolders.Count == 0) return false;
        var segments = relative.Split('/');
        for (int length = 1; length < segments.Length; length++)
        {
            // Either the whole relative path is listed ("records/Verification") or the folder name is
            // ("Verification"), which applies wherever it appears below the protected root.
            if (excludedFolders.Contains(string.Join('/', segments.Take(length)))) return true;
            if (excludedFolders.Contains(segments[length - 1])) return true;
        }
        return false;
    }

    /// <summary>The period in force, in days. 0 means copies are kept without a disposal date.</summary>
    public int RetentionDays => retentionDays;

    /// <summary>Adopt the console's retention policy on the next prune. 0 means keep copies without a disposal date.</summary>
    public void ApplyRetention(int days)
    {
        retentionDays = days < 0 ? 0 : days;
    }

    private bool ExtensionAllowed(string relative, out string policyKind)
    {
        // Both sets are swapped whole by ApplySettings and never mutated in place.
        var allowed = extensions;
        var blocked = excluded;
        string extension = Path.GetExtension(relative);
        policyKind = "extension";
        if (blocked.Count > 0 && blocked.Contains(extension)) { policyKind = "excluded"; return false; }
        return allowed.Count == 0 || allowed.Contains(extension);
    }

    /// <summary>Configuration version last accepted from the console. 0 means the local profile only.</summary>
    public long ConfigVersion { get; private set; }

    /// <summary>Adopt the console's file-type allowlist without a restart. A bad list is refused and the
    /// current policy stays in force; already-captured history is never discarded by a policy change.</summary>
    public bool TryApplySettings(IReadOnlyCollection<string>? include, IReadOnlyCollection<string>? exclude, long version, out string? error)
    {
        HashSet<string> nextInclude, nextExclude;
        try
        {
            nextInclude = NormalizeExtensions(include?.ToArray());
            nextExclude = NormalizeExtensions(exclude?.ToArray());
        }
        catch (ArgumentException ex) { error = ex.Message; return false; }
        extensions = nextInclude;
        excluded = nextExclude;
        ConfigVersion = version;
        error = null;
        return true;
    }

    private static string Normalize(string path)
    {
        if (!Path.IsPathFullyQualified(path)) throw new ArgumentException("Recovery directories must use absolute paths.");
        return Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
    }
    private static bool Within(string parent, string path) => path.Equals(parent, Comparison) || path.StartsWith(parent + Path.DirectorySeparatorChar, Comparison);
    public static bool ValidHash(string value) => value.Length == 64 && value.All(Uri.IsHexDigit);
    private static void RejectLinks(string path)
    {
        for (string? current = path; current is not null; current = Path.GetDirectoryName(current))
        {
            try
            {
                if ((File.GetAttributes(Native(current)) & FileAttributes.ReparsePoint) != 0) throw new IOException("Symbolic links/reparse points are outside the recovery scope: " + current);
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
    }
    private string SafePath(string relative)
    {
        if (relative.Length > MaxRelativePath || Path.IsPathRooted(relative) || relative.Split('/', '\\').Any(p => p is ".." or "." or "") || relative.Contains(':'))
            throw new InvalidDataException("Invalid relative recovery path.");
        var path = Path.GetFullPath(Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar)));
        if (!Within(root, path) || path.Equals(root, Comparison)) throw new InvalidDataException("Recovery path escapes its configured root.");
        RejectLinks(path);
        return path;
    }
    private string Blob(FileVersion version)
    {
        if (!ValidHash(version.Sha256)) throw new InvalidDataException("Invalid object hash");
        string path = Path.Combine(repository, "objects", version.Sha256.ToLowerInvariant() + ".blob");
        RejectLinks(path);
        return path;
    }
    private static bool Excluded(string relative) => relative.Split('/', '\\').Any(p => p.StartsWith(".fileguard-", StringComparison.Ordinal))
        || new[] { ".tmp", ".temp", ".db", ".db-wal", ".db-shm", ".mdf", ".ldf" }.Any(ext => relative.EndsWith(ext, StringComparison.OrdinalIgnoreCase));

    public static void AtomicJson<T>(string path, T value)
    {
        RejectLinks(path);
        var temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var output = new FileStream(Native(temp), FileMode.CreateNew, FileAccess.Write, FileShare.None))
            { JsonSerializer.Serialize(output, value, Json); output.Flush(true); }
            File.Move(Native(temp), Native(path), true);
        }
        finally { if (File.Exists(Native(temp))) File.Delete(Native(temp)); }
    }
    // The whole manifest is written at most once per scan instead of once per captured file: a first scan of a large
    // share stays linear. A crash can only lose version records from the scan in progress, never a manifest entry
    // whose copy was already removed, because copies are pruned after this save.
    private void Persist()
    {
        if (!dirty) return;
        AtomicJson(manifest, histories);
        dirty = false;
    }
    private void Emit(string kind, string relative, FileVersion? version, string message, string? grantId = null,
        double? entropy = null)
    {
        var item = new RecoveryEvent(Guid.NewGuid().ToString("N"), DateTime.UtcNow.ToString("O"), kind, relative,
            version?.Id, version?.Sha256, version?.Bytes, message, grantId, entropy);
        var outbox = Path.Combine(state, "outbox"); RejectLinks(outbox);
        AtomicJson(Path.Combine(outbox, item.EventId + ".json"), item);
        var audit = Path.Combine(state, "audit.jsonl"); RejectLinks(audit);
        using var log = new FileStream(Native(audit), FileMode.Append, FileAccess.Write, FileShare.Read);
        log.Write(System.Text.Encoding.UTF8.GetBytes(JsonSerializer.Serialize(item) + "\n")); log.Flush(true);
        Console.WriteLine($"{item.Ts} {kind}: {relative} — {message}");
    }

    /// <summary>A self-service restore arrives on the same heartbeat and is applied on the scan thread only.</summary>
    public void QueueRestoreRequests(IEnumerable<RestoreRequest> requests)
    {
        lock (restoreLock) incomingRestores.AddRange(requests);
    }

    /// <summary>Results for the console. Drained once per heartbeat, so each one is reported once.</summary>
    public List<RestoreOutcome> DrainRestoreResults()
    {
        List<RestoreOutcome> drained;
        lock (restoreLock)
        {
            drained = restoreResults.Values.OrderBy(r => r.Id, StringComparer.Ordinal).ToList();
            restoreResults.Clear();
        }
        if (drained.Count > 0) PersistRestores();
        return drained;
    }

    private void ApplyQueuedRestores()
    {
        List<RestoreRequest> batch;
        lock (restoreLock)
        {
            if (incomingRestores.Count == 0) return;
            batch = [.. incomingRestores]; incomingRestores.Clear();
        }
        foreach (var request in batch)
        {
            // A request resent on the next heartbeat before this one reported back is applied once.
            if (string.IsNullOrWhiteSpace(request.Id) || !appliedRestores.Add(request.Id)) continue;
            appliedOrder.Add(request.Id);
            var outcome = RestoreOne(request);
            lock (restoreLock) restoreResults[request.Id] = outcome;
            PersistRestores();
        }
    }

    /// <summary>Copy the newest stored version to the path the console named. Never over an existing file.</summary>
    private RestoreOutcome RestoreOne(RestoreRequest request)
    {
        try
        {
            string relative = request.RelativePath.Replace('\\', '/').Trim().Trim('/');
            string target = request.Destination.Replace('\\', '/').Trim().Trim('/');
            if (!histories.TryGetValue(relative, out var history) || history.Versions.Count == 0)
                return new RestoreOutcome(request.Id, "failed", "This server holds no stored version of that file.");
            if (target.Length == 0)
                return new RestoreOutcome(request.Id, "failed", "The request named no destination.");
            var version = history.Versions[^1];
            var source = Blob(version);
            var destination = SafePath(target);
            if (File.Exists(Native(destination)) || Directory.Exists(Native(destination)))
                return new RestoreOutcome(request.Id, "failed", "The destination already exists; nothing was overwritten.");
            if (!File.Exists(Native(source)) || Hash(source) != version.Sha256)
                return new RestoreOutcome(request.Id, "failed", "The stored copy is missing or its SHA-256 is invalid.");
            var folder = Path.GetDirectoryName(destination)!;
            Directory.CreateDirectory(Native(folder));
            var temp = Path.Combine(folder, ".fileguard-restore-" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                RejectLinks(temp);
                using (var input = new FileStream(Native(source), FileMode.Open, FileAccess.Read, FileShare.Read))
                using (var output = new FileStream(Native(temp), FileMode.CreateNew, FileAccess.Write, FileShare.None))
                { input.CopyTo(output); output.Flush(true); }
                if (Hash(temp) != version.Sha256) return new RestoreOutcome(request.Id, "failed", "The restore copy failed its integrity check.");
                File.SetLastWriteTimeUtc(Native(temp), version.ModifiedUtc);
                try { File.Move(Native(temp), Native(destination), false); }
                catch (IOException) { return new RestoreOutcome(request.Id, "failed", "A same-name file appeared during the restore; nothing was overwritten."); }
                if (Hash(destination) != version.Sha256) return new RestoreOutcome(request.Id, "failed", "The restored file could not be verified.");
                Emit("restored", target, version, "Self-service restore of " + relative + ", verified by SHA-256. Post-delete recovery, not prevention.");
                return new RestoreOutcome(request.Id, "done", "Restored to " + target + " and verified.");
            }
            finally { if (File.Exists(Native(temp))) File.Delete(Native(temp)); }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException or ArgumentException)
        {
            return new RestoreOutcome(request.Id, "failed", "The restore did not run: " + e.Message);
        }
    }

    /// <summary>Console-approved deletes arrive on the agent heartbeat; they are applied on the scan thread only.</summary>
    public void QueueApprovedPurges(IEnumerable<PurgeGrant> grants)
    {
        lock (purgeLock) incomingPurges.AddRange(grants);
    }

    private void ApplyQueuedPurges()
    {
        List<PurgeGrant> batch;
        lock (purgeLock)
        {
            if (incomingPurges.Count == 0) return;
            batch = [.. incomingPurges]; incomingPurges.Clear();
        }
        foreach (var grant in batch)
        {
            if (string.IsNullOrWhiteSpace(grant.Id) || purges.ContainsKey(grant.Id)) continue; // applied once
            if (grant.ExpiresUtc <= DateTime.UtcNow) continue; // the approval window has passed: protection stays as it was
            string relative;
            try { relative = grant.Path.Replace('\\', '/').Trim(); SafePath(relative); }
            catch (Exception ex) when (ex is InvalidDataException or ArgumentException)
            { Emit("scan_failed", "", null, "Approved delete ignored: the grant path is not valid for this agent."); continue; }
            if (histories.Remove(relative, out var history)) pruned.AddRange(history.Versions);
            dirty = true; // the manifest must be rewritten without this entry before its copies are deleted
            purges[grant.Id] = grant with { Path = relative };
            purgesDirty = true;
            Emit("delete_approved", relative, null, "Approved delete: stored copies removed and this file will not be restored. Grant " + grant.Id + ".", grant.Id);
        }
    }

    private HashSet<string> ActivePurgePaths()
    {
        foreach (var key in purges.Where(p => p.Value.ExpiresUtc <= DateTime.UtcNow).Select(p => p.Key).ToArray())
        { purges.Remove(key); purgesDirty = true; }
        var paths = new HashSet<string>(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);
        foreach (var grant in purges.Values) paths.Add(grant.Path);
        return paths;
    }

    private void PersistPurges()
    {
        if (!purgesDirty) return;
        AtomicJson(purgesPath, purges.Values.OrderBy(p => p.Id, StringComparer.Ordinal).ToList());
    }

    /// <summary>Applied request ids and unreported results, so a restart neither replays nor loses one.</summary>
    private void PersistRestores()
    {
        List<string> applied; List<RestoreOutcome> results;
        lock (restoreLock) results = restoreResults.Values.ToList();
        applied = appliedOrder.Count > 1000 ? appliedOrder[^1000..] : [.. appliedOrder];
        try { AtomicJson(restoresPath, new RestoreJournal(applied, results)); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            // The next heartbeat or scan writes it again; the in-memory record still applies.
        }
        purgesDirty = false;
    }

    public void Scan()
    {
        try
        {
            foreach (var directory in new[] { root, repository, state })
            {
                RejectLinks(directory);
                if (!Directory.Exists(Native(directory))) throw new IOException("A configured directory is unavailable; recovery is paused.");
            }
            ApplyQueuedPurges();
            ApplyQueuedRestores();
            var suppressed = ActivePurgePaths();
            // A complete traversal is required before any absent file can be called deleted.
            var knownBefore = new HashSet<string>(histories.Keys, histories.Comparer);
            var found = new HashSet<string>(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);
            var pending = new Stack<string>(); pending.Push(root);
            while (pending.TryPop(out var directory))
            {
                foreach (var path in Directory.EnumerateFileSystemEntries(Native(directory)))
                {
                    var attributes = File.GetAttributes(Native(path));
                    if ((attributes & FileAttributes.ReparsePoint) != 0) continue;
                    if ((attributes & FileAttributes.Directory) != 0) { pending.Push(Plain(path)); continue; }
                    var relative = Path.GetRelativePath(root, Plain(path)).Replace(Path.DirectorySeparatorChar, '/');
                    if (Excluded(relative)) continue;
                    if (FolderExcluded(relative)) continue; // the verification folder: a test copy is not history
                    if (suppressed.Contains(relative)) continue; // an approved delete: no new copies, no restore
                    found.Add(relative);
                    if (!ExtensionAllowed(relative, out string policyKind)) { RecordPolicySkip(relative, policyKind); continue; }
                    try { Capture(relative); skipped.Remove(relative); }
                    catch (PolicySkipException policy) { RecordPolicySkip(relative, policy.Kind); }
                    catch (FileNotFoundException) { found.Remove(relative); } // vanished mid-scan: the next scan decides if it was deleted
                    catch (DirectoryNotFoundException) { found.Remove(relative); }
                    catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException)
                    {
                        // One unreadable, locked, oversized or unsupported-path file must not stop protection of the rest.
                        string reason = ex.GetType().Name + ": " + ex.Message;
                        if (!skipped.TryGetValue(relative, out var previous) || previous != reason)
                        {
                            skipped[relative] = reason;
                            // The path is only sent when the console can record it (<= 4000 characters); otherwise it is shortened inside the message.
                            string shown = relative.Length <= MaxRelativePath && !relative.Contains(':') && !relative.Split('/').Any(p => p is "" or "." or "..") ? relative : "";
                            string detail = shown.Length == 0 ? " [" + (relative.Length > 150 ? relative[..150] + "..." : relative) + "]" : "";
                            string text = ("File skipped, protection of other files continues: " + reason + detail);
                            Emit("scan_failed", shown, null, text.Length > 900 ? text[..900] : text);
                        }
                    }
                }
            }
            // A file that disappeared while an identical-content file appeared in the same scan is a rename/move, not a deletion.
            // Ambiguity rule: only an unambiguous pair counts. Exactly one new file may carry that content, no other tracked file may
            // share it, and the modification time must match (renames keep it). Anything else is restored, which can leave a duplicate but never loses a file.
            var appeared = new Dictionary<string, string>();
            var ambiguous = new HashSet<string>();
            foreach (var added in histories.Keys.Where(k => !knownBefore.Contains(k) && found.Contains(k)))
            {
                string h = histories[added].Versions[^1].Sha256;
                if (!appeared.TryAdd(h, added)) ambiguous.Add(h);
            }
            // Latest-version content is counted once per scan, so a share with many deletions stays linear instead of quadratic.
            var holders = new Dictionary<string, int>();
            foreach (var history in histories.Values)
            {
                string h = history.Versions[^1].Sha256;
                holders[h] = holders.GetValueOrDefault(h) + 1;
            }
            foreach (var item in histories.ToArray())
            {
                if (found.Contains(item.Key)) { item.Value.MissingReported = false; continue; }
                if (knownBefore.Contains(item.Key) && item.Value.ProtectionSuspended is null
                    && appeared.TryGetValue(item.Value.Versions[^1].Sha256, out var movedTo)
                    && !ambiguous.Contains(item.Value.Versions[^1].Sha256) && holders.GetValueOrDefault(item.Value.Versions[^1].Sha256) == 2
                    && histories[movedTo].Versions[^1].ModifiedUtc == item.Value.Versions[^1].ModifiedUtc)
                {
                    appeared.Remove(item.Value.Versions[^1].Sha256);
                    holders[item.Value.Versions[^1].Sha256] = 1; // the new name is the only holder left after the merge
                    histories[movedTo].Versions.InsertRange(0, item.Value.Versions); // keep the older versions under the new name
                    histories.Remove(item.Key);
                    Emit("delete_observed", item.Key, item.Value.Versions[^1], "Renamed or moved to " + movedTo + "; nothing was restored.");
                    continue;
                }
                if (item.Value.ProtectionSuspended is not null)
                {
                    if (!item.Value.MissingReported) Emit("restore_failed", item.Key, item.Value.Versions[^1], item.Value.ProtectionSuspended);
                    item.Value.MissingReported = true; continue;
                }
                if (options.AutoRestore) Restore(item.Key, item.Value);
                else if (!item.Value.MissingReported)
                { Emit("delete_observed", item.Key, item.Value.Versions[^1], "Automatic restore is disabled by the local policy."); item.Value.MissingReported = true; }
            }
            Persist();
            EmitPolicySummaries();
            foreach (var gone in policySkips.Keys.Where(k => !found.Contains(k)).ToArray()) policySkips.Remove(gone);
            // Copies pruned from the manifest are only removed once the manifest that no longer lists them is on disk.
            DeleteUnreferenced(pruned);
            pruned.Clear();
            PersistPurges();
            foreach (var gone in skipped.Keys.Where(k => !found.Contains(k)).ToArray()) skipped.Remove(gone);
            // A size limit or an extension allowlist is configuration, not a fault: it never degrades the agent.
            Status = skipped.Count > 0 || histories.Values.Any(h => h.ProtectionSuspended is not null || h.MissingReported) ? "degraded" : "healthy";
            StatusMessage = $"{histories.Count} versioned files. Auto-restore: {options.AutoRestore}. Skipped files: {skipped.Count}. "
                + $"Left out by your settings (size limit or excluded type): {policySkips.Count}. Approved deletes active: {purges.Count}. Local lab policy; review recovery issues."
                + (offsiteNote is null ? "" : " Off-site copy: " + offsiteNote);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or CryptographicException)
        {
            Status = "degraded"; StatusMessage = ex.Message;
            try { Persist(); } catch (Exception save) when (save is IOException or UnauthorizedAccessException or JsonException) { /* the next scan retries */ }
            Emit("scan_failed", "", null, "Recovery paused: " + ex.Message);
        }
    }

    private void RecordPolicySkip(string relative, string kind)
    {
        skipped.Remove(relative);
        if (policySkips.TryGetValue(relative, out string? known) && known == kind) return;
        policySkips[relative] = kind;
        policyNew[kind] = policyNew.GetValueOrDefault(kind) + 1;
    }

    private void EmitPolicySummaries()
    {
        foreach (string kind in policyNew.Keys.ToArray())
        {
            if (policyNew[kind] == 0) continue;
            bool first = !policySummaryAt.TryGetValue(kind, out DateTime last);
            if (!first && DateTime.UtcNow - last < TimeSpan.FromMinutes(PolicySummaryMinutes)) continue;
            int total = policySkips.Values.Count(v => v == kind);
            int fresh = policyNew[kind];
            policySummaryAt[kind] = DateTime.UtcNow;
            policyNew[kind] = 0;
            string limit = options.MaxFileBytes >= 1024 * 1024
                ? $"{options.MaxFileBytes / (1024 * 1024)} MB"
                : $"{options.MaxFileBytes} bytes";
            string what = kind switch
            {
                "size" => $"{total} files are larger than the {limit} size limit",
                "excluded" => $"{total} files are of an excluded file type",
                _ => $"{total} files are outside the configured extension allowlist",
            };
            Emit("scan_failed", "", null, $"Policy, not a fault: {what}, so they are not protected ({fresh} new since the last summary). "
                + "Raise maxFileBytes, change includeExtensions or excludeExtensions, or point protectedRoot at the folders that need protection.");
        }
    }

    private void Capture(string relative)
    {
        string path = SafePath(relative);
        var before = new FileInfo(Native(path));
        long length = before.Length; var modified = before.LastWriteTimeUtc;
        if (length > options.MaxFileBytes)
        {
            // An oversized current file must not be replaced with an older version after deletion.
            if (histories.TryGetValue(relative, out var previous))
            { previous.ProtectionSuspended = "The last observed file exceeded the size limit; automatic restoration of an older copy is paused."; dirty = true; }
            throw new PolicySkipException("size");
        }
        if (DateTime.UtcNow - modified < TimeSpan.FromMilliseconds(options.SettleMilliseconds)) return;
        var temp = Path.Combine(repository, "objects", ".fileguard-" + Guid.NewGuid().ToString("N") + ".tmp"); RejectLinks(temp);
        try
        {
            using (var input = new FileStream(Native(path), FileMode.Open, FileAccess.Read, FileShare.Read))
            using (var output = new FileStream(Native(temp), FileMode.CreateNew, FileAccess.Write, FileShare.None))
            { input.CopyTo(output); output.Flush(true); }
            var after = new FileInfo(Native(path));
            if (after.Length != length || after.LastWriteTimeUtc != modified) return;
            string hash = Hash(temp);
            // Measure before the temp file is moved into the repository: after the move it is gone.
            double entropy = Entropy(temp);
            if (histories.TryGetValue(relative, out var history) && history.Versions[^1].Sha256 == hash)
            { history.ProtectionSuspended = null; return; }
            var version = new FileVersion(Guid.NewGuid().ToString("N"), hash, length, modified, DateTime.UtcNow);
            var destination = Blob(version);
            if (File.Exists(Native(destination))) { if (Hash(destination) != hash) throw new InvalidDataException("Repository object integrity failure"); }
            else File.Move(Native(temp), Native(destination), false);
            history ??= new(); history.ProtectionSuspended = null; history.Versions.Add(version); histories[relative] = history;
            pruned.AddRange(Prune(history, relative)); dirty = true;
            // Encryption turns content random, and the bytes are already here: measuring them costs one
            // pass over a small sample and gives the console a second, independent signal.
            Emit("version_captured", relative, version, "Stable content preserved and SHA-256 verified.",
                entropy: entropy);
        }
        finally { if (File.Exists(Native(temp))) File.Delete(Native(temp)); }
    }

    private List<FileVersion> Prune(FileHistory history, string relative)
    {
        var removed = new List<FileVersion>();
        if (options.MaxVersionsPerFile > 0 && history.Versions.Count > options.MaxVersionsPerFile)
        {
            int drop = history.Versions.Count - options.MaxVersionsPerFile;
            removed.AddRange(history.Versions.Take(drop));
            history.Versions.RemoveRange(0, drop);
        }
        // A policy period expires old copies, and never the last one: a file with no copy left is a
        // file FileGuard cannot bring back, which is worse than a copy kept past its period.
        if (retentionDays > 0 && history.Versions.Count > 1)
        {
            var cutoff = DateTime.UtcNow.AddDays(-retentionDays);
            var expired = history.Versions.Where(v => v.CapturedUtc < cutoff).ToList();
            if (expired.Count >= history.Versions.Count) expired = expired.Take(history.Versions.Count - 1).ToList();
            if (expired.Count > 0)
            {
                removed.AddRange(expired);
                history.Versions.RemoveAll(expired.Contains);
            }
        }
        return removed;
    }

    // Runs only after the manifest that no longer lists these versions has been saved, so a crash can never leave a manifest pointing at a deleted copy.
    private void DeleteUnreferenced(List<FileVersion> removed)
    {
        if (removed.Count == 0) return;
        var inUse = new HashSet<string>(histories.Values.SelectMany(h => h.Versions).Select(v => v.Sha256.ToLowerInvariant()));
        foreach (var version in removed.Where(v => !inUse.Contains(v.Sha256.ToLowerInvariant())))
        {
            try { var blob = Blob(version); if (File.Exists(Native(blob))) File.Delete(Native(blob)); }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { /* a leftover copy is harmless */ }
        }
    }

    private void Restore(string relative, FileHistory history)
    {
        var version = history.Versions[^1];
        var destination = SafePath(relative);
        if (File.Exists(Native(destination)) || Directory.Exists(Native(destination)))
        {
            if (!history.MissingReported) Emit("restore_conflict", relative, version, "The destination exists; it was not overwritten.");
            history.MissingReported = true; return;
        }
        if (!Directory.Exists(Native(Path.GetDirectoryName(destination)!)))
        {
            if (!history.MissingReported) Emit("restore_failed", relative, version, "The parent directory is missing. Directory recovery needs administrator review.");
            history.MissingReported = true; return;
        }
        history.Restores.RemoveAll(t => t < DateTime.UtcNow.AddMinutes(-1));
        if (history.Restores.Count >= options.MaxRestoresPerMinute)
        {
            if (!history.MissingReported) Emit("loop_suppressed", relative, version, "Repeated deletion exceeded the per-file restore limit. Review the incident.");
            history.MissingReported = true; return;
        }
        string source = Blob(version);
        if (!File.Exists(Native(source)) || Hash(source) != version.Sha256)
        {
            if (!history.MissingReported) Emit("restore_failed", relative, version, "The protected version is missing or its SHA-256 is invalid.");
            history.MissingReported = true; return;
        }
        var temp = Path.Combine(Path.GetDirectoryName(destination)!, ".fileguard-restore-" + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            RejectLinks(temp);
            using (var input = new FileStream(Native(source), FileMode.Open, FileAccess.Read, FileShare.Read))
            using (var output = new FileStream(Native(temp), FileMode.CreateNew, FileAccess.Write, FileShare.None))
            { input.CopyTo(output); output.Flush(true); }
            if (Hash(temp) != version.Sha256) throw new IOException("Restore copy failed integrity verification");
            // Recheck path ancestors immediately before the atomic, no-overwrite promotion.
            SafePath(relative); File.SetLastWriteTimeUtc(Native(temp), version.ModifiedUtc);
            try { File.Move(Native(temp), Native(destination), false); }
            catch (IOException) when (File.Exists(Native(destination)) || Directory.Exists(Native(destination)))
            { Emit("restore_conflict", relative, version, "A same-name destination appeared during recovery; it was not overwritten."); return; }
            if (Hash(destination) != version.Sha256) throw new IOException("Restored content could not be verified");
            history.Restores.Add(DateTime.UtcNow); history.MissingReported = false; dirty = true;
            Emit("restored", relative, version, "Deleted content restored and verified. This was post-delete recovery, not prevention.");
        }
        finally { if (File.Exists(Native(temp))) File.Delete(Native(temp)); }
    }
    /// <summary>Shannon entropy of the first <paramref name="sampleBytes"/> bytes, 0-8 bits per byte.
    /// A sample, not the whole file: encryption is visible in the first few kilobytes, and a 25 TB share
    /// cannot afford a full read per capture.</summary>
    public static double Entropy(string path, int sampleBytes = 4096)
    {
        var buffer = new byte[sampleBytes];
        int read;
        using (var input = new FileStream(Native(path), FileMode.Open, FileAccess.Read, FileShare.Read))
            read = input.Read(buffer, 0, buffer.Length);
        if (read <= 0) return 0;
        var counts = new int[256];
        for (int index = 0; index < read; index++) counts[buffer[index]]++;
        double entropy = 0;
        for (int value = 0; value < 256; value++)
        {
            if (counts[value] == 0) continue;
            double p = (double)counts[value] / read;
            entropy -= p * Math.Log2(p);
        }
        return Math.Round(entropy, 3);
    }

    public static string Hash(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));

    public static string Hash(string path)
    {
        RejectLinks(path);
        using var input = new FileStream(Native(path), FileMode.Open, FileAccess.Read, FileShare.Read);
        return Convert.ToHexStringLower(SHA256.HashData(input));
    }
    public void Dispose() => instanceLock.Dispose();
}

/// <summary>Sends queued recovery events oldest first. A permanently rejected event is parked so it cannot block the rest.</summary>
public static class OutboxFlusher
{
    /// <summary>The console accepts at most 100 events per request. Sending them one at a time capped delivery at
    /// one event per heartbeat interval, so a first scan of a large share took hours to report.</summary>
    public const int MaxBatchSize = 100;

    /// <summary>Delivers one batch and returns how many events left the outbox.</summary>
    public static async Task<int> FlushAsync(HttpClient http, string stateRoot, CancellationToken cancel)
    {
        var batch = Directory.EnumerateFiles(RecoveryEngine.Native(Path.Combine(stateRoot, "outbox")), "*.json")
            .Order().Take(MaxBatchSize).ToArray();
        if (batch.Length == 0) return 0;
        var items = new List<(string Path, RecoveryEvent Event)>(batch.Length);
        foreach (var path in batch)
        {
            var item = JsonSerializer.Deserialize<RecoveryEvent>(File.ReadAllText(RecoveryEngine.Native(path)), RecoveryEngine.Json)
                ?? throw new InvalidDataException("Empty queued recovery event");
            items.Add((path, item));
        }
        if (items.Count > 1)
        {
            using var result = await http.PostAsJsonAsync("api/agent/recovery-events",
                new { events = items.Select(i => i.Event).ToArray() }, cancel);
            int code = (int)result.StatusCode;
            if (!IsPermanentRejection(code))
            {
                result.EnsureSuccessStatusCode();
                foreach (var item in items) File.Delete(RecoveryEngine.Native(item.Path));
                return items.Count;
            }
            // The console rejects a batch as a whole, so retry one by one to park only the offending event.
        }
        foreach (var item in items) await DeliverOne(http, stateRoot, item.Path, item.Event, cancel);
        return items.Count;
    }

    private static bool IsPermanentRejection(int code) => code is >= 400 and < 500 && code is not (401 or 403 or 408 or 429);

    private static async Task DeliverOne(HttpClient http, string stateRoot, string path, RecoveryEvent item, CancellationToken cancel)
    {
        using var result = await http.PostAsJsonAsync("api/agent/recovery-events", new { events = new[] { item } }, cancel);
        if (IsPermanentRejection((int)result.StatusCode))
        {
            var rejected = Path.Combine(stateRoot, "outbox-rejected"); Directory.CreateDirectory(RecoveryEngine.Native(rejected));
            File.Move(RecoveryEngine.Native(path), RecoveryEngine.Native(Path.Combine(rejected, Path.GetFileName(path))), true);
            return;
        }
        result.EnsureSuccessStatusCode();
        File.Delete(RecoveryEngine.Native(path)); // Only acknowledged events leave the outbox. Server deduplicates event IDs.
    }
}
