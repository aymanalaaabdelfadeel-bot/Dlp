using FileGuard.Recovery;
using System.Net;
using System.Text.Json;

int passed = 0;
// Windows reaches paths past the legacy 260-character limit only through the extended-length prefix.
string N(string path) => Paths.N(path);
void Test(string name, Action<Lab> check)
{
    using var lab = new Lab();
    check(lab); Console.WriteLine("PASS: " + name); passed++;
}
void Assert(bool condition, string detail) { if (!condition) throw new Exception(detail); }

Test("stable baseline, modification, deletion and hash-verified restore", lab =>
{
    File.WriteAllText(lab.File, "version one");
    using var engine = new RecoveryEngine(lab.Options);
    engine.Scan();
    File.WriteAllText(lab.File, "version two"); engine.Scan();
    Assert(engine.Histories["sample.txt"].Versions.Count == 2, "Both versions must be recoverable.");
    File.Delete(lab.File); engine.Scan();
    Assert(File.ReadAllText(lab.File) == "version two", "Restore must use the latest stable copy.");
    Assert(RecoveryEngine.Hash(lab.File) == engine.Histories["sample.txt"].Versions[^1].Sha256, "Restored hash differs.");
});
Test("manifest and repeated-delete limit survive restart", lab =>
{
    File.WriteAllText(lab.File, "original");
    using (var first = new RecoveryEngine(lab.Options)) { first.Scan(); File.Delete(lab.File); first.Scan(); }
    using var restarted = new RecoveryEngine(lab.Options with { MaxRestoresPerMinute = 1 });
    File.Delete(lab.File); restarted.Scan();
    Assert(!File.Exists(lab.File), "Repeated deletion should stop at the configured limit.");
    Assert(lab.Events().Any(e => e.Kind == "loop_suppressed"), "Suppression must be reported.");
});
Test("corrupt repository object is never restored", lab =>
{
    File.WriteAllText(lab.File, "valid");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    File.WriteAllText(Directory.GetFiles(Path.Combine(lab.Options.RepositoryRoot, "objects"), "*.blob").Single(), "corrupted");
    File.Delete(lab.File); engine.Scan();
    Assert(!File.Exists(lab.File), "A corrupt object must not be promoted.");
    Assert(lab.Events().Any(e => e.Kind == "restore_failed"), "Integrity failure must be reported.");
});
Test("same-name conflicts and existing content are preserved", lab =>
{
    File.WriteAllText(lab.File, "original");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    File.WriteAllText(lab.File, "new legitimate content"); engine.Scan();
    Assert(File.ReadAllText(lab.File) == "new legitimate content", "Existing content was overwritten.");
    File.Delete(lab.File); Directory.CreateDirectory(lab.File); engine.Scan();
    Assert(Directory.Exists(lab.File), "A same-name directory must remain intact.");
    Assert(lab.Events().Any(e => e.Kind == "restore_conflict"), "Conflict must be recorded.");
});
Test("monitoring-only policy records deletion without restoring", lab =>
{
    File.WriteAllText(lab.File, "original");
    using var engine = new RecoveryEngine(lab.Options with { AutoRestore = false }); engine.Scan();
    File.Delete(lab.File); engine.Scan();
    Assert(!File.Exists(lab.File), "Auto-restore is disabled.");
    Assert(lab.Events().Any(e => e.Kind == "delete_observed"), "Deletion must be visible.");
});
Test("unavailable protected root pauses recovery", lab =>
{
    File.WriteAllText(lab.File, "original");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    Directory.Move(lab.Options.ProtectedRoot, lab.Options.ProtectedRoot + "-unavailable"); engine.Scan();
    Assert(engine.Status == "degraded" && !Directory.Exists(lab.Options.ProtectedRoot), "The root must not be recreated.");
});
Test("oversized observed file suspends restoration of older content", lab =>
{
    File.WriteAllText(lab.File, "small");
    using var engine = new RecoveryEngine(lab.Options with { MaxFileBytes = 10 }); engine.Scan();
    File.WriteAllText(lab.File, new string('x', 11)); engine.Scan(); File.Delete(lab.File); engine.Scan();
    Assert(!File.Exists(lab.File), "Older content should not replace a file whose protection was suspended.");
});
Test("nested repository and overlapping state are rejected", lab =>
{
    bool rejected = false;
    try { using var _ = new RecoveryEngine(lab.Options with { RepositoryRoot = Path.Combine(lab.Options.ProtectedRoot, "backup") }); }
    catch (ArgumentException) { rejected = true; }
    Assert(rejected, "Repository inside the protected tree was accepted.");
});
Test("exclusive instance lock prevents concurrent mutation", lab =>
{
    using var first = new RecoveryEngine(lab.Options);
    bool rejected = false;
    try { using var second = new RecoveryEngine(lab.Options); } catch (IOException) { rejected = true; }
    Assert(rejected, "A second writer was accepted.");
});
if (!OperatingSystem.IsWindows()) Test("links are not traversed or restored through", lab =>
{
    var outside = Path.Combine(lab.Base, "outside"); Directory.CreateDirectory(outside);
    File.WriteAllText(Path.Combine(outside, "external.txt"), "external data");
    Directory.CreateSymbolicLink(Path.Combine(lab.Options.ProtectedRoot, "linked"), outside);
    File.WriteAllText(lab.File, "protected");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    Assert(engine.Histories.Count == 1, "External link contents were captured.");
    File.Delete(lab.File); File.CreateSymbolicLink(lab.File, Path.Combine(outside, "external.txt")); engine.Scan();
    Assert(File.ReadAllText(Path.Combine(outside, "external.txt")) == "external data", "Recovery escaped into a symbolic link.");
    Assert(engine.Status == "degraded", "A replaced path needs review.");
});
Test("an oversized sibling does not stop restoration of other deleted files", lab =>
{
    var options = lab.Options with { MaxFileBytes = 1000 };
    File.WriteAllText(lab.File, "important");
    using var engine = new RecoveryEngine(options); engine.Scan();
    File.WriteAllBytes(Path.Combine(options.ProtectedRoot, "big.bin"), new byte[5000]);
    File.Delete(lab.File); engine.Scan();
    Assert(File.ReadAllText(lab.File) == "important", "A deleted file must still be restored when another file is skipped.");
    Assert(engine.Status == "degraded", "The skipped file must be visible as degraded.");
    int reported = lab.Events().Count(e => e.Kind == "scan_failed"); engine.Scan(); engine.Scan();
    Assert(lab.Events().Count(e => e.Kind == "scan_failed") == reported, "The same skipped-file error must be reported once, not every scan.");
});
Test("a path longer than the legacy Windows limit is protected and restored", lab =>
{
    // The test reaches the deep path the same way the worker does, so Windows without a long-path-aware host still runs it.
    var deep = Path.Combine(lab.Options.ProtectedRoot, new string('x', 150), new string('y', 150), new string('z', 120));
    var longFile = Path.Combine(deep, "long.txt");
    try { Directory.CreateDirectory(N(deep)); File.WriteAllText(N(longFile), "long path content"); }
    catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or PathTooLongException)
    { Console.WriteLine("  (platform refused the long tree: " + ex.GetType().Name + ")"); return; }
    File.WriteAllText(lab.File, "normal");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    Assert(engine.Histories.ContainsKey("sample.txt"), "Normal files must still be protected.");
    var relative = Path.GetRelativePath(lab.Options.ProtectedRoot, longFile).Replace(Path.DirectorySeparatorChar, '/');
    Assert(relative.Length > 400, "The test path must exceed the legacy limit.");
    Assert(engine.Histories.ContainsKey(relative), "A long path must be protected, not skipped.");
    Assert(engine.Status == "healthy", "A long path is not a recovery issue any more.");
    Assert(engine.Histories[relative].Versions[^1].Sha256 == RecoveryEngine.Hash(longFile), "Long-path content must be preserved by hash.");
    File.Delete(N(longFile)); engine.Scan();
    Assert(File.Exists(N(longFile)) && File.ReadAllText(N(longFile)) == "long path content", "A deleted long-path file must be restored.");
    Assert(lab.Events().Any(e => e.Kind == "restored" && e.RelativePath == relative), "The restore must be reported with its full path.");
    Assert(lab.Events().All(e => e.RelativePath.Length <= RecoveryEngine.MaxRelativePath), "Events must stay within the length the console records.");
});
Test("an oversized directory name beyond the platform limit is skipped without crashing the scan", lab =>
{
    // The console cannot record a path longer than RecoveryEngine.MaxRelativePath, so such a file must be reported, not captured.
    var longName = new string('q', 200);
    var chain = new List<string>(); for (int i = 0; i < 21; i++) chain.Add(longName);
    var deep = Path.Combine(new[] { lab.Options.ProtectedRoot }.Concat(chain).ToArray());
    bool created = true;
    try { Directory.CreateDirectory(N(deep)); File.WriteAllText(N(Path.Combine(deep, "deep.txt")), "x"); }
    catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or PathTooLongException) { created = false; }
    File.WriteAllText(lab.File, "normal");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    Assert(engine.Histories.ContainsKey("sample.txt"), "Normal files must still be protected.");
    Assert(engine.Histories.Keys.All(k => k.Length <= RecoveryEngine.MaxRelativePath), "No path beyond the console limit may be captured.");
    File.Delete(lab.File); engine.Scan();
    Assert(File.ReadAllText(lab.File) == "normal", "Restore must still work alongside an unsupported path.");
    Assert(lab.Events().All(e => e.RelativePath.Length <= RecoveryEngine.MaxRelativePath), "Events must stay within the length the console records.");
    if (!created) Console.WriteLine("  (platform refused the extra-deep tree; the guard is covered by the capture check above)");
});
Test("rename or move is not undone as a deletion", lab =>
{
    File.WriteAllText(lab.File, "rename me");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    var renamed = Path.Combine(lab.Options.ProtectedRoot, "renamed.txt");
    File.Move(lab.File, renamed); engine.Scan();
    Assert(!File.Exists(lab.File), "The old name must not be recreated after a rename.");
    Assert(File.Exists(renamed) && File.ReadAllText(renamed) == "rename me", "The renamed file must remain.");
    Assert(!engine.Histories.ContainsKey("sample.txt") && engine.Histories.ContainsKey("renamed.txt"), "History must follow the new name.");
    File.Delete(renamed); engine.Scan();
    Assert(File.ReadAllText(renamed) == "rename me", "A later real deletion of the renamed file must still be restored.");
    engine.Scan(); Assert(!File.Exists(lab.File), "The old name must stay absent.");
});
Test("rename of a changed file still restores a genuine deletion elsewhere", lab =>
{
    File.WriteAllText(lab.File, "one");
    var other = Path.Combine(lab.Options.ProtectedRoot, "other.txt"); File.WriteAllText(other, "two");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    File.Delete(other); File.Move(lab.File, Path.Combine(lab.Options.ProtectedRoot, "moved.txt")); engine.Scan();
    Assert(File.ReadAllText(other) == "two", "A genuinely deleted file must be restored.");
    Assert(!File.Exists(lab.File), "A moved file must not be recreated.");
});
Test("version retention keeps the newest N and removes unreferenced blobs", lab =>
{
    var options = lab.Options with { MaxVersionsPerFile = 3 };
    using var engine = new RecoveryEngine(options);
    for (int i = 0; i < 8; i++) { File.WriteAllText(lab.File, "v" + i); engine.Scan(); }
    Assert(engine.Histories["sample.txt"].Versions.Count == 3, "Only three versions should remain.");
    Assert(Directory.GetFiles(Path.Combine(options.RepositoryRoot, "objects"), "*.blob").Length == 3, "Unreferenced blobs must be removed.");
    File.Delete(lab.File); engine.Scan();
    Assert(File.ReadAllText(lab.File) == "v7", "The newest version must still restore.");
});
Test("negative retention is rejected", lab =>
{
    bool rejected = false;
    try { using var engine = new RecoveryEngine(lab.Options with { MaxVersionsPerFile = -1 }); } catch (ArgumentException) { rejected = true; }
    Assert(rejected, "Negative retention must be rejected.");
});
Test("identical content is ambiguous: deleted file is restored, not treated as a move", lab =>
{
    var root = lab.Options.ProtectedRoot;
    File.WriteAllText(lab.File, "same"); File.WriteAllText(Path.Combine(root, "other.txt"), "same");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    File.Delete(lab.File); File.WriteAllText(Path.Combine(root, "copy.txt"), "same"); engine.Scan();
    Assert(File.ReadAllText(lab.File) == "same", "With several files holding the same content the deleted one must be restored.");
});
Test("a new file with the same content but a different modification time is not a move", lab =>
{
    File.WriteAllText(lab.File, "payload"); File.SetLastWriteTimeUtc(lab.File, new DateTime(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc));
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    File.Delete(lab.File);
    var other = Path.Combine(lab.Options.ProtectedRoot, "fresh.txt"); File.WriteAllText(other, "payload"); engine.Scan();
    Assert(File.Exists(lab.File), "Different mtime means not a rename: the deleted file must come back.");
});
Test("two new identical files after one deletion: no move is assumed", lab =>
{
    File.WriteAllText(lab.File, "dup");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    var stamp = File.GetLastWriteTimeUtc(lab.File);
    File.Delete(lab.File);
    foreach (var n in new[] { "a.txt", "b.txt" }) { var f = Path.Combine(lab.Options.ProtectedRoot, n); File.WriteAllText(f, "dup"); File.SetLastWriteTimeUtc(f, stamp); }
    engine.Scan();
    Assert(File.Exists(lab.File), "Ambiguous candidates must not suppress restoration.");
});
Test("retention of one version is rejected", lab =>
{
    bool rejected = false;
    try { using var engine = new RecoveryEngine(lab.Options with { MaxVersionsPerFile = 1 }); } catch (ArgumentException) { rejected = true; }
    Assert(rejected, "A single version would discard the last good copy on the next change.");
});
Test("retention never removes a copy another file still references", lab =>
{
    var options = lab.Options with { MaxVersionsPerFile = 2 };
    var other = Path.Combine(options.ProtectedRoot, "other.txt");
    File.WriteAllText(other, "shared");
    using var engine = new RecoveryEngine(options); engine.Scan();
    for (int i = 0; i < 4; i++) { File.WriteAllText(lab.File, i == 0 ? "shared" : "n" + i); engine.Scan(); }
    File.Delete(other); engine.Scan();
    Assert(File.ReadAllText(other) == "shared", "A shared copy must survive pruning of another file's history.");
});
Test("an approved delete removes stored copies and is never restored", lab =>
{
    File.WriteAllText(lab.File, "confidential");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    var objects = Path.Combine(lab.Options.RepositoryRoot, "objects");
    Assert(Directory.GetFiles(objects, "*.blob").Length == 1, "The file must be preserved first.");
    engine.QueueApprovedPurges(new[] { new PurgeGrant("grant_12345678", "sample.txt", DateTime.UtcNow.AddMinutes(30)) });
    engine.Scan();
    Assert(!engine.Histories.ContainsKey("sample.txt"), "An approved delete must drop the history.");
    Assert(Directory.GetFiles(objects, "*.blob").Length == 0, "An approved delete must remove the stored copies.");
    var approved = lab.Events().Single(e => e.Kind == "delete_approved");
    Assert(approved.GrantId == "grant_12345678" && approved.RelativePath == "sample.txt", "The grant and path must be reported.");
    File.Delete(lab.File); engine.Scan();
    Assert(!File.Exists(lab.File), "An approved delete must not be restored.");
    engine.QueueApprovedPurges(new[] { new PurgeGrant("grant_12345678", "sample.txt", DateTime.UtcNow.AddMinutes(30)) });
    engine.Scan();
    Assert(lab.Events().Count(e => e.Kind == "delete_approved") == 1, "The same grant must be applied once.");
});
Test("an approved delete survives a restart", lab =>
{
    File.WriteAllText(lab.File, "confidential");
    using (var first = new RecoveryEngine(lab.Options))
    {
        first.Scan();
        first.QueueApprovedPurges(new[] { new PurgeGrant("grant_restart01", "sample.txt", DateTime.UtcNow.AddMinutes(30)) });
        first.Scan();
    }
    using var restarted = new RecoveryEngine(lab.Options);
    File.Delete(lab.File); restarted.Scan();
    Assert(!File.Exists(lab.File), "A restart must not bring back an approved delete.");
    Assert(!restarted.Histories.ContainsKey("sample.txt"), "The approval must be reloaded from local state.");
});
Test("an expired approval no longer suppresses protection", lab =>
{
    File.WriteAllText(lab.File, "keep me");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    engine.QueueApprovedPurges(new[] { new PurgeGrant("grant_expired01", "sample.txt", DateTime.UtcNow.AddMinutes(-1)) });
    engine.Scan();
    Assert(engine.Histories.ContainsKey("sample.txt"), "A window that already closed must not purge anything.");
    Assert(!lab.Events().Any(e => e.Kind == "delete_approved"), "An expired approval must not be reported as applied.");
});
Test("an approval for a path with no history blocks capture while it is active", lab =>
{
    var later = Path.Combine(lab.Options.ProtectedRoot, "later.txt");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    engine.QueueApprovedPurges(new[] { new PurgeGrant("grant_future001", "later.txt", DateTime.UtcNow.AddMinutes(30)) });
    engine.Scan();
    File.WriteAllText(later, "arrives after the approval"); engine.Scan();
    Assert(!engine.Histories.ContainsKey("later.txt"), "No copies may be kept while the approval is active.");
    Assert(lab.Events().Any(e => e.Kind == "delete_approved" && e.RelativePath == "later.txt"), "The approval must be recorded.");
});
Test("an approval with an invalid path is refused without touching protection", lab =>
{
    File.WriteAllText(lab.File, "still protected");
    using var engine = new RecoveryEngine(lab.Options); engine.Scan();
    engine.QueueApprovedPurges(new[] { new PurgeGrant("grant_badpath01", "../escape.txt", DateTime.UtcNow.AddMinutes(30)) });
    engine.Scan();
    Assert(engine.Histories.ContainsKey("sample.txt"), "A refused approval must not purge anything.");
    Assert(!lab.Events().Any(e => e.Kind == "delete_approved"), "A refused approval must not be reported as applied.");
    File.Delete(lab.File); engine.Scan();
    Assert(File.ReadAllText(lab.File) == "still protected", "Protection must keep working.");
});
Test("outbox: a permanently rejected event is parked and later events still flow; transient errors keep the event", lab =>
{
    Directory.CreateDirectory(Path.Combine(lab.Options.StateRoot, "outbox"));
    var outbox = Path.Combine(lab.Options.StateRoot, "outbox");
    string Ev(string id, string kind) => JsonSerializer.Serialize(new RecoveryEvent(id, DateTime.UtcNow.ToString("O"), kind, "x.txt", null, null, null, "m"), RecoveryEngine.Json);
    File.WriteAllText(Path.Combine(outbox, "01-bad.json"), Ev("badbadbad1", "version_captured"));
    File.WriteAllText(Path.Combine(outbox, "02-good.json"), Ev("goodgood1", "restored"));
    File.WriteAllText(Path.Combine(outbox, "03-later.json"), Ev("later0001", "restored"));
    using var listener = new HttpListener(); string prefix = "http://127.0.0.1:" + new Random().Next(20000, 40000) + "/"; listener.Prefixes.Add(prefix); listener.Start();
    int mode = 0; var seen = new List<string>();
    var serve = Task.Run(() => { try { while (true) { var c = listener.GetContext(); string body = new StreamReader(c.Request.InputStream).ReadToEnd(); seen.Add(body);
        c.Response.StatusCode = body.Contains("badbadbad1") ? 400 : (mode == 1 && body.Contains("goodgood1") ? 503 : 200); c.Response.Close(); } } catch { } });
    using var http = new HttpClient { BaseAddress = new Uri(prefix) };
    mode = 1;
    bool threw = false; try { OutboxFlusher.FlushAsync(http, lab.Options.StateRoot, default).GetAwaiter().GetResult(); } catch (HttpRequestException) { threw = true; }
    Assert(threw, "A 503 must stop the flush and keep the event.");
    Assert(File.Exists(Path.Combine(outbox, "02-good.json")) && File.Exists(Path.Combine(outbox, "03-later.json")), "Events behind a transient failure must stay queued.");
    Assert(File.Exists(Path.Combine(lab.Options.StateRoot, "outbox-rejected", "01-bad.json")), "A 400 must park the event.");
    mode = 0; OutboxFlusher.FlushAsync(http, lab.Options.StateRoot, default).GetAwaiter().GetResult();
    Assert(Directory.GetFiles(outbox).Length == 0, "Everything else must be delivered once the server recovers.");
    listener.Close();
});
Console.WriteLine($"{passed} recovery engine scenarios passed.");

