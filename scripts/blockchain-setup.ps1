# Stage 8 - one-time setup of the LOCAL blockchain (free, no accounts, no cryptocurrency):
#   1. downloads the official Hyperledger Besu and Foundry release archives (HTTPS, GitHub release
#      assets - no git) unless already present, and checks their published SHA-256 checksums;
#   2. unpacks them into tools\besu and tools\foundry (nothing is installed system-wide);
#   3. compiles the Solidity contract and runs its tests with Foundry (forge);
#   4. creates the private 4-validator QBFT network (keys, genesis, node configs) - only if none exists;
#   5. starts the network, deploys the contract ONCE, then stops it gracefully and saves a verified copy.
# Run:  powershell -ExecutionPolicy Bypass -File scripts\blockchain-setup.ps1
param([switch]$SkipContractTests)
. "$PSScriptRoot\common.ps1"
Assert-Setup
$null = Use-Java
$downloads = Join-Path $Root 'tools\downloads'
New-Item -ItemType Directory -Force $downloads | Out-Null

Write-Step '1/5  Official release archives (checksum-verified)'
foreach ($d in $BlockchainDownloads) {
  $zip = Join-Path $downloads $d.Name
  if (-not (Test-Path $zip)) {
    Write-Host "    downloading $($d.Name) (large; this can take several minutes) ..."
    & curl.exe -sSL --retry 5 -C - -o $zip $d.Url
    if ($LASTEXITCODE) { Fail "Download of $($d.Name) failed. Check the internet connection and run this script again." }
  }
  $hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
  if ($hash -ne $d.Sha256) { Fail "$($d.Name): checksum mismatch ($hash). The file was not used. Delete it and run again." }
  Write-Ok "$($d.Name) SHA-256 matches the published checksum"
}

Write-Step '2/5  Unpacking into tools\ (portable, nothing installed system-wide)'
if (-not (Test-Path (Join-Path $BesuHome 'bin\besu.bat'))) {
  Expand-Archive -Path (Join-Path $downloads $BlockchainDownloads[0].Name) -DestinationPath $BlockchainDownloads[0].Dest -Force
}
if (-not (Test-Path $Forge)) {
  Expand-Archive -Path (Join-Path $downloads $BlockchainDownloads[1].Name) -DestinationPath $FoundryDir -Force
}
if (-not (Get-ChildItem (Join-Path $Root 'tools\jre') -Filter java.exe -Recurse -ErrorAction SilentlyContinue)) {
  Expand-Archive -Path (Join-Path $downloads $BlockchainDownloads[2].Name) -DestinationPath $BlockchainDownloads[2].Dest -Force
}
if (-not (Test-BlockchainInstalled)) { Fail 'Besu, Foundry or the Java 25 runtime is missing after unpacking.' }
$old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
$besuJava = (Get-ChildItem (Join-Path $Root 'tools\jre') -Filter java.exe -Recurse | Select-Object -First 1).FullName
$javaHomeBefore = $env:JAVA_HOME
$env:JAVA_HOME = Split-Path -Parent (Split-Path -Parent $besuJava)   # only for this version check
Write-Ok ("Besu: " + ((& (Join-Path $BesuHome 'bin\besu.bat') --version 2>$null) | Select-Object -First 1) + " (Java 25 runtime in tools\jre)")
$env:JAVA_HOME = $javaHomeBefore
Write-Ok ("Foundry: " + ((& $Forge --version 2>$null) | Select-Object -First 1))
$ErrorActionPreference = $old

Write-Step '3/5  Compile + test the smart contract (Foundry)'
Push-Location $BlockchainDir
$ErrorActionPreference = 'Continue'
try {
  & $Forge build
  if ($LASTEXITCODE) { Fail 'The contract did not compile.' }
  if (-not $SkipContractTests) { & $Forge test -vv; if ($LASTEXITCODE) { Fail 'Contract tests failed.' } }
  & $Python (Join-Path $BlockchainDir 'scripts\export_artifact.py')
} finally { Pop-Location; $ErrorActionPreference = 'Stop' }

Write-Step '4/5  Private QBFT network (4 validators)'
if (Test-BlockchainNetwork) { Write-Ok 'Network already exists - left unchanged.' }
else {
  foreach ($p in ($BesuRpcPorts + $BesuP2pPorts)) { if (Test-Port $p) { Fail "Port $p is in use; the Besu nodes need it." } }
  if (Invoke-BesuNet @('setup')) { Fail 'Network setup failed.' }
}

Write-Step '5/5  Contract deployment (once)'
if (Test-Path $BesuManifest) { Write-Ok "Already deployed (manifest $BesuManifest) - not deployed again." }
else {
  if (Invoke-BesuNet @('start')) { Fail 'Could not start the nodes.' }
  if (Invoke-BesuNet @('wait-ready', '--min-nodes', '3')) { Fail 'The network did not produce blocks.' }
  if (Invoke-BesuNet @('deploy')) { Fail 'Deployment failed.' }
  Write-Step 'Stopping the nodes gracefully and saving a verified copy'
  if (Invoke-BesuNet @('stop')) { Fail 'A node did not stop cleanly.' }
  if (-not (Save-BlockchainData)) { Fail 'The blockchain copy could not be verified.' }
}
Write-Host "`nBlockchain ready. scripts\start-all.ps1 now starts it automatically." -ForegroundColor Green
