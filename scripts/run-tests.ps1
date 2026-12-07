# Runs every automated test (Stage 8: + Solidity contract tests and Anvil ledger tests).
# The backend tests run against a SEPARATE,
# temporary emulator instance (firebase\firebase.test.json, ports 18080/19099/
# 19000/19199) started and stopped by "firebase emulators:exec", so your demo
# data in the development emulators is never touched.
#   scripts\run-tests.ps1                -> backend (pytest) + Flutter (format, analyze, test)
#   scripts\run-tests.ps1 -BackendOnly   -> backend only
#   scripts\run-tests.ps1 -FrontendOnly  -> Flutter only
param([switch]$BackendOnly, [switch]$FrontendOnly)
. "$PSScriptRoot\common.ps1"
$runBackend = $BackendOnly -or -not $FrontendOnly
$runFrontend = $FrontendOnly -or -not $BackendOnly
$failed = @()

if ($runBackend) {
  # Stage 8: Solidity contract tests (Foundry). The backend tests below also start an isolated
  # Anvil chain for the ledger tests. The real Besu network tests: scripts\blockchain-test-besu.ps1
  if (Test-Path $Forge) {
    Write-Step 'Smart contract tests (forge test)'
    Push-Location $BlockchainDir
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & $Forge test; if ($LASTEXITCODE) { $failed += 'contract tests' } }
    finally { Pop-Location; $ErrorActionPreference = $old }
  } else { Write-Warn2 'Foundry is not installed (scripts\blockchain-setup.ps1) - contract and Anvil ledger tests are skipped.' }
}

if ($runBackend) {
  Assert-Setup
  $null = Use-Java
  Write-Step 'Backend tests (pytest) with temporary test emulators'
  Set-EmulatorEnv -Test
  # The Storage emulator keeps blobs in %TEMP%\firebase\storage and deletes that
  # folder when it exits. Give the test instance its own TEMP so it can never
  # delete the files of development emulators that may be running.
  $testTmp = Join-Path $FirebaseDir '.test-tmp'
  New-Item -ItemType Directory -Force $testTmp | Out-Null
  $oldTemp, $oldTmp = $env:TEMP, $env:TMP
  $env:TEMP = $testTmp; $env:TMP = $testTmp
  Push-Location $FirebaseDir
  try {
    $cmd = "`"$Python`" -m pytest `"$Backend\tests`" -q -c `"$Backend\pytest.ini`" --rootdir `"$Backend`""
    & $FirebaseCli emulators:exec --config firebase.test.json --project $ProjectId --only 'auth,firestore,database,storage' $cmd
    if ($LASTEXITCODE) { $failed += 'backend' }
  } finally {
    Pop-Location
    $env:TEMP, $env:TMP = $oldTemp, $oldTmp
  }
}

if ($runFrontend) {
  Push-Location $Frontend
  # Flutter prints harmless warnings on stderr (e.g. plugin notes). When this script's
  # output is redirected, Windows PowerShell 5.1 would turn them into terminating
  # errors under 'Stop'; the exit codes below decide success instead.
  $ErrorActionPreference = 'Continue'
  try {
    Write-Step 'dart format (check)'
    dart format --output=none --set-exit-if-changed lib test
    if ($LASTEXITCODE) { $failed += 'dart format' }
    Write-Step 'flutter analyze'
    flutter analyze
    if ($LASTEXITCODE) { $failed += 'flutter analyze' }
    Write-Step 'flutter test'
    flutter test
    if ($LASTEXITCODE) { $failed += 'flutter test' }
  } finally { Pop-Location }
}

if ($failed.Count) { Fail ("Failed: " + ($failed -join ', ')) }
Write-Host "`nAll requested tests passed." -ForegroundColor Green