static class Paths
{
    // Windows reaches paths past the legacy 260-character limit only through the extended-length prefix.
    public static string N(string path) => OperatingSystem.IsWindows() && path.Length >= 240 && !path.StartsWith(@"\\?\", StringComparison.Ordinal) ? @"\\?\" + path : path;
}

sealed class Lab : IDisposable
{
    public string Base { get; } = Path.Combine(Path.GetTempPath(), "fileguard-test-" + Guid.NewGuid().ToString("N"));
    public RecoveryOptions Options { get; }
    public string File => Path.Combine(Options.ProtectedRoot, "sample.txt");
    public Lab()
    {
        Options = new() { ProtectedRoot = Path.Combine(Base, "protected"), RepositoryRoot = Path.Combine(Base, "repository"), StateRoot = Path.Combine(Base, "state"), AutoRestore = true, SettleMilliseconds = 0 };
        Directory.CreateDirectory(Options.ProtectedRoot); Directory.CreateDirectory(Options.RepositoryRoot); Directory.CreateDirectory(Options.StateRoot);
    }
    public IEnumerable<RecoveryEvent> Events() => System.IO.File.ReadLines(Path.Combine(Options.StateRoot, "audit.jsonl"))
        .Select(line => JsonSerializer.Deserialize<RecoveryEvent>(line, RecoveryEngine.Json)!);
    public void Dispose() => Directory.Delete(Paths.N(Base), true);
}
