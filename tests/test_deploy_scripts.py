from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCATION_AWARE_DEPLOY_SCRIPTS = [
    "deploy/local/Enable-LanAgents.ps1",
    "deploy/local/Install-ThisPC.ps1",
    "deploy/local/Show-Login.ps1",
    "deploy/windows/Install-Console.ps1",
    "deploy/windows/Set-PersonalFolders.ps1",
    "deploy/windows/Setup-FileGuard.ps1",
    "deploy/windows/Start-HospitalSetup.ps1",
]


def compact_script(relative_path: str) -> str:
    return "".join((ROOT / relative_path).read_text(encoding="utf-8").split())


def test_deploy_scripts_fall_back_to_invocation_path_when_script_root_is_empty():
    for relative_path in LOCATION_AWARE_DEPLOY_SCRIPTS:
        text = (ROOT / relative_path).read_text(encoding="utf-8")
        compact = compact_script(relative_path)

        assert text.count("$PSScriptRoot") == 1, relative_path
        assert "$scriptDirectory=$PSScriptRoot" in compact, relative_path
        assert "$MyInvocation.MyCommand.Path" in compact, relative_path
        assert "Split-Path(Split-Path$PSScriptRoot" not in compact, relative_path


def test_project_root_defaults_resolve_after_the_invocation_fallback():
    for relative_path in (
        "deploy/local/Enable-LanAgents.ps1",
        "deploy/local/Install-ThisPC.ps1",
    ):
        compact = compact_script(relative_path)

        assert "[string]$ProjectRoot=''" in compact, relative_path
        assert "if(-not$ProjectRoot){" in compact, relative_path
        assert "$ProjectRoot=(Resolve-Path(Join-Path$scriptDirectory'..\\..')).Path" in compact, relative_path


def test_http_error_points_to_the_lan_tls_setup_command():
    text = (ROOT / "deploy/windows/Setup-FileGuard.ps1").read_text(encoding="utf-8")

    assert (
        'run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File '
        ".\\deploy\\local\\Enable-LanAgents.ps1 -AgentHost YOUR_PC_LAN_IP_OR_NAME "
        '-AllowedClientNetworks YOUR_APPROVED_CLIENT_IP_OR_SUBNET" first'
    ) in text
    assert "then use the printed https:// address" in text


def test_agent_task_bypasses_execution_policy_and_failed_start_is_an_error():
    text = (ROOT / "deploy/windows/Setup-FileGuard.ps1").read_text(encoding="utf-8")

    assert "$arguments = '-NoProfile -ExecutionPolicy Bypass -NonInteractive -File" in text
    assert "Get-ScheduledTaskInfo -TaskName $taskName" in text
    assert "$installStep = 'copy the agent program'" in text
    assert "FileGuard setup failed while trying to ${installStep}" in text
    assert "$failureStep = if (Test-Path (Join-Path $stateDir 'key.txt'))" in text
    assert "'agent enrollment'" in text
    assert "FileGuard agent is installed but did not start" not in text
    assert "check the PowerShell script execution policy" in text


def test_windows_powershell_tls_failure_names_the_strong_crypto_fix():
    setup = (ROOT / "deploy/windows/Setup-FileGuard.ps1").read_text(encoding="utf-8")
    caddyfile = (ROOT / "deploy/containers/Caddyfile.local").read_text(encoding="utf-8")

    assert "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12" in setup
    assert "[System.Net.WebExceptionStatus]::SecureChannelFailure" in setup
    assert "SchUseStrongCrypto" in setup
    assert "SystemDefaultTlsVersions" in setup
    assert "protocols tls1.2 tls1.3" in caddyfile
    assert "key_type rsa2048" in caddyfile
    assert "default_sni {$LOCAL_AGENT_HOSTNAME}" in caddyfile


def test_lan_gateway_recreates_and_clears_changed_certificate_cache():
    path = ROOT / "deploy/local/Enable-LanAgents.ps1"
    text = path.read_text(encoding="utf-8-sig")

    assert "$env:LOCAL_AGENT_HOSTNAME=$AgentHost" in text
    assert "--force-recreate lan-gateway" in text
    assert "volume rm $certificateVolume" in text
    assert "CertificateKeyType=$certificateKeyType" in text
    assert "Test-LanGatewayTls" in text
    assert "Schannel/LSA" in text
    assert "لم يستطع Windows إكمال اتصال TLS" in text
    assert "--ssl-no-revoke" in text
    assert "CRYPT_E_NO_REVOCATION_CHECK" in text
    assert "treating that result as a pass" in text
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_lan_docs_explain_private_ca_revocation_behavior():
    text = (ROOT / "docs/LOCAL-WINDOWS.md").read_text(encoding="utf-8")

    assert "private and publishes no CRL or OCSP endpoint by design" in text
    assert "CRYPT_E_NO_REVOCATION_CHECK" in text
    assert "not a gateway failure" in text
    assert "curl.exe --ssl-no-revoke" in text
    assert "do not use that option for public internet sites" in text
