#Requires -RunAsAdministrator
param(
  [Parameter(Mandatory=$true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9.-]*$')][string]$AgentHost,
  [Parameter(Mandatory=$true)][string[]]$AllowedClientNetworks,
  [string]$ProjectRoot=''
)
$ErrorActionPreference='Stop'
if (-not $ProjectRoot) {
  $scriptDirectory=$PSScriptRoot
  if (-not $scriptDirectory -and $MyInvocation.MyCommand.Path) { $scriptDirectory=Split-Path -Parent $MyInvocation.MyCommand.Path }
  if (-not $scriptDirectory) { throw 'Cannot determine the script folder. Run the .ps1 file directly or pass -ProjectRoot.' }
  $ProjectRoot=(Resolve-Path (Join-Path $scriptDirectory '..\..')).Path
}
Set-Location $ProjectRoot
. (Join-Path $ProjectRoot 'deploy\local\Docker-Tools.ps1')
$dockerPath=(Get-FileGuardDockerTools).DockerPath
if (-not $dockerPath) { throw 'Docker CLI was not found. Open Docker Desktop, finish its setup, then retry.' }
$env:Path=(Split-Path -Parent $dockerPath)+';'+$env:Path
if (-not (Test-Path '.env')) { throw 'Run Start-Local.bat first.' }
$env:LOCAL_AGENT_HOSTNAME=$AgentHost
$marker=Join-Path $ProjectRoot '.local\compose-project.txt'
$projectName=if (Test-Path $marker) {(Get-Content $marker -Raw).Trim()} else {'nile-local-pc'}
if ($projectName -notin @('nile-local-pc','nile-local-demo')) { throw 'Unexpected local project identity.' }
$compose=@('compose','-p',$projectName,'-f','docker-compose.yml','-f','compose.local.yml','-f','compose.local-lan.yml')
$lanConfigPath=Join-Path $ProjectRoot '.local\lan-config.json'
$certificateKeyType='rsa2048'
$previousConfig=$null
if (Test-Path $lanConfigPath) {
  try { $previousConfig=Get-Content $lanConfigPath -Raw | ConvertFrom-Json } catch { $previousConfig=$null }
}
$clearCertificateCache=(-not $previousConfig) -or ([string]$previousConfig.CertificateKeyType -ne $certificateKeyType) -or ([string]$previousConfig.Host -ne $AgentHost)
if ($clearCertificateCache) {
  & $dockerPath @compose rm -sf lan-gateway | Out-Null
  if ($LASTEXITCODE -ne 0) { throw 'Could not stop the old LAN HTTPS gateway before replacing its certificate.' }
  $certificateVolume="${projectName}_local_caddy_data"
  & $dockerPath volume inspect $certificateVolume > $null 2>&1
  if ($LASTEXITCODE -eq 0) {
    & $dockerPath volume rm $certificateVolume | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not clear the cached Caddy certificate volume $certificateVolume." }
  }
}
& $dockerPath @compose up -d --no-build --force-recreate lan-gateway
if ($LASTEXITCODE -ne 0) { throw 'The LAN HTTPS gateway could not start. Check whether TCP 8443 is already in use.' }
$root=Join-Path $ProjectRoot '.local\console-root-ca.crt'
$certificate=$null
for ($attempt=0;$attempt -lt 15;$attempt++) {
  $certificate=& $dockerPath @compose exec -T lan-gateway cat /data/caddy/pki/authorities/local/root.crt 2>$null
  if ($LASTEXITCODE -eq 0 -and ($certificate -join "`n") -match 'BEGIN CERTIFICATE') { break }
  Start-Sleep -Seconds 2
}
if ($LASTEXITCODE -ne 0) { throw 'The gateway started, but its public root certificate is not ready. Inspect its logs.' }
$certificate | Set-Content $root -Encoding ASCII
# The rule is pinned to the address the gateway listens on and to the networks an administrator
# named. A rule with no local address follows the machine onto every interface it later acquires,
# and an "any" client range would publish the console to whatever network this PC joins next.
$bindIp=$null
if (-not [Net.IPAddress]::TryParse($AgentHost,[ref]$bindIp)) {
  $resolved=@(Resolve-DnsName -Name $AgentHost -Type A -ErrorAction Stop | Where-Object { $_.IPAddress } | ForEach-Object { [Net.IPAddress]::Parse($_.IPAddress) })
  if ($resolved.Count -eq 0) { throw "Cannot resolve $AgentHost to an IPv4 address for the firewall rule. Pass the server LAN address instead." }
  $bindIp=$resolved[0]
}
$trustedNetworks=@()
foreach ($network in $AllowedClientNetworks) {
  if ($network -notmatch '^\d{1,3}(\.\d{1,3}){3}(/\d{1,2})?$') { throw "AllowedClientNetworks must be IPv4 addresses or CIDR ranges; got '$network'." }
  $parts=$network.Split('/')
  $bits=if ($parts.Count -eq 2) { [int]$parts[1] } else { 32 }
  if ($bits -lt 8) { throw "Refusing '$network': a client range wider than /8 is not a trusted network." }
  if ([Net.IPAddress]::Parse($parts[0]).Equals([Net.IPAddress]::Any)) { throw "Refusing '$network': it allows every client address." }
  $trustedNetworks+=$network
}
$ruleName='NileHope-Local-Agent-HTTPS'
$existing=Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue
if ($existing) {
  $existing | Get-NetFirewallAddressFilter | Set-NetFirewallAddressFilter -LocalAddress $bindIp.IPAddressToString -RemoteAddress $trustedNetworks
}
else {
  New-NetFirewallRule -Name $ruleName -DisplayName 'Nile of Hope Local Agent HTTPS' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8443 -LocalAddress $bindIp.IPAddressToString -RemoteAddress $trustedNetworks -Profile Any | Out-Null
}
@{Host=$AgentHost;LocalAddress=$bindIp.IPAddressToString;AllowedClientNetworks=$trustedNetworks;CertificateKeyType=$certificateKeyType} | ConvertTo-Json | Set-Content $lanConfigPath -Encoding UTF8
Write-Host "Agent URL: https://${AgentHost}:8443"
Write-Host "Public CA certificate: $root . Copy only this certificate to clients and trust it before enrolling."
Write-Host 'No file-share permissions, DNS records or endpoint restrictions were changed. The HTTP UI and MySQL remain loopback-only.'
function Test-LanGatewayTls([string]$HostName) {
  $client=New-Object System.Net.Sockets.TcpClient
  $tlsStream=$null
  try {
    $connect=$client.BeginConnect($HostName,8443,$null,$null)
    if (-not $connect.AsyncWaitHandle.WaitOne(10000)) { throw 'The LAN gateway did not accept TCP 8443 within 10 seconds.' }
    $client.EndConnect($connect)
    # This probe tests the Schannel TLS stack only. Trust validation is done separately,
    # and the private Caddy CA has no CRL/OCSP endpoint to check.
    $validator=[System.Net.Security.RemoteCertificateValidationCallback]{ param($sender,$certificate,$chain,$errors) $true }
    $tlsStream=New-Object System.Net.Security.SslStream($client.GetStream(),$false,$validator)
    $tlsStream.AuthenticateAsClient($HostName,$null,[System.Security.Authentication.SslProtocols]::Tls12,$false)
  } finally {
    if ($tlsStream) { $tlsStream.Dispose() }
    $client.Close()
  }
}
try {
  Test-LanGatewayTls $AgentHost
} catch {
  if ($_.Exception.Message -match 'CRYPT_E_NO_REVOCATION_CHECK|revocation') {
    Write-Host 'TLS reached the private LAN gateway. Windows could not check revocation because this private CA has no CRL/OCSP endpoint; treating that result as a pass.'
  } else {
    Write-Host "لم يستطع Windows إكمال اتصال TLS مع بوابة LAN على ${AgentHost}:8443."
    throw "TLS handshake failed before certificate trust was checked. Test from another approved PC with: curl.exe -v --ssl-no-revoke --noproxy `"*`" https://${AgentHost}:8443/healthz. If that succeeds, repair Schannel/LSA on this PC; if it fails, inspect the lan-gateway logs. Windows error: $($_.Exception.Message)"
  }
}
Write-Host 'The private LAN CA publishes no CRL/OCSP by design. A curl/Schannel CRYPT_E_NO_REVOCATION_CHECK result after a completed handshake is a pass; use curl.exe --ssl-no-revoke for this private endpoint only.'
