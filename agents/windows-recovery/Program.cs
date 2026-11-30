using System.Diagnostics;
using System.Globalization;
using System.Net.Http.Json;
using System.Text.Json;
using FileGuard.Recovery;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

if (args.Length != 2 || args[0] != "--config")
{
    Console.Error.WriteLine("Usage: FileGuard.Recovery --config <protected-local-config.json>");
    return 2;
}
var configPath = Path.GetFullPath(args[1]);
var options = JsonSerializer.Deserialize<RecoveryOptions>(File.ReadAllText(configPath), RecoveryEngine.Json)
    ?? throw new InvalidDataException("Recovery configuration is empty.");
var builder = Host.CreateApplicationBuilder(Array.Empty<string>());
builder.Services.AddWindowsService(o => o.ServiceName = "NileHope FileGuard Recovery");
builder.Services.AddSingleton(options);
builder.Services.AddHostedService<RecoveryWorker>();
await builder.Build().RunAsync();
return 0;

sealed class RecoveryWorker(RecoveryOptions options, ILogger<RecoveryWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        using var engine = new RecoveryEngine(options);
        using var changed = new SemaphoreSlim(0, 1);
        using var watcher = new FileSystemWatcher(options.ProtectedRoot)
        { IncludeSubdirectories = true, NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite | NotifyFilters.Size };
        // Watcher is a hint; periodic complete scans reconcile dropped notifications.
        watcher.Error += (_, e) => logger.LogWarning(e.GetException(), "Watcher notification gap; complete scans continue.");
        void Wake() { try { changed.Release(); } catch (SemaphoreFullException) { } }
        watcher.Changed += (_, _) => Wake(); watcher.Created += (_, _) => Wake();
        watcher.Deleted += (_, _) => Wake(); watcher.Renamed += (_, _) => Wake();
        watcher.EnableRaisingEvents = true;
        using var reporter = new Reporter(options, engine, logger);
        var offsite = options.Offsite is { Enabled: true } settings ? new OffsiteCopier(settings, options.RepositoryRoot, [options.ProtectedRoot, options.StateRoot]) : null;
        var nextCopy = DateTime.MinValue;
        var offsiteVersion = -1L;
        using var reportStop = CancellationTokenSource.CreateLinkedTokenSource(stoppingToken);
        // Management latency cannot hold up the local scan/restore loop.
        var reports = Task.Run(async () =>
        {
            while (!reportStop.IsCancellationRequested)
            {
                try { await reporter.Send(engine.Status, engine.StatusMessage, reportStop.Token); }
                catch (Exception e) when (e is HttpRequestException or TaskCanceledException or IOException or JsonException)
                { logger.LogWarning("Management is unavailable; events remain in the durable local outbox. {Reason}", e.Message); }
                try { await Task.Delay(TimeSpan.FromSeconds(5), reportStop.Token); }
                catch (OperationCanceledException) when (reportStop.IsCancellationRequested) { break; }
            }
        }, CancellationToken.None);
        try
        {
            while (!stoppingToken.IsCancellationRequested)
            {
                engine.Scan();
                if (reporter.RemoteOffsiteVersion != offsiteVersion)
                {
                    // The console changed the destination, or switched the copy off. Rebuild once and
                    // run immediately, so a new drive starts filling without waiting an interval.
                    offsiteVersion = reporter.RemoteOffsiteVersion;
                    var remote = reporter.RemoteOffsite;
                    try
                    {
                        offsite = remote is null ? null : new OffsiteCopier(remote, options.RepositoryRoot, [options.ProtectedRoot, options.StateRoot]);
                        if (offsite is null) engine.NoteOffsite("off in the console");
                        logger.LogInformation("Off-site copy {State}.", offsite is null ? "off" : $"on: {remote!.DestinationRoot} every {remote.IntervalMinutes} min");
                    }
                    catch (Exception e) when (e is InvalidDataException or IOException or ArgumentException)
                    {
                        offsite = null;
                        engine.NoteOffsite("refused: " + e.Message);
                        logger.LogWarning("Off-site copy refused: {Reason}", e.Message);
                    }
                    nextCopy = DateTime.MinValue;
                }
                if (offsite is not null && DateTime.UtcNow >= nextCopy)
                {
                    // The copy runs on its own schedule and never holds up capture or restore.
                    nextCopy = DateTime.UtcNow.AddMinutes(Math.Max(1, options.Offsite!.IntervalMinutes));
                    try
                    {
                        var run = await Task.Run(() => offsite.Run(DateTime.UtcNow), stoppingToken);
                        logger.Log(run.Outcome == "ok" ? LogLevel.Information : LogLevel.Warning,
                            "Off-site copy: {Message}", run.Message);
                        engine.NoteOffsite(run.Message);
                    }
                    catch (Exception e) when (e is InvalidDataException or IOException or UnauthorizedAccessException or System.Security.Cryptography.CryptographicException)
                    { logger.LogWarning("Off-site copy refused: {Reason}", e.Message); engine.NoteOffsite("refused: " + e.Message); }
                }
                try { await changed.WaitAsync(TimeSpan.FromSeconds(options.ScanSeconds), stoppingToken); }
                catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
            }
        }
        finally { await reportStop.CancelAsync(); await reports; }
    }
}

