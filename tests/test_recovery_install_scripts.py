import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_recovery_examples_restore_by_default():
    for relative in (
        "agents/windows-recovery/config.example.json",
        "deploy/windows/recovery-profile.example.json",
    ):
        profile = json.loads((ROOT / relative).read_text(encoding="utf-8"))
        assert profile["autoRestore"] is True, relative


def test_monitored_folder_enabler_uses_the_registered_monitor_and_folder():
    script = (ROOT / "deploy/windows/Enable-MonitoredFolderRecovery.ps1").read_text(encoding="utf-8")

    assert "/api/agent/config" in script
    assert "/api/agent/recovery-enroll" in script
    assert "This folder is not registered" in script
    assert "RegisteredHostname = $registeredHostname" in script
    assert "[int]$MaxVersionsPerFile = 3" in script
    assert "auto-restore on" in script
    assert "SYSTEM and local Administrators" in script
    assert "ConvertTo-SecureString" not in script


def test_recovery_installer_defaults_to_restore_and_supports_named_workers():
    script = (ROOT / "deploy/windows/Install-RecoveryWorker.ps1").read_text(encoding="utf-8")

    assert "[switch]$DisableAutoRestore" in script
    assert "$autoRestore = $EnableAutoRestore -or -not $DisableAutoRestore" in script
    assert "autoRestore          = $autoRestore" in script
    assert "[string]$RegisteredHostname = ''" in script
    assert "EnrollToken is required unless" in script
    assert "ValidatePattern('^[A-Za-z0-9-]{1,80}$')][string]$TaskName" in script
    assert "recovery-instances" in script
    assert "hostname             = $(if ($RegisteredHostname)" in script


def test_release_package_contains_the_monitored_folder_enabler():
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")

    assert "Copy-Item deploy/windows/Enable-MonitoredFolderRecovery.ps1 $target" in workflow
