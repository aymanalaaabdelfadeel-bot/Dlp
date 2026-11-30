using System.Globalization;
using System.Security.Cryptography;
using System.Text.Json;

namespace FileGuard.Recovery;

/// <summary>
/// An encrypted copy of the recovery repository somewhere else: another server, a NAS, a
/// removable drive kept off the file server. The repository is the one thing a ransomware
/// run cannot recreate, so it is also the thing worth keeping out of the building.
///
/// Every object is copied as its own encrypted file, named after its SHA-256. The key never
/// leaves the file server's key file, and there is no unencrypted mode: a copy without a
/// usable key is refused rather than written in the clear.
/// </summary>
public sealed record OffsiteOptions
{
    public bool Enabled { get; init; }
    /// <summary>Where the encrypted copy goes: a local path or a UNC share.</summary>
    public string DestinationRoot { get; init; } = "";
    /// <summary>File holding the AES-256 key, 32 raw bytes or their base64. Kept off the copy itself.</summary>
    public string KeyFile { get; init; } = "";
    /// <summary>How often the copy runs, in minutes. The first run happens on start.</summary>
    public int IntervalMinutes { get; init; } = 60;
    /// <summary>Ceiling on objects copied in one run, so a first run cannot saturate a link.</summary>
    public int MaxFilesPerRun { get; init; } = 2000;
    /// <summary>Re-read and re-hash every copied object instead of trusting the manifest.</summary>
    public bool VerifyEverything { get; init; }
    /// <summary>How old a verification may be before the copy is decrypted and hashed again. Zero verifies every run.</summary>
    public int VerifyHours { get; init; } = 24;
}

public sealed record OffsiteEntry(string Sha256, long Bytes, string CopiedUtc, string VerifiedUtc = "");

public sealed record OffsiteRun(string Outcome, int Copied, int Present, int Failed, long Bytes,
    string Message, string FinishedUtc, int Expected = 0, int Remaining = 0, int Verified = 0,
    string Cursor = "", bool Incomplete = false);

public sealed record OffsiteManifest(List<OffsiteEntry> Entries, OffsiteRun? LastRun);