sealed class Reporter : IDisposable
{
    private const int DrainBatchesPerHeartbeat = 10;
    private readonly RecoveryOptions options;
    private readonly RecoveryEngine engine;
    private readonly ILogger logger;
    private readonly HttpClient? http;
    private readonly string credentialPath;
    private readonly object offsiteLock = new();
    private OffsiteOptions? remoteOffsite;
    private long remoteOffsiteVersion;
    /// <summary>The console's off-site configuration, or null when the console has none switched on.</summary>
    public OffsiteOptions? RemoteOffsite { get { lock (offsiteLock) return remoteOffsite; } }
    /// <summary>Bumped whenever the console sends a different configuration, so the worker rebuilds its copier once.</summary>
    public long RemoteOffsiteVersion { get { lock (offsiteLock) return remoteOffsiteVersion; } }
    public Reporter(RecoveryOptions options, RecoveryEngine engine, ILogger logger)
    {
        this.options = options; this.engine = engine; this.logger = logger; credentialPath = Path.Combine(options.StateRoot, "device-credential.json");
        if (string.IsNullOrWhiteSpace(options.ServerUrl)) return;
        var uri = new Uri(options.ServerUrl.TrimEnd('/') + "/");
        if (uri.Scheme != "https" && !(uri.Scheme == "http" && uri.IsLoopback && options.AllowInsecureLoopback))
            throw new ArgumentException("Agent communication requires HTTPS; only an explicitly enabled loopback lab may use HTTP.");
        if (uri.UserInfo.Length != 0 || uri.Query.Length != 0 || uri.Fragment.Length != 0 || uri.AbsolutePath != "/")
            throw new ArgumentException("Use the console origin without credentials, query or subpath.");
        http = new HttpClient { BaseAddress = uri, Timeout = TimeSpan.FromSeconds(10) };
        http.DefaultRequestHeaders.Add("X-Device", options.Hostname);
    }
    private void ApplyRemoteOffsite(JsonElement value)
    {
        OffsiteOptions? next = null;
        if (value.ValueKind == JsonValueKind.Object)
        {
            string? destination = value.TryGetProperty("destinationRoot", out var d) ? d.GetString() : null;
            string? keyFile = value.TryGetProperty("keyFile", out var k) ? k.GetString() : null;
            bool enabled = value.TryGetProperty("enabled", out var e) && e.ValueKind == JsonValueKind.True;
            int interval = value.TryGetProperty("intervalMinutes", out var i) && i.TryGetInt32(out var minutes) ? minutes : 60;
            int ceiling = value.TryGetProperty("maxFilesPerRun", out var m) && m.TryGetInt32(out var files) ? files : 2000;
            bool verify = value.TryGetProperty("verifyEverything", out var v) && v.ValueKind == JsonValueKind.True;
            if (enabled && !string.IsNullOrWhiteSpace(destination) && !string.IsNullOrWhiteSpace(keyFile))
                next = new OffsiteOptions
                {
                    Enabled = true, DestinationRoot = destination!, KeyFile = keyFile!,
                    IntervalMinutes = interval, MaxFilesPerRun = ceiling, VerifyEverything = verify,
                };
        }
        var signature = next is null ? "" : $"{next.DestinationRoot}|{next.KeyFile}|{next.IntervalMinutes}|{next.MaxFilesPerRun}|{next.VerifyEverything}";
        lock (offsiteLock)
        {
            var current = remoteOffsite is null ? "" : $"{remoteOffsite.DestinationRoot}|{remoteOffsite.KeyFile}|{remoteOffsite.IntervalMinutes}|{remoteOffsite.MaxFilesPerRun}|{remoteOffsite.VerifyEverything}";
            if (signature == current) return;
            remoteOffsite = next;
            remoteOffsiteVersion++;
        }
    }

