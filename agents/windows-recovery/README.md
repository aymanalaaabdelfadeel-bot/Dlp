# C# recovery worker

Supported .NET 10 with Windows Service hosting support. Cloud tests run the same engine in Linux foreground mode; they do not establish Windows NTFS or service readiness.

Preferred: download `FileGuard-Recovery-<version>-win-x64-self-contained.zip` from the repository's
Releases page. It contains the worker, `Install-RecoveryWorker.ps1`, `Uninstall-RecoveryWorker.ps1`, a
profile example and the deployment guide, and it needs no .NET SDK on the server. See
[docs/HOSPITAL-FILE-SERVER.md](../../docs/HOSPITAL-FILE-SERVER.md).

From source, when you want to build it yourself:

```powershell
dotnet publish agents/windows-recovery/FileGuard.Recovery.csproj -c Release -r win-x64 --self-contained false -o .local/windows-recovery
```

Install matching .NET and ASP.NET Core runtimes on Windows for this framework-dependent build, or use an approved self-contained publish. Copy `config.example.json` to a protected local configuration file, create its three separate lab directories, and set the local URL/token. Auto-restore defaults off; enable it only for the chosen disposable lab.

```powershell
.local/windows-recovery/FileGuard.Recovery.exe --config C:\FileGuardLab\recovery-config.json
```

Stop the foreground process before registering the executable with Windows Service Control Manager. Specify the same absolute `--config` path. Use a dedicated account with service-logon rights, read access to configuration/live files, and approved write rights to the lab recovery/repository/state. Ordinary share users must not modify configuration, state, or protected copies. Building does not install a service.

Temporary/database working files, links/reparse points, and files above 100 MiB are excluded. Only content and modification timestamps are preserved. Rename/move identity, directory restore, full metadata, crash consistency, hardened storage, retention, and performance need further development and Windows tests.


## Optional settings: scoping and retention

The console owns the file-type policy once it has saved one: it arrives as `settings` on the heartbeat reply and
is applied to the next scan without a restart, and the agent reports back the version it runs. A list the agent
refuses leaves the previous policy in force.

`excludeExtensions` skips listed types even when everything else is captured. The console ships video there by
default (`.mp4 .mkv .mov .avi .wmv .flv .webm .m4v .mpg .mpeg .3gp`).

`includeExtensions` limits capture to the listed types, for example `[".docx", ".xlsx", ".pdf"]`; empty
captures everything. `maxFileBytes` is a safety cap that applies on top. Files excluded by either are
counted as policy skips and summarised, never reported one by one, and they do not mark the agent
degraded.

## Optional setting: maxVersionsPerFile
Default `0` keeps every version. A positive number keeps only the newest N versions per file and deletes unreferenced stored copies. See docs/RECOVERY-HARDENING.md.
