# Stage 8 - MANDATORY Besu network tests on an ISOLATED, disposable 4-validator QBFT network
# (chain ID 2026119, RPC 127.0.0.1:18545-18548, data in blockchain\test-network-data).
# Your development chain (blockchain\network-data) is never touched. Uses the isolated Firebase
# TEST emulators like scripts\run-tests.ps1. Tests: consensus, deployment, real application
# transactions with zero fees, unauthorized writers, one validator down, quorum loss + recovery,
# full restart persistence, backup failure + restore, CPU / memory / disk measurements.
# Results: backend\exports\stage8-besu-evidence.json
param([switch]$KeepRunning)
. "$PSScriptRoot\common.ps1"
Assert-Setup
$null = Use-Java
if (-not (Test-BlockchainInstalled)) { Fail 'Run scripts\blockchain-setup.ps1 first (Besu + Foundry).' }
$env:PHARMA_BESU_PROFILE = 'test'
$testNet = Join-Path $BlockchainDir 'test-network-data'
$ErrorActionPreference = 'Continue'
foreach ($p in 18545, 18546, 18547, 18548, 31303, 31304, 31305, 31306) { if (Test-Port $p) { Fail "Port $p is in use." } }
# Disposable test network: recreate it from scratch every run (test data only).
foreach ($d in @($testNet, (Join-Path $BlockchainDir 'test-backups'))) { if (Test-Path $d) { Remove-Item $d -Recurse -Force } }
Get-ChildItem $BlockchainDir -Directory -Filter 'test-network-data.before-restore-*' | Remove-Item -Recurse -Force
Write-Step 'Creating the isolated Besu test network'
if (Invoke-BesuNet @('setup')) { Fail 'Test network setup failed.' }
if (Invoke-BesuNet @('start')) { Fail 'Test network start failed.' }
if (Invoke-BesuNet @('wait-ready', '--min-nodes', '4', '--timeout', '240')) { Fail 'The test network produced no blocks.' }
$failed = $false
try {
  Write-Step 'Besu network tests (pytest -m besu) with temporary Firebase test emulators'
  Set-EmulatorEnv -Test
  $env:PHARMA_BESU_TESTS = '1'
  $testTmp = Join-Path $FirebaseDir '.test-tmp'
  New-Item -ItemType Directory -Force $testTmp | Out-Null
  $oldTemp, $oldTmp = $env:TEMP, $env:TMP
  $env:TEMP = $testTmp; $env:TMP = $testTmp
  Push-Location $FirebaseDir
  try {
    $cmd = "`"$Python`" -m pytest `"$Backend\tests\test_stage8_besu.py`" -v -c `"$Backend\pytest.ini`" --rootdir `"$Backend`""
    & $FirebaseCli emulators:exec --config firebase.test.json --project $ProjectId --only 'auth,firestore,database,storage' $cmd
    if ($LASTEXITCODE) { $failed = $true }
  } finally { Pop-Location; $env:TEMP, $env:TMP = $oldTemp, $oldTmp; Remove-Item Env:PHARMA_BESU_TESTS }
} finally {
  if (-not $KeepRunning) { Write-Step 'Stopping the test network'; $null = Invoke-BesuNet @('stop') }
  Remove-Item Env:PHARMA_BESU_PROFILE
}
if ($failed) { Fail 'Besu network tests failed (see above).' }
Write-Host "`nAll Besu network tests passed. Evidence: backend\exports\stage8-besu-evidence.json" -ForegroundColor Green