    public async Task Send(string status, string message, CancellationToken cancel)
    {
        if (http is null) return;
        if (!http.DefaultRequestHeaders.Contains("X-Api-Key"))
        {
            string key;
            if (File.Exists(credentialPath)) key = JsonSerializer.Deserialize<Dictionary<string, string>>(File.ReadAllText(credentialPath))!["key"];
            else
            {
                using var response = await http.PostAsJsonAsync("api/agent/enroll", new { token = options.EnrollmentToken, hostname = options.Hostname, ring = "pilot" }, cancel);
                response.EnsureSuccessStatusCode();
                key = (await response.Content.ReadFromJsonAsync<Dictionary<string, string>>(cancel))!["key"];
                RecoveryEngine.AtomicJson(credentialPath, new { key });
            }
            http.DefaultRequestHeaders.Add("X-Api-Key", key);
        }
        using (var heartbeat = await http.PostAsJsonAsync("api/agent/heartbeat", new
        {
            os_family = OperatingSystem.IsWindows() ? "windows" : "linux",
            os_version = System.Runtime.InteropServices.RuntimeInformation.OSDescription,
            architecture = System.Runtime.InteropServices.RuntimeInformation.OSArchitecture.ToString(),
            agent_version = "0.1.0-recovery-lab", department = "Disposable recovery lab",
            monitoring_status = status, monitoring_message = message,
            config_version = engine.ConfigVersion
        }, cancel))
        {
            heartbeat.EnsureSuccessStatusCode();
            // Console-approved deletes travel on the heartbeat the agent already sends; the server never connects in.
            var reply = await heartbeat.Content.ReadFromJsonAsync<JsonElement>(cancel);
            if (reply.ValueKind == JsonValueKind.Object && reply.TryGetProperty("approved_purges", out var list) && list.ValueKind == JsonValueKind.Array)
            {
                var grants = new List<PurgeGrant>();
                foreach (var item in list.EnumerateArray())
                {
                    string? id = item.TryGetProperty("id", out var i) ? i.GetString() : null;
                    string? path = item.TryGetProperty("path", out var p) ? p.GetString() : null;
                    var expires = item.TryGetProperty("expires_at", out var e) && e.GetString() is string text
                        && DateTime.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out var when) ? when : DateTime.MinValue;
                    if (!string.IsNullOrWhiteSpace(id) && !string.IsNullOrWhiteSpace(path) && expires > DateTime.UtcNow) grants.Add(new PurgeGrant(id!, path!, expires));
                }
                if (grants.Count > 0) engine.QueueApprovedPurges(grants);
            }
            // A person asked on the console for one of their own deleted files back: the request rides
            // the same heartbeat, and this host performs it. The console never connects in.
            if (reply.ValueKind == JsonValueKind.Object && reply.TryGetProperty("restore_requests", out var restores) && restores.ValueKind == JsonValueKind.Array)
            {
                var wanted = new List<RestoreRequest>();
                foreach (var item in restores.EnumerateArray())
                {
                    string? id = item.TryGetProperty("id", out var i) && i.TryGetInt32(out var number) ? number.ToString(CultureInfo.InvariantCulture) : null;
                    string? path = item.TryGetProperty("relativePath", out var p) ? p.GetString() : null;
                    string? destination = item.TryGetProperty("destination", out var d) ? d.GetString() : null;
                    if (id is not null && !string.IsNullOrWhiteSpace(path) && !string.IsNullOrWhiteSpace(destination))
                        wanted.Add(new RestoreRequest(id!, path!, destination!));
                }
                if (wanted.Count > 0) engine.QueueRestoreRequests(wanted);
            }
            // The console also owns where the off-site copy goes: he changes the destination from the
            // Settings page, so the worker takes it from the same heartbeat. The key stays on this host.
            if (reply.ValueKind == JsonValueKind.Object && reply.TryGetProperty("offsite", out var offsiteReply))
                ApplyRemoteOffsite(offsiteReply);
            // Ping and traceroute run here, not in the console: this is the machine that will do the
            // copying, so this is the machine whose route to the destination matters.
            if (reply.ValueKind == JsonValueKind.Object && reply.TryGetProperty("offsite_probes", out var probes) && probes.ValueKind == JsonValueKind.Array)
            {
                foreach (var item in probes.EnumerateArray())
                {
                    int probeId = item.TryGetProperty("id", out var p) && p.TryGetInt32(out var number) ? number : 0;
                    string? kind = item.TryGetProperty("kind", out var k) ? k.GetString() : null;
                    string? target = item.TryGetProperty("target", out var t) ? t.GetString() : null;
                    if (probeId < 1 || string.IsNullOrWhiteSpace(kind) || string.IsNullOrWhiteSpace(target)) continue;
                    var (state, output) = RunProbe(kind!, target!);
                    logger.LogInformation("Connectivity test {Kind} to {Target}: {State}.", kind, target, state);
                    try
                    {
                        using var posted = await http.PostAsJsonAsync("api/agent/probe-result",
                            new { probe_id = probeId, status = state, output }, cancel);
                        if (!posted.IsSuccessStatusCode)
                            logger.LogWarning("Connectivity result {Id} was not recorded: HTTP {Status}", probeId, (int)posted.StatusCode);
                    }
                    catch (Exception e) when (e is HttpRequestException or TaskCanceledException)
                    { logger.LogWarning("Connectivity result {Id} could not be delivered: {Reason}", probeId, e.Message); }
                }
            }
            // The console owns the file-type allowlist; it arrives on the same reply and applies
            // to the next scan. A rejected list leaves the current policy in force.
            if (reply.ValueKind == JsonValueKind.Object && reply.TryGetProperty("settings", out var settings)
                && settings.ValueKind == JsonValueKind.Object
                && settings.TryGetProperty("version", out var versionToken) && versionToken.TryGetInt64(out long version)
                && version > engine.ConfigVersion)
            {
                var included = Extensions(settings, "include_extensions");
                var excluded = Extensions(settings, "exclude_extensions");
                if (engine.TryApplySettings(included, excluded, version, out var problem))
                    logger.LogInformation("Worker settings version {Version} applied from the console ({Included} included, {Excluded} excluded).", version, included.Count, excluded.Count);
                else
                    logger.LogWarning("Console worker settings ignored: {Reason}", problem);
            }
            // The retention policy has no version of its own: it is compared and applied when it changes.
            if (reply.ValueKind == JsonValueKind.Object && reply.TryGetProperty("settings", out var policies)
                && policies.ValueKind == JsonValueKind.Object
                && policies.TryGetProperty("retention", out var retention) && retention.ValueKind == JsonValueKind.Object)
            {
                int days = retention.TryGetProperty("days", out var daysToken) && daysToken.TryGetInt32(out int parsed) ? parsed : 0;
                bool keepForever = !retention.TryGetProperty("mode", out var modeToken)
                    || modeToken.ValueKind != JsonValueKind.String
                    || !string.Equals(modeToken.GetString(), "days", StringComparison.OrdinalIgnoreCase);
                int effective = keepForever ? 0 : days;
                if (effective != engine.RetentionDays)
                {
                    engine.ApplyRetention(effective);
                    logger.LogInformation("Retention policy applied from the console: {Policy}.", effective == 0 ? "keep copies without a disposal date" : $"expire copies older than {effective} days");
                }
            }
        }
        // One batch per heartbeat capped reporting at 100 events per 5 s. Drain a bounded number of batches so a
        // first scan of a large share reports in minutes, not hours, without ever starving the scan loop.
        for (int batch = 0; batch < DrainBatchesPerHeartbeat; batch++)
        {
            int delivered = await OutboxFlusher.FlushAsync(http, options.StateRoot, cancel);
            if (delivered < OutboxFlusher.MaxBatchSize) break;
        }
        // What became of each self-service restore goes back to the console that queued it.
        foreach (var outcome in engine.DrainRestoreResults())
        {
            try
            {
                using var response = await http.PostAsJsonAsync("api/agent/restore-result", new
                {
                    request_id = int.Parse(outcome.Id, CultureInfo.InvariantCulture),
                    status = outcome.Status, message = outcome.Message
                }, cancel);
                if (!response.IsSuccessStatusCode)
                    logger.LogWarning("Restore request {Id} result was not recorded: HTTP {Status}", outcome.Id, (int)response.StatusCode);
            }
            catch (Exception e) when (e is HttpRequestException or TaskCanceledException or FormatException)
            {
                logger.LogWarning("Restore request {Id} result could not be delivered: {Reason}", outcome.Id, e.Message);
            }
        }
    }
    /// <summary>A bounded ping or traceroute. The target is a host name, never a command line.</summary>
    private static (string Status, string Output) RunProbe(string kind, string target)
    {
        if (target.Length > 200 || !target.All(c => char.IsLetterOrDigit(c) || c == '.' || c == '-' || c == '_'))
            return ("failed", "The share name does not contain a usable host name.");
        string file;
        string[] arguments;
        if (kind == "ping") { file = "ping"; arguments = OperatingSystem.IsWindows() ? ["-n", "3", "-w", "2000", target] : ["-c", "3", "-W", "2", target]; }
        else if (kind == "traceroute") { file = OperatingSystem.IsWindows() ? "tracert" : "traceroute"; arguments = OperatingSystem.IsWindows() ? ["-d", "-h", "6", "-w", "500", target] : ["-d", "-m", "6", "-w", "2", target]; }
        else return ("failed", "Unknown connectivity test.");
        try
        {
            var info = new ProcessStartInfo(file)
            {
                RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false, CreateNoWindow = true
            };
            foreach (var argument in arguments) info.ArgumentList.Add(argument);
            using var process = Process.Start(info);
            if (process is null) return ("failed", "The command could not be started on this host.");
            var output = process.StandardOutput.ReadToEndAsync();
            var error = process.StandardError.ReadToEndAsync();
            if (!process.WaitForExit(20000))
            {
                try { process.Kill(true); } catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception) { }
                return ("failed", "The test did not finish within 20 seconds.");
            }
            var text = (output.GetAwaiter().GetResult() + error.GetAwaiter().GetResult()).Trim();
            if (text.Length == 0) return (process.ExitCode == 0 ? "ok" : "failed", "The command printed nothing.");
            return (process.ExitCode == 0 ? "ok" : "failed", text);
        }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException or IOException)
        {
            return ("failed", "The test could not run on this host: " + e.Message);
        }
    }

    private static List<string> Extensions(JsonElement settings, string name)
    {
        var values = new List<string>();
        if (settings.TryGetProperty(name, out var listed) && listed.ValueKind == JsonValueKind.Array)
            foreach (var item in listed.EnumerateArray())
                if (item.GetString() is string extension) values.Add(extension);
        return values;
    }
    public void Dispose() => http?.Dispose();
}