/// <summary>The off-site copy itself. One object in, one encrypted object out, verified by hash.</summary>
public sealed class OffsiteCopier
{
    private const string Magic = "FGO1";
    private const int KeyBytes = 32, NonceBytes = 12, TagBytes = 16;
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web) { WriteIndented = true };

    private readonly OffsiteOptions options;
    private readonly string source, destination;

    public OffsiteCopier(OffsiteOptions options, string repositoryRoot, IEnumerable<string>? alsoForbidden = null)
    {
        this.options = options;
        source = Path.Combine(Path.GetFullPath(repositoryRoot), "objects");
        if (string.IsNullOrWhiteSpace(options.DestinationRoot)) throw new InvalidDataException("Off-site destination is not set.");
        if (string.IsNullOrWhiteSpace(options.KeyFile)) throw new InvalidDataException("Off-site key file is not set.");
        destination = Path.GetFullPath(options.DestinationRoot);
        // The copy must not land in the repository, in the protected data, or in the agent's own state:
        // a copy inside protected data is captured back into the repository, and a copy inside the
        // repository is wiped with it. A reparse point on the way would do the same thing invisibly.
        foreach (var forbidden in new[] { repositoryRoot }.Concat(alsoForbidden ?? []))
        {
            if (string.IsNullOrWhiteSpace(forbidden)) continue;
            var root = Path.GetFullPath(forbidden).TrimEnd(Path.DirectorySeparatorChar);
            if (destination.Equals(root, PathComparison)
                || destination.StartsWith(root + Path.DirectorySeparatorChar, PathComparison))
                throw new InvalidDataException("The off-site destination cannot be inside " + root + ".");
        }
        RejectReparsePoint(destination);
        if (options.IntervalMinutes < 1 || options.MaxFilesPerRun < 1)
            throw new InvalidDataException("Off-site interval and run ceiling must be at least 1.");
    }

    /// <summary>Refuses a destination that reaches its parent through a junction or symbolic link.</summary>
    private static void RejectReparsePoint(string path)
    {
        for (var current = new DirectoryInfo(path); current is not null; current = current.Parent)
        {
            if (!current.Exists) continue;
            if ((current.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("The off-site destination passes through a link or junction: " + current.FullName);
        }
    }

    private static StringComparison PathComparison => OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;

    /// <summary>A 32-byte key, either raw or base64. Anything else is refused.</summary>
    public static byte[] ReadKey(string path)
    {
        if (!File.Exists(path)) throw new InvalidDataException("Off-site key file is missing; no copy is written without it.");
        var raw = File.ReadAllBytes(path);
        if (raw.Length == KeyBytes) return raw;
        var text = System.Text.Encoding.UTF8.GetString(raw).Trim();
        try
        {
            var decoded = Convert.FromBase64String(text);
            if (decoded.Length == KeyBytes) return decoded;
        }
        catch (FormatException) { }
        throw new InvalidDataException("Off-site key must be 32 raw bytes or their base64.");
    }

    public OffsiteRun Run(DateTime nowUtc)
    {
        var key = ReadKey(options.KeyFile);
        Directory.CreateDirectory(destination);
        var manifestPath = Path.Combine(destination, "manifest.json");
        var manifest = ReadManifest(manifestPath);
        var known = manifest.Entries.ToDictionary(entry => entry.Sha256, entry => entry, StringComparer.OrdinalIgnoreCase);
        int copied = 0, present = 0, failed = 0, verified = 0;
        long bytes = 0;
        bool truncated = false;
        string cursor = "";
        var problems = new List<string>();
        if (!Directory.Exists(source))
            return new OffsiteRun("ok", 0, 0, 0, 0, "Nothing captured yet; the repository has no objects.", nowUtc.ToString("O"));

        foreach (var blob in Directory.EnumerateFiles(source, "*.blob").OrderBy(path => path, StringComparer.Ordinal))
        {
            var hash = Path.GetFileNameWithoutExtension(blob).ToLowerInvariant();
            if (!RecoveryEngine.ValidHash(hash)) { failed++; problems.Add("object with an unusable name"); continue; }
            var target = Path.Combine(destination, hash + ".fgo");
            try
            {
                // A file on disk with the right size is not a verified copy. It is verified when it is
                // decrypted and hashed, and that result is stamped with a time. An entry with no stamp,
                // a changed size, or a stamp older than VerifyHours is verified again; the hash in the
                // manifest alone never marks an object healthy.
                var entry = known.TryGetValue(hash, out var found) ? found : null;
                var onDisk = File.Exists(target) && new FileInfo(target).Length > 0;
                var sizeMatches = entry is not null && onDisk && entry.Bytes == new FileInfo(target).Length;
                var due = options.VerifyEverything || entry is null || !sizeMatches
                    || !DateTime.TryParse(entry.VerifiedUtc, CultureInfo.InvariantCulture,
                        DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out var verifiedAt)
                    || nowUtc - verifiedAt >= TimeSpan.FromHours(Math.Max(0, options.VerifyHours));
                if (sizeMatches && !due) { present++; continue; }
                if (sizeMatches && due)
                {
                    if (DecryptsTo(target, key, hash))
                    {
                        known[hash] = entry! with { VerifiedUtc = nowUtc.ToString("O") };
                        verified++; present++; continue;
                    }
                    // The copy is on disk but no longer decrypts to the object it is named after:
                    // re-copy it from the repository below rather than reporting it as present.
                    problems.Add($"{hash}: the existing copy no longer decrypts to its hash, re-copying");
                }
                if (copied >= options.MaxFilesPerRun)
                {
                    // The run stopped early, so this is not a success: the caller has to see that
                    // objects are still waiting, not a green line that hides them.
                    truncated = true;
                    problems.Add($"run ceiling of {options.MaxFilesPerRun} objects reached");
                    break;
                }
                var plain = File.ReadAllBytes(blob);
                if (!string.Equals(RecoveryEngine.Hash(plain), hash, StringComparison.OrdinalIgnoreCase))
                {
                    failed++; problems.Add($"{hash}: source object does not match its hash, not copied");
                    continue;
                }
                WriteEncrypted(target, plain, key);
                if (!DecryptsTo(target, key, hash))
                {
                    failed++; problems.Add($"{hash}: copy did not verify after writing");
                    continue;
                }
                copied++; bytes += plain.Length;
                known[hash] = new OffsiteEntry(hash, new FileInfo(target).Length, nowUtc.ToString("O"), nowUtc.ToString("O"));
                verified++;
                cursor = hash;
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or CryptographicException)
            {
                failed++; problems.Add($"{hash}: {e.Message}");
            }
        }

        int expected = Directory.EnumerateFiles(source, "*.blob").Count();
        int remaining = Math.Max(0, expected - copied - present - failed);
        int unverified = known.Values.Count(item => string.IsNullOrEmpty(item.VerifiedUtc));
        // Nothing is healthy until it has been decrypted and hashed at least once, and a run that
        // stopped at its ceiling or lost an object is not healthy either.
        var outcome = failed == 0 && !truncated && unverified == 0 ? "ok" : "degraded";
        var coverage = $"{verified} verified this run, {present} already verified, {unverified} never verified";
        var message = outcome == "ok"
            ? $"{copied} copied, {expected} expected, nothing left; {coverage}."
            : $"{copied} copied, {failed} failed, {remaining} still to copy, {coverage}"
              + (truncated ? $"; the run stopped at its {options.MaxFilesPerRun}-object ceiling" : "")
              + $": {string.Join("; ", problems.Take(5))}";
        var run = new OffsiteRun(outcome, copied, present, failed, bytes, message, nowUtc.ToString("O"),
            expected, remaining, verified, cursor, truncated);
        var entries = known.Values.OrderBy(entry => entry.Sha256, StringComparer.Ordinal).ToList();
        WriteManifest(manifestPath, new OffsiteManifest(entries, run));
        return run;
    }

    private static OffsiteManifest ReadManifest(string path)
    {
        if (!File.Exists(path)) return new OffsiteManifest([], null);
        try { return JsonSerializer.Deserialize<OffsiteManifest>(File.ReadAllText(path), Json) ?? new OffsiteManifest([], null); }
        catch (JsonException) { return new OffsiteManifest([], null); }
    }

    private static void WriteManifest(string path, OffsiteManifest manifest)
    {
        var temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        { JsonSerializer.Serialize(output, manifest, Json); output.Flush(true); }
        File.Move(temp, path, true);
    }

    private static void WriteEncrypted(string target, byte[] plain, byte[] key)
    {
        var nonce = RandomNumberGenerator.GetBytes(NonceBytes);
        var cipher = new byte[plain.Length];
        var tag = new byte[TagBytes];
        using (var aes = new AesGcm(key, TagBytes)) aes.Encrypt(nonce, plain, cipher, tag);
        var temp = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                output.Write(System.Text.Encoding.ASCII.GetBytes(Magic));
                output.Write(nonce); output.Write(cipher); output.Write(tag);
                output.Flush(true);
            }
            File.Move(temp, target, true);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }

    /// <summary>True when the copy decrypts under this key and yields the object it is named after.</summary>
    public static bool DecryptsTo(string path, byte[] key, string expectedSha256)
    {
        try
        {
            var raw = File.ReadAllBytes(path);
            if (raw.Length < Magic.Length + NonceBytes + TagBytes) return false;
            if (System.Text.Encoding.ASCII.GetString(raw, 0, Magic.Length) != Magic) return false;
            var nonce = raw.AsSpan(Magic.Length, NonceBytes).ToArray();
            var cipher = raw.AsSpan(Magic.Length + NonceBytes, raw.Length - Magic.Length - NonceBytes - TagBytes).ToArray();
            var tag = raw.AsSpan(raw.Length - TagBytes, TagBytes).ToArray();
            var plain = new byte[cipher.Length];
            using (var aes = new AesGcm(key, TagBytes)) aes.Decrypt(nonce, cipher, tag, plain);
            return string.Equals(RecoveryEngine.Hash(plain), expectedSha256, StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception e) when (e is CryptographicException or IOException) { return false; }
    }
}
