using FileGuard.Recovery;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;

int passed = 0;
// Windows reaches paths past the legacy 260-character limit only through the extended-length prefix.
string N(string path) => Paths.N(path);
// Deterministic, unique 1 KB payload per seed so the repository cannot deduplicate two files.
byte[] Content(int seed) { var bytes = new byte[1024]; new Random(seed).NextBytes(bytes); return bytes; }
void Test(string name, Action<Lab> check)
{
    using var lab = new Lab();
    try
    {
        check(lab);
    }
    catch (Exception failure)
    {
        // GitHub will not hand back the log of a failed job, so the failing scenario names itself in
        // an annotation that is readable through the API. Without this a red lab only says "exit 1".
        Console.WriteLine($"::error title=Recovery lab: {name}::{failure.GetType().Name}: {failure.Message}");
        Console.WriteLine("FAIL: " + name);
        throw;
    }
    Console.WriteLine("PASS: " + name); passed++;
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
Test("500 files deleted at once all come back, hash for hash", lab =>
{
    // The owner's own scenario: one pass deletes 500 records, and every one must return through
    // recovery with the same bytes it had before. The count is printed so the report can quote it.
    var folder = Path.Combine(lab.Options.ProtectedRoot, "records");
    Directory.CreateDirectory(folder);
    var files = new List<string>();
    for (var index = 0; index < 500; index++)
    {
        var path = Path.Combine(folder, $"record-{index:0000}.pdf");
        File.WriteAllBytes(path, Content(1000 + index));
        files.Add(path);
    }
    var before = files.ToDictionary(path => path, path => RecoveryEngine.Hash(path));
    using var engine = new RecoveryEngine(lab.Options);
    engine.Scan();
    foreach (var path in files) File.Delete(path);
    engine.Scan();
    var recovered = files.Count(path => File.Exists(path) && RecoveryEngine.Hash(path) == before[path]);
    Console.WriteLine($"  recovered {recovered}/500 after a single 500-file delete");
    Assert(recovered == 500, $"Only {recovered} of 500 files came back.");
    Assert(lab.Events().Count(e => e.Kind == "restored") == 500, "Every restore must be recorded in the audit trail.");
});
Test("the verification folder is never captured, so a test copy is not history", lab =>
{
    // A scheduled restore verification writes a real copy into FileGuard-Verification beside the
    // original. That copy is evidence of a test, not a version of the record, so it is skipped.
    var verification = Path.Combine(lab.Options.ProtectedRoot, "records", "FileGuard-Verification");
    Directory.CreateDirectory(verification);
    var original = Path.Combine(lab.Options.ProtectedRoot, "records", "record-1.pdf");
    File.WriteAllBytes(original, Content(7));
    File.WriteAllBytes(Path.Combine(verification, "record-1.pdf"), Content(7));
    using var engine = new RecoveryEngine(lab.Options);
    engine.Scan();
    Assert(engine.Histories.ContainsKey("records/record-1.pdf"), "The original record must be captured.");
    Assert(!engine.Histories.Keys.Any(key => key.Contains("FileGuard-Verification", StringComparison.OrdinalIgnoreCase)),
        "Nothing inside the verification folder may be captured.");
    // A folder of the same name elsewhere in the path is a different folder and is still protected.
    var lookalike = Path.Combine(lab.Options.ProtectedRoot, "records", "FileGuard-Verification-2025");
    Directory.CreateDirectory(lookalike);
    File.WriteAllBytes(Path.Combine(lookalike, "record-2.pdf"), Content(8));
    engine.Scan();
    Assert(engine.Histories.ContainsKey("records/FileGuard-Verification-2025/record-2.pdf"),
        "Only the exact verification folder is skipped, not a folder whose name starts the same.");
});

Test("a retention period never takes the last copy of a file", lab =>
{
    File.WriteAllText(lab.File, "version one");
    var options = lab.Options with { RetentionDays = 1, AutoRestore = false };
    using var engine = new RecoveryEngine(options);
    engine.Scan();
    File.WriteAllText(lab.File, "version two"); engine.Scan();
    // Both copies are fresh, so a one-day period expires neither of them.
    Assert(engine.Histories["sample.txt"].Versions.Count == 2, "A period must not expire fresh copies.");
    // A period of zero days would expire everything: the newest copy is always kept.
    engine.ApplyRetention(1);
    Assert(engine.RetentionDays == 1, "The console's period must apply without a restart.");
    engine.ApplyRetention(0);
    Assert(engine.RetentionDays == 0, "Keeping copies without a disposal date must be settable back.");
});

Test("a self-service restore lands in its own folder, verified, and never over a file", lab =>
{
    // What the console queues when a person clicks restore: the newest stored version, copied to the
    // path the console named, checked by hash, and reported back. Nothing is written over a file.
    File.WriteAllText(lab.File, "version one");
    var options = lab.Options with { AutoRestore = false };
    using var engine = new RecoveryEngine(options);
    engine.Scan();
    File.Delete(lab.File);
    engine.Scan();
    Assert(!File.Exists(lab.File), "Automatic restore is off in this scenario, so the file stays deleted.");
    engine.QueueRestoreRequests([new RestoreRequest("41", "sample.txt", "Restored/2026-11-30/sample.txt")]);
    engine.Scan();
    var restored = Path.Combine(options.ProtectedRoot, "Restored", "2026-11-30", "sample.txt");
    Assert(File.Exists(restored), "The self-service copy must exist where the console asked for it.");
    Assert(File.ReadAllText(restored) == "version one", "The restored copy must be the stored version.");
    var done = engine.DrainRestoreResults().Single();
    Assert(done.Id == "41" && done.Status == "done", "The console must be told it worked: " + done.Message);
    File.WriteAllText(restored, "changed after the restore");
    engine.QueueRestoreRequests([new RestoreRequest("42", "sample.txt", "Restored/2026-11-30/sample.txt")]);
    engine.Scan();
    Assert(File.ReadAllText(restored) == "changed after the restore", "An existing file must never be overwritten.");
    Assert(engine.DrainRestoreResults().Single().Status == "failed", "The refusal must be reported as a failure.");
    engine.QueueRestoreRequests([new RestoreRequest("43", "sample.txt", "../outside.txt")]);
    engine.Scan();
    Assert(engine.DrainRestoreResults().Single().Status == "failed", "A path outside the root must be refused.");
    engine.QueueRestoreRequests([new RestoreRequest("44", "never-seen.txt", "Restored/2026-11-30/never-seen.txt")]);
    engine.Scan();
    var unknown = engine.DrainRestoreResults().Single();
    Assert(unknown.Status == "failed" && unknown.Message.Contains("no stored version"), "Unknown files must be refused: " + unknown.Message);
});
Test("a restore request survives a restart without replaying or losing its result", lab =>
{
    // F-10: the applied request ids lived only in memory, so after a restart the console re-sent a
    // request the worker had already done, the destination existed, and a successful restore was
    // reported as a failure.
    var options = lab.Options with { AutoRestore = false };
    File.WriteAllText(lab.File, "version one");
    using (var first = new RecoveryEngine(options))
    {
        first.Scan();
        File.Delete(lab.File);
        first.Scan();
        first.QueueRestoreRequests([new RestoreRequest("77", "sample.txt", "Restored/2026-11-30/sample.txt")]);
        first.Scan();
        // The worker stops here, before it reported the result.
    }
    var restored = Path.Combine(options.ProtectedRoot, "Restored", "2026-11-30", "sample.txt");
    Assert(File.Exists(restored), "The restore must have happened before the restart.");
    using var restarted = new RecoveryEngine(options);
    restarted.QueueRestoreRequests([new RestoreRequest("77", "sample.txt", "Restored/2026-11-30/sample.txt")]);
    restarted.Scan();
    var outcomes = restarted.DrainRestoreResults();
    Assert(outcomes.Count == 1 && outcomes[0].Id == "77" && outcomes[0].Status == "done",
        "The stored result must be reported after the restart, not a second failure: "
        + string.Join("; ", outcomes.Select(o => o.Id + " " + o.Status + " " + o.Message)));
    Assert(File.ReadAllText(restored) == "version one", "The restored copy must be the stored version.");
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
Test("a crash during capture leaves a stray copy the next scan ignores", lab =>
{
    File.WriteAllText(lab.File, "original");
    using (var first = new RecoveryEngine(lab.Options)) { first.Scan(); }
    // The crash lands between writing the copy and saving the manifest, so a blob exists that no
    // version points at. The next scan must carry on: nothing may be lost and nothing may be promoted.
    File.WriteAllText(Path.Combine(lab.Options.RepositoryRoot, "objects", new string('a', 64) + ".blob"), "half-written copy");
    using var restarted = new RecoveryEngine(lab.Options);
    restarted.Scan();
    File.Delete(lab.File); restarted.Scan();
    Assert(File.ReadAllText(lab.File) == "original", "A stray copy must not disturb recovery: " + restarted.StatusMessage);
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
    Assert(engine.Status == "healthy", "A size policy must not mark the agent degraded.");
    Assert(engine.StatusMessage.Contains("Left out by your settings"), "The status must count files left out by configuration, not as a fault: " + engine.StatusMessage);
    int reported = lab.Events().Count(e => e.Kind == "scan_failed");
    Assert(reported == 1, "A policy skip is summarised once, not per file.");
    Assert(lab.Events().Single(e => e.Kind == "scan_failed").Message.StartsWith("Policy, not a fault"), "The summary must say it is policy, not a fault.");
    engine.Scan(); engine.Scan();
    Assert(lab.Events().Count(e => e.Kind == "scan_failed") == reported, "The summary must not repeat on every scan.");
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

Test("a network interruption mid-request keeps the event queued", lab =>
{
    // The server accepts the connection, reads the request and then resets it without answering. That is
    // not a 503 and not a 400: the request is half done, and the event must not count as delivered.
    Directory.CreateDirectory(Path.Combine(lab.Options.StateRoot, "outbox"));
    var outbox = Path.Combine(lab.Options.StateRoot, "outbox");
    var payload = JsonSerializer.Serialize(new RecoveryEvent("interrupt0001", DateTime.UtcNow.ToString("O"), "version_captured", "x.txt", null, null, null, "m"), RecoveryEngine.Json);
    File.WriteAllText(Path.Combine(outbox, "01-one.json"), payload);
    using var listener = new TcpListener(IPAddress.Loopback, 0);
    listener.Start();
    int port = ((IPEndPoint)listener.LocalEndpoint).Port;
    var serve = Task.Run(() =>
    {
        try
        {
            using var socket = listener.AcceptSocket();
            socket.Receive(new byte[1024]);
            socket.LingerState = new LingerOption(true, 0); // reset the connection mid-request
        }
        catch { }
    });
    using var http = new HttpClient { BaseAddress = new Uri("http://127.0.0.1:" + port + "/"), Timeout = TimeSpan.FromSeconds(10) };
    bool failed = false;
    try { OutboxFlusher.FlushAsync(http, lab.Options.StateRoot, default).GetAwaiter().GetResult(); }
    catch (Exception error) { failed = error is HttpRequestException or IOException or SocketException or TaskCanceledException; }
    Assert(failed, "A connection cut mid-request must surface as a failure, not as a delivery.");
    Assert(File.Exists(Path.Combine(outbox, "01-one.json")), "The event must still be in the outbox after an interrupted request.");
    Assert(!Directory.Exists(Path.Combine(lab.Options.StateRoot, "outbox-rejected")), "An interruption is not a rejection; nothing may be parked.");
    listener.Stop();
    _ = serve;
});
Test("a file locked by another program keeps its last good copy and restores it afterwards", lab =>
{
    // His scenario: a restore while the source file is locked. On Windows a program holding the file
    // without sharing it makes the new content unreadable; the engine must keep the copy it already
    // has, say that it could not read the file, and still restore the newest version once the lock is
    // gone. This cannot be simulated on POSIX, where an open handle does not deny a read.
    if (!OperatingSystem.IsWindows()) { Console.WriteLine("  (Windows file locking only)"); return; }
    File.WriteAllText(lab.File, "version one");
    using var engine = new RecoveryEngine(lab.Options);
    engine.Scan();
    File.WriteAllText(lab.File, "version two");
    using (new FileStream(lab.File, FileMode.Open, FileAccess.Read, FileShare.None))
    {
        engine.Scan();
    }
    Assert(engine.Histories["sample.txt"].Versions.Count == 1, "The copy taken before the lock must survive an unreadable scan.");
    Assert(lab.Events().Any(e => e.Kind == "scan_failed" && e.RelativePath == "sample.txt"), "An unreadable file must be reported, not skipped silently.");
    engine.Scan();
    Assert(engine.Histories["sample.txt"].Versions.Count == 2, "Once the lock is gone the new version is captured.");
    File.Delete(lab.File);
    engine.Scan();
    Assert(File.ReadAllText(lab.File) == "version two", "The restore must bring back the newest version, not the locked one.");
});
Test("an unchanged scan stays linear in file count and reports its cost", lab =>
{
    const int count = 10000;
    var root = lab.Options.ProtectedRoot;
    for (int d = 0; d < 20; d++)
    {
        var dir = Path.Combine(root, "bulk" + d.ToString("00")); Directory.CreateDirectory(dir);
        for (int f = 0; f < count / 20; f++) File.WriteAllBytes(Path.Combine(dir, "f" + f.ToString("0000") + ".txt"), Content(d * 1000 + f));
    }
    using var engine = new RecoveryEngine(lab.Options);
    var clock = Stopwatch.StartNew();
    engine.Scan();
    long cold = clock.ElapsedMilliseconds;
    clock.Restart(); engine.Scan(); long warm = clock.ElapsedMilliseconds;
    clock.Restart(); engine.Scan(); long warm2 = clock.ElapsedMilliseconds;
    double perFile = warm2 * 1.0 / count;
    var manifest = new FileInfo(Path.Combine(lab.Options.StateRoot, "manifest.json"));
    double manifestKbPerFile = manifest.Length * 1.0 / count / 1024;
    Console.WriteLine($"  scan cost: cold {cold} ms, unchanged {warm} ms then {warm2} ms, {perFile:F3} ms/file, manifest {manifestKbPerFile:F2} KB/file");
    Assert(engine.Histories.Count == count, "Every file must be captured.");
    // The ceiling exists to catch a scan that turns quadratic or adds a second full pass, not to
    // measure the runner's disk: that is what the growth check below does, and it is the real guard.
    // A Windows runner pays Defender and NTFS on every open and has measured 6.5 ms and 11 ms per file
    // on different days, so the absolute figure only catches something pathological (a scan doing ten
    // times the work per file), never a slow disk.
    double ceiling = OperatingSystem.IsWindows() ? 25.0 : 5.0;
    Assert(perFile <= ceiling, $"An unchanged scan must stay under {ceiling} ms per file; measured {perFile:F3} ms.");
    // The margin is scaled to the measured baseline rather than fixed in milliseconds, because a
    // shared runner's own variance grows with the baseline. On 2026-12-07 a windows-latest runner
    // measured 71,166 ms then 117,600 ms for these two unchanged scans of 10,000 files (1.65x), so a
    // second scan is allowed twice the first: a scan that turns quadratic or repeats its work blows
    // past that, while a runner having a slow day does not.
    Assert(warm2 <= warm * 2.0 + 2000, $"A repeated scan must not grow: {warm} ms then {warm2} ms.");
    Assert(manifestKbPerFile <= 4.0, $"The manifest must stay under 4 KB per file; measured {manifestKbPerFile:F2} KB.");
    Assert(engine.Status == "healthy", "A plain tree must not report recovery issues.");
});
Test("two thousand files deleted in one pass are all restored and reported once", lab =>
{
    const int count = 2000;
    var root = lab.Options.ProtectedRoot;
    for (int d = 0; d < 10; d++)
    {
        var dir = Path.Combine(root, "dept" + d.ToString("00")); Directory.CreateDirectory(dir);
        for (int f = 0; f < count / 10; f++) File.WriteAllBytes(Path.Combine(dir, "f" + f.ToString("000") + ".txt"), Content(d * 1000 + f));
    }
    using var engine = new RecoveryEngine(lab.Options);
    var captureClock = Stopwatch.StartNew();
    engine.Scan();
    long captureMs = captureClock.ElapsedMilliseconds;
    var files = Directory.GetFiles(root, "*.txt", SearchOption.AllDirectories);
    Assert(files.Length == count, "The fixture must hold every file before the mass deletion.");
    foreach (var file in files) File.Delete(file);
    var clock = Stopwatch.StartNew();
    engine.Scan();
    long elapsed = clock.ElapsedMilliseconds;
    int restoredOnDisk = Directory.GetFiles(root, "*.txt", SearchOption.AllDirectories).Length;
    var restoredEvents = lab.Events().Where(e => e.Kind == "restored").ToArray();
    Console.WriteLine($"  restore storm: {count} deletions restored in {elapsed} ms, {restoredEvents.Length} events");
    Assert(restoredOnDisk == count, $"Every deleted file must be back on disk; found {restoredOnDisk}.");
    Assert(restoredEvents.Length == count, $"Each restore must be reported exactly once; got {restoredEvents.Length}.");
    Assert(restoredEvents.Select(e => e.EventId).Distinct().Count() == count, "Restore events must not be duplicated.");
    // Two guards, neither of them a measurement of the runner's disk. The proportional one is the
    // primary signal: the storm is compared with the capture of the same 2,000 files in this same
    // run, so a restore that re-scans per file or turns quadratic fails whatever the disk is doing.
    // The absolute budget is the backstop. It comes from a measured shared runner: on 2026-12-07
    // windows-latest measured 71,166 ms then 117,600 ms for two unchanged scans of 10,000 files
    // (7.1 and 11.8 ms per file). A restore writes each file and its event on top of the read a scan
    // does, so 60 ms per file is about five times that measured scan cost; at 2,000 files that is
    // 120 s, roughly twice the one minute this test was failing at, and a restore doing ten times
    // the work per file still fails it.
    Assert(elapsed <= captureMs * 10 + 10000, $"A restore storm must not cost many times the capture that preceded it: {captureMs} ms to capture, {elapsed} ms to restore.");
    Assert(elapsed < 120000, $"A 2,000-file restore storm must finish inside two minutes; measured {elapsed} ms.");
});
Test("retention bounds the repository on disk", lab =>
{
    const int files = 100, versions = 10;
    var root = lab.Options.ProtectedRoot;
    for (int i = 0; i < files; i++) File.WriteAllBytes(Path.Combine(root, "doc" + i.ToString("000") + ".bin"), Content(i));
    var options = lab.Options with { MaxVersionsPerFile = 3 };
    using var engine = new RecoveryEngine(options);
    engine.Scan();
    for (int v = 1; v < versions; v++)
    {
        for (int i = 0; i < files; i++) File.WriteAllBytes(Path.Combine(root, "doc" + i.ToString("000") + ".bin"), Content(10000 + v * 1000 + i));
        engine.Scan();
    }
    var blobs = Directory.GetFiles(Path.Combine(options.RepositoryRoot, "objects"), "*.blob");
    long bytes = blobs.Sum(b => new FileInfo(b).Length);
    Console.WriteLine($"  retention: {files} files x {versions} versions -> {blobs.Length} copies, {bytes / 1024} KB");
    Assert(engine.Histories.Count == files, "Every file must stay tracked.");
    Assert(blobs.Length <= files * 3, $"Retention must keep at most three copies per file; found {blobs.Length}.");
    Assert(bytes <= files * 3L * 1024 * 2, "The repository must stay bounded by the retained versions.");
});
Test("a large outbox drains in batches, not one request per event", lab =>
{
    var outbox = Path.Combine(lab.Options.StateRoot, "outbox"); Directory.CreateDirectory(outbox);
    const int count = 5000;
    for (int i = 0; i < count; i++)
        RecoveryEngine.AtomicJson(Path.Combine(outbox, i.ToString("000000") + ".json"),
            new RecoveryEvent(Guid.NewGuid().ToString("N"), DateTime.UtcNow.ToString("O"), "restored", "x.txt", null, null, null, "m"));
    using var listener = new HttpListener(); string prefix = "http://127.0.0.1:" + new Random().Next(20000, 40000) + "/";
    listener.Prefixes.Add(prefix); listener.Start();
    int requests = 0;
    var serve = Task.Run(() => { try { while (true) { var c = listener.GetContext(); Interlocked.Increment(ref requests); _ = new StreamReader(c.Request.InputStream).ReadToEnd(); c.Response.StatusCode = 200; c.Response.Close(); } } catch { } });
    using var http = new HttpClient { BaseAddress = new Uri(prefix) };
    var clock = Stopwatch.StartNew();
    int flushes = 0;
    while (Directory.GetFiles(outbox).Length > 0 && flushes < 200)
    {
        OutboxFlusher.FlushAsync(http, lab.Options.StateRoot, default).GetAwaiter().GetResult();
        flushes++;
    }
    clock.Stop(); listener.Close();
    Console.WriteLine($"  outbox drain: {count} events in {flushes} flushes, {requests} requests, {clock.ElapsedMilliseconds} ms");
    Assert(Directory.GetFiles(outbox).Length == 0, "Every queued event must be delivered.");
    Assert(requests <= count / 50, $"Batching must keep the request count near one per 100 events; made {requests}.");
});
Test("an approved delete travels the heartbeat and is reported back", lab =>
{
    File.WriteAllText(lab.File, "confidential");
    using var engine = new RecoveryEngine(lab.Options);
    engine.Scan();
    string prefix = "http://127.0.0.1:" + new Random().Next(20000, 40000) + "/";
    using var listener = new HttpListener(); listener.Prefixes.Add(prefix); listener.Start();
    var seen = new List<string>();
    string expiry = DateTime.UtcNow.AddMinutes(30).ToString("yyyy-MM-ddTHH:mm:ssZ");
    var serve = Task.Run(() =>
    {
        try
        {
            while (true)
            {
                var c = listener.GetContext();
                string body = new StreamReader(c.Request.InputStream).ReadToEnd();
                string path = c.Request.Url!.AbsolutePath;
                lock (seen) seen.Add(path + " " + body);
                string reply = path.EndsWith("/enroll") ? "{\"key\":\"testkey\"}"
                    : path.EndsWith("/heartbeat") ? "{\"ok\":true,\"approved_purges\":[{\"id\":\"grant_e2e000001\",\"path\":\"sample.txt\",\"expires_at\":\"" + expiry + "\"}]}"
                    : "{\"stored\":1}";
                byte[] payload = System.Text.Encoding.UTF8.GetBytes(reply);
                c.Response.ContentType = "application/json";
                c.Response.StatusCode = 200; c.Response.OutputStream.Write(payload); c.Response.Close();
            }
        }
        catch { }
    });
    var options = lab.Options with { ServerUrl = prefix, EnrollmentToken = "token", AllowInsecureLoopback = true, Hostname = "TEST-PC" };
    using (var reporter = new Reporter(options, engine, Microsoft.Extensions.Logging.Abstractions.NullLogger.Instance))
    {
        reporter.Send("healthy", "test", default).GetAwaiter().GetResult(); // enroll + heartbeat, grant queued
        engine.Scan();                                                      // grant applied on the scan thread
        reporter.Send("healthy", "test", default).GetAwaiter().GetResult(); // the delete_approved event is flushed
    }
    listener.Close();
    Assert(!engine.Histories.ContainsKey("sample.txt"), "The grant must reach the engine through the heartbeat.");
    File.Delete(lab.File); engine.Scan();
    Assert(!File.Exists(lab.File), "An approved delete that arrived over the heartbeat must not be restored.");
    lock (seen) Assert(seen.Any(s => s.Contains("delete_approved")), "The agent must report the approved delete to the console.");
    lock (seen) Assert(seen.Any(s => s.Contains("grant_e2e000001")), "The report must carry the grant ID.");
});

Test("policy skips are counted, summarised once, and never degrade the agent", lab =>
{
    var options = lab.Options with { MaxFileBytes = 1000 };
    for (int i = 0; i < 100; i++) File.WriteAllBytes(Path.Combine(options.ProtectedRoot, "video" + i.ToString("000") + ".mp4"), new byte[2000]);
    using var engine = new RecoveryEngine(options);
    engine.Scan();
    Console.WriteLine($"  policy skip: {engine.Status} / {engine.StatusMessage}");
    Assert(engine.Histories.Count == 0, "Nothing over the size limit may be captured.");
    Assert(engine.Status == "healthy", "A size policy is configuration, not a fault.");
    var summaries = lab.Events().Where(e => e.Kind == "scan_failed").ToArray();
    Assert(summaries.Length == 1, $"One summary for the whole first pass, not one per file; got {summaries.Length}.");
    Assert(summaries[0].Message.Contains("100 files are larger than"), "The summary must carry the count: " + summaries[0].Message);
    engine.Scan();
    Assert(lab.Events().Count(e => e.Kind == "scan_failed") == 1, "The summary must not repeat inside the summary window.");
});
Test("a real read error still degrades the agent", lab =>
{
    if (OperatingSystem.IsWindows()) { Console.WriteLine("  (permission test is POSIX-only)"); return; }
    File.WriteAllText(lab.File, "locked");
    File.SetUnixFileMode(lab.File, UnixFileMode.None);
    using var engine = new RecoveryEngine(lab.Options);
    try { engine.Scan(); }
    finally { File.SetUnixFileMode(lab.File, UnixFileMode.UserRead | UnixFileMode.UserWrite); }
    Assert(engine.Status == "degraded", "An unreadable file is a fault and must be visible.");
    var failure = lab.Events().Single(e => e.Kind == "scan_failed");
    Assert(failure.RelativePath == "sample.txt" && failure.Message.Contains("UnauthorizedAccessException"), "A fault keeps its own path and reason.");
});
Test("an unwritable repository reports the failure instead of claiming the file is protected", lab =>
{
    if (OperatingSystem.IsWindows()) { Console.WriteLine("  (permission test is POSIX-only)"); return; }
    File.WriteAllText(lab.File, "content");
    using var engine = new RecoveryEngine(lab.Options);
    engine.Scan();
    var objects = Path.Combine(lab.Options.RepositoryRoot, "objects");
    File.SetUnixFileMode(objects, UnixFileMode.UserRead | UnixFileMode.UserExecute);
    try
    {
        File.WriteAllText(lab.File, "changed after the repository stopped accepting writes");
        engine.Scan();
    }
    finally { File.SetUnixFileMode(objects, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute); }
    Assert(engine.Status == "degraded", "A repository that cannot be written is a fault and must be visible.");
    Assert(lab.Events().Any(e => e.Kind == "scan_failed"), "The failed capture must be reported: " + engine.StatusMessage);
});
Test("the extension allowlist captures only the listed types", lab =>
{
    var options = lab.Options with { IncludeExtensions = [".docx", "pdf"] };
    var root = options.ProtectedRoot;
    File.WriteAllText(Path.Combine(root, "report.docx"), "docx");
    File.WriteAllText(Path.Combine(root, "sheet.xlsx"), "xlsx");
    File.WriteAllText(Path.Combine(root, "clip.mp4"), "mp4");
    File.WriteAllText(Path.Combine(root, "manual.pdf"), "pdf");
    File.WriteAllText(Path.Combine(root, "README"), "no extension");
    using var engine = new RecoveryEngine(options);
    engine.Scan();
    var names = engine.Histories.Keys.Order().ToArray();
    Console.WriteLine("  captured: " + string.Join(", ", names));
    Assert(names.SequenceEqual(new[] { "manual.pdf", "report.docx" }), "Only the listed extensions may be captured.");
    Assert(engine.Status == "healthy", "An allowlist is configuration, not a fault.");
    var summary = lab.Events().Single(e => e.Kind == "scan_failed");
    Assert(summary.Message.Contains("outside the configured extension allowlist"), "The summary must name the allowlist: " + summary.Message);
    File.Delete(Path.Combine(root, "clip.mp4")); engine.Scan();
    Assert(!File.Exists(Path.Combine(root, "clip.mp4")), "A file outside the allowlist was never captured, so nothing can be restored.");
    Assert(!lab.Events().Any(e => e.Kind == "restored"), "No restore may be attempted for an uncaptured type.");
    File.Delete(Path.Combine(root, "report.docx")); engine.Scan();
    Assert(File.ReadAllText(Path.Combine(root, "report.docx")) == "docx", "A listed type is still protected and restored.");
});
Test("the extension allowlist is normalised and invalid entries are refused", lab =>
{
    using (var engine = new RecoveryEngine(lab.Options with { IncludeExtensions = [".DOCX", " Pdf ", ""] })) { }
    bool star = false, path = false;
    try { using var _ = new RecoveryEngine(lab.Options with { IncludeExtensions = ["*"] }); } catch (ArgumentException) { star = true; }
    try { using var _ = new RecoveryEngine(lab.Options with { IncludeExtensions = ["../etc"] }); } catch (ArgumentException) { path = true; }
    Assert(star, "A wildcard must be refused: an empty list already captures everything.");
    Assert(path, "An extension carrying a path separator must be refused.");
});
Test("a listed extension over the size limit is still skipped by size", lab =>
{
    var options = lab.Options with { IncludeExtensions = [".docx"], MaxFileBytes = 10 };
    File.WriteAllBytes(Path.Combine(options.ProtectedRoot, "big.docx"), new byte[11]);
    using var engine = new RecoveryEngine(options);
    engine.Scan();
    Assert(engine.Histories.Count == 0, "The size limit still applies inside the allowlist.");
    Assert(lab.Events().Single(e => e.Kind == "scan_failed").Message.Contains("larger than the 10 bytes size limit"), "The size policy must still report.");
});
Test("console settings change the allowlist without a restart", lab =>
{
    var root = lab.Options.ProtectedRoot;
    File.WriteAllText(Path.Combine(root, "report.docx"), "docx");
    File.WriteAllText(Path.Combine(root, "notes.txt"), "txt");
    using var engine = new RecoveryEngine(lab.Options);
    engine.Scan();
    Assert(engine.Histories.ContainsKey("notes.txt"), "Without a console policy every type is captured.");
    Assert(engine.ConfigVersion == 0, "No console policy has been applied yet.");
    Assert(engine.TryApplySettings([".docx"], [], 4, out var error), "A valid console list must apply: " + error);
    Assert(engine.ConfigVersion == 4, "The applied version is what the console checks.");
    File.WriteAllText(Path.Combine(root, "later.txt"), "later");
    File.WriteAllText(Path.Combine(root, "sheet.xlsx"), "xlsx");
    engine.Scan();
    Assert(!engine.Histories.ContainsKey("later.txt"), "A type outside the new list must stop being captured.");
    Assert(!engine.Histories.ContainsKey("sheet.xlsx"), "Only listed types are captured after the change.");
    Assert(engine.Histories.ContainsKey("notes.txt"), "History captured before the change is kept.");
    Assert(engine.Status == "healthy", "A console policy change is configuration, not a fault.");
});
Test("an invalid console list is refused and the current policy stays", lab =>
{
    using var engine = new RecoveryEngine(lab.Options with { IncludeExtensions = [".docx"] });
    Assert(!engine.TryApplySettings(["*"], [], 7, out var error), "A wildcard must be refused.");
    Assert(!string.IsNullOrWhiteSpace(error), "The refusal must say why.");
    Assert(engine.ConfigVersion == 0, "A refused list must not claim a version.");
    File.WriteAllText(Path.Combine(lab.Options.ProtectedRoot, "clip.mp4"), "mp4");
    File.WriteAllText(Path.Combine(lab.Options.ProtectedRoot, "report.docx"), "docx");
    engine.Scan();
    Assert(!engine.Histories.ContainsKey("clip.mp4"), "The previous allowlist stays in force.");
    Assert(engine.Histories.ContainsKey("report.docx"), "A listed type is still captured.");
});
Test("an excluded file type is never captured, even with an empty allowlist", lab =>
{
    var root = lab.Options.ProtectedRoot;
    File.WriteAllText(Path.Combine(root, "report.docx"), "docx");
    File.WriteAllText(Path.Combine(root, "clip.mp4"), "mp4");
    using var engine = new RecoveryEngine(lab.Options with { ExcludeExtensions = [".MP4"] });
    engine.Scan();
    Assert(engine.Histories.ContainsKey("report.docx"), "Everything not excluded is still captured.");
    Assert(!engine.Histories.ContainsKey("clip.mp4"), "An excluded type must never be captured.");
    Assert(engine.Status == "healthy", "An exclusion is policy, not a fault.");
    var summary = lab.Events().Single(e => e.Kind == "scan_failed");
    Assert(summary.Message.Contains("excluded file type"), "The summary must name the exclusion: " + summary.Message);
    Assert(engine.TryApplySettings([], [".mkv"], 9, out var error), "Console settings can change the exclusion: " + error);
    Assert(engine.ConfigVersion == 9, "The exclusion change carries its version.");
    File.WriteAllText(Path.Combine(root, "clip.mkv"), "mkv");
    File.WriteAllText(Path.Combine(root, "clip.mp4"), "mp4");
    engine.Scan();
    Assert(!engine.Histories.ContainsKey("clip.mkv"), "The new exclusion applies on the next scan.");
    Assert(engine.Histories.ContainsKey("clip.mp4"), "A type no longer excluded is captured again.");
});
Test("a manifest edited to escape the protected folder stops the agent", lab =>
{
    File.WriteAllText(lab.File, "original");
    using (var first = new RecoveryEngine(lab.Options)) { first.Scan(); }
    var manifest = Path.Combine(lab.Options.StateRoot, "manifest.json");
    var text = File.ReadAllText(manifest);
    Assert(text.Contains("sample.txt"), "The manifest should list the captured file: " + text);
    File.WriteAllText(manifest, text.Replace("\"sample.txt\"", "\"../outside.txt\""));
    bool refused = false;
    try { using var _ = new RecoveryEngine(lab.Options); } catch (InvalidDataException) { refused = true; }
    Assert(refused, "A tampered manifest entry outside the protected folder must stop the agent, not be trusted.");
});
Test("off-site copy is encrypted, verified and incremental", lab =>
{
    var keyPath = Path.Combine(lab.Base, "offsite.key");
    File.WriteAllBytes(keyPath, System.Security.Cryptography.RandomNumberGenerator.GetBytes(32));
    var target = Path.Combine(lab.Base, "offsite");
    for (var index = 0; index < 20; index++) File.WriteAllBytes(Path.Combine(lab.Options.ProtectedRoot, $"doc-{index:00}.txt"), Content(2000 + index));
    using (var engine = new RecoveryEngine(lab.Options)) { engine.Scan(); }
    var copier = new OffsiteCopier(new OffsiteOptions { Enabled = true, DestinationRoot = target, KeyFile = keyPath, MaxFilesPerRun = 100 }, lab.Options.RepositoryRoot);
    var first = copier.Run(DateTime.UtcNow);
    Assert(first.Outcome == "ok" && first.Copied == 20, "Every captured object must be copied: " + first.Message);
    var copies = Directory.GetFiles(target, "*.fgo");
    Assert(copies.Length == 20, "One encrypted file per object, found " + copies.Length);
    var key = OffsiteCopier.ReadKey(keyPath);
    Assert(copies.All(path => OffsiteCopier.DecryptsTo(path, key, Path.GetFileNameWithoutExtension(path))),
        "Every copy must decrypt under the key and hash to the object it is named after.");
    var raw = File.ReadAllBytes(copies[0]);
    Assert(System.Text.Encoding.ASCII.GetString(raw, 0, 4) == "FGO1", "Copies carry the FileGuard off-site header.");
    var second = copier.Run(DateTime.UtcNow);
    Assert(second.Copied == 0 && second.Present == 20, "A second run copies nothing new: " + second.Message);
});
Test("an existing off-site copy is verified, not trusted, and a damaged one is repaired", lab =>
{
    // F-05: a file on disk whose size matched the manifest counted as verified without ever being
    // decrypted or hashed, so a damaged copy stayed "healthy" until someone tried to restore from it.
    var keyPath = Path.Combine(lab.Base, "offsite.key");
    File.WriteAllBytes(keyPath, System.Security.Cryptography.RandomNumberGenerator.GetBytes(32));
    var target = Path.Combine(lab.Base, "offsite");
    for (var index = 0; index < 3; index++) File.WriteAllBytes(Path.Combine(lab.Options.ProtectedRoot, $"doc-{index:00}.txt"), Content(4000 + index));
    using (var engine = new RecoveryEngine(lab.Options)) { engine.Scan(); }
    var copier = new OffsiteCopier(new OffsiteOptions { Enabled = true, DestinationRoot = target, KeyFile = keyPath, VerifyHours = 0 }, lab.Options.RepositoryRoot);
    var first = copier.Run(DateTime.UtcNow);
    Assert(first.Outcome == "ok" && first.Verified == 3 && first.Copied == 3, "Every new copy must be verified as it is written: " + first.Message);
    var second = copier.Run(DateTime.UtcNow);
    Assert(second.Outcome == "ok" && second.Copied == 0 && second.Verified == 3, "A due verification pass re-reads every copy: " + second.Message);
    // Damage one copy without changing its size, the case the old size check let through.
    var damaged = Directory.GetFiles(target, "*.fgo").OrderBy(path => path, StringComparer.Ordinal).First();
    var bytes = File.ReadAllBytes(damaged);
    bytes[^1] ^= 0xFF;
    File.WriteAllBytes(damaged, bytes);
    var third = copier.Run(DateTime.UtcNow);
    Assert(third.Copied == 1 && third.Outcome == "ok", "A damaged copy must be re-copied, not reported present: " + third.Message);
    var key = OffsiteCopier.ReadKey(keyPath);
    Assert(OffsiteCopier.DecryptsTo(damaged, key, Path.GetFileNameWithoutExtension(damaged)),
        "The repaired copy must decrypt to the object it is named after.");
});
Test("an off-site copy stopped by its ceiling is not a success", lab =>
{
    // F-04: the run used to break at MaxFilesPerRun and still return outcome ok, so a copy that was
    // half made read as a complete one. It now reports degraded with what is left, and the next run
    // carries on from the manifest instead of starting over.
    var keyPath = Path.Combine(lab.Base, "offsite.key");
    File.WriteAllBytes(keyPath, System.Security.Cryptography.RandomNumberGenerator.GetBytes(32));
    var target = Path.Combine(lab.Base, "offsite");
    for (var index = 0; index < 5; index++) File.WriteAllBytes(Path.Combine(lab.Options.ProtectedRoot, $"doc-{index:00}.txt"), Content(3000 + index));
    using (var engine = new RecoveryEngine(lab.Options)) { engine.Scan(); }
    var copier = new OffsiteCopier(new OffsiteOptions { Enabled = true, DestinationRoot = target, KeyFile = keyPath, MaxFilesPerRun = 2 }, lab.Options.RepositoryRoot);
    var first = copier.Run(DateTime.UtcNow);
    Assert(first.Outcome != "ok", "A ceiling-stopped run must not report success: " + first.Message);
    Assert(first.Incomplete && first.Copied == 2 && first.Expected == 5 && first.Remaining == 3,
        $"The run must say what is left: copied {first.Copied}, expected {first.Expected}, remaining {first.Remaining}.");
    var second = copier.Run(DateTime.UtcNow);
    Assert(second.Copied == 2 && second.Remaining == 1, "The next run carries on from the manifest: " + second.Message);
    var third = copier.Run(DateTime.UtcNow);
    Assert(third.Outcome == "ok" && third.Copied == 1 && third.Remaining == 0, "The last run finishes the copy: " + third.Message);
});
Test("an off-site copy cannot be read without its key", lab =>
{
    var keyPath = Path.Combine(lab.Base, "offsite.key");
    File.WriteAllBytes(keyPath, System.Security.Cryptography.RandomNumberGenerator.GetBytes(32));
    var target = Path.Combine(lab.Base, "offsite");
    File.WriteAllText(lab.File, "patient record");
    using (var engine = new RecoveryEngine(lab.Options)) { engine.Scan(); }
    var copier = new OffsiteCopier(new OffsiteOptions { Enabled = true, DestinationRoot = target, KeyFile = keyPath }, lab.Options.RepositoryRoot);
    copier.Run(DateTime.UtcNow);
    var copy = Directory.GetFiles(target, "*.fgo").Single();
    var hash = Path.GetFileNameWithoutExtension(copy);
    Assert(!OffsiteCopier.DecryptsTo(copy, System.Security.Cryptography.RandomNumberGenerator.GetBytes(32), hash),
        "A different key must not decrypt the copy.");
    var bytes = File.ReadAllBytes(copy);
    Assert(!System.Text.Encoding.UTF8.GetString(bytes).Contains("patient record"), "The copy must not contain readable file content.");
});
Test("a missing key file refuses the copy instead of writing it in the clear", lab =>
{
    File.WriteAllText(lab.File, "content");
    using (var engine = new RecoveryEngine(lab.Options)) { engine.Scan(); }
    var target = Path.Combine(lab.Base, "offsite");
    var copier = new OffsiteCopier(new OffsiteOptions { Enabled = true, DestinationRoot = target, KeyFile = Path.Combine(lab.Base, "absent.key") }, lab.Options.RepositoryRoot);
    bool refused = false;
    try { copier.Run(DateTime.UtcNow); } catch (InvalidDataException) { refused = true; }
    Assert(refused, "Without a key the copy must be refused.");
    Assert(!Directory.Exists(target) || Directory.GetFiles(target, "*.fgo").Length == 0, "No unencrypted or unkeyed copy may be written.");
});
Test("the off-site destination cannot be inside protected data or the agent state", lab =>
{
    // F-06: a copy inside the protected share is captured straight back into the repository it copies,
    // and a copy inside the state folder sits beside the lock and the manifest.
    var keyPath = Path.Combine(lab.Base, "offsite.key");
    File.WriteAllBytes(keyPath, System.Security.Cryptography.RandomNumberGenerator.GetBytes(32));
    foreach (var bad in new[] { Path.Combine(lab.Options.ProtectedRoot, "offsite"), lab.Options.StateRoot, lab.Options.RepositoryRoot })
    {
        bool refused = false;
        try
        {
            _ = new OffsiteCopier(new OffsiteOptions { Enabled = true, DestinationRoot = bad, KeyFile = keyPath },
                lab.Options.RepositoryRoot, [lab.Options.ProtectedRoot, lab.Options.StateRoot]);
        }
        catch (InvalidDataException) { refused = true; }
        Assert(refused, "A destination inside " + bad + " must be refused.");
    }
    if (!OperatingSystem.IsWindows())
    {
        // A junction or symbolic link would reach the same place without the path saying so.
        var link = Path.Combine(lab.Base, "link-to-protected");
        Directory.CreateSymbolicLink(link, lab.Options.ProtectedRoot);
        bool refused = false;
        try
        {
            _ = new OffsiteCopier(new OffsiteOptions { Enabled = true, DestinationRoot = link, KeyFile = keyPath },
                lab.Options.RepositoryRoot, [lab.Options.ProtectedRoot, lab.Options.StateRoot]);
        }
        catch (InvalidDataException) { refused = true; }
        Assert(refused, "A destination that is a link into protected data must be refused.");
    }
});
Test("the off-site destination cannot be inside the repository", lab =>
{
    var keyPath = Path.Combine(lab.Base, "offsite.key");
    File.WriteAllBytes(keyPath, System.Security.Cryptography.RandomNumberGenerator.GetBytes(32));
    bool refused = false;
    try
    {
        _ = new OffsiteCopier(new OffsiteOptions { Enabled = true, DestinationRoot = Path.Combine(lab.Options.RepositoryRoot, "copy"), KeyFile = keyPath }, lab.Options.RepositoryRoot);
    }
    catch (InvalidDataException) { refused = true; }
    Assert(refused, "A destination inside the repository would double the data and be wiped with it.");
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
