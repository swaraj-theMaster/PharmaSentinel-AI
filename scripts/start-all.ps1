# Starts everything in the right order, each in its own window:
#   1. Firebase emulators   2. demo data (only if the database is empty)
#   3. local Besu blockchain (Stage 8: 4 QBFT validators, contract deployed once by blockchain-setup)
#   4. FastAPI backend (+ ledger worker)   5. Flutter app in Chrome (Emulator/API mode)
# Run:  powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1
param([switch]$NoFrontend)
. "$PSScriptRoot\common.ps1"
Assert-Setup
$null = Use-Java

Write-Step '1/5  Firebase emulators'
if (Test-Port 8080) { Write-Ok 'Already running' }
else {
  Open-Window 'PharmaSentinel - Firebase emulators' (Join-Path $PSScriptRoot 'start-emulators.ps1')
  foreach ($p in @(@(8080, 'Firestore'), @(9099, 'Auth'), @(9000, 'Realtime Database'), @(9199, 'Storage'), @(4000, 'Emulator UI'))) {
    if (-not (Wait-Port $p[0] $p[1] 180)) {
      Fail "The $($p[1]) emulator did not start. Look at the 'Firebase emulators' window for the error (Java missing? port in use?)."
    }
  }
}

Write-Step '2/5  Demo data'
Set-EmulatorEnv
Push-Location $Backend
try {
  & $Python -m seed ensure; if ($LASTEXITCODE) { Fail 'Seeding failed (see above).' }
  # Stage 4: document records and their files in the Storage emulator must agree.
  & $Python -m seed storage-check
  if ($LASTEXITCODE) { Write-Warn2 'Some document files are missing or damaged (see above). The app still starts; affected documents show "file missing".' }
} finally { Pop-Location }

Write-Step '3/5  Local blockchain (Hyperledger Besu, QBFT, 4 validators)'
$ledgerNote = $null
if (-not (Test-BlockchainInstalled) -or -not (Test-BlockchainNetwork) -or -not (Test-Path $BesuManifest)) {
  $ledgerNote = 'The local blockchain is not set up yet (run scripts\blockchain-setup.ps1 once). The app works; blockchain evidence stays "pending".'
  Write-Warn2 $ledgerNote
} elseif (Test-Port 8545) { Write-Ok 'Already running' }
else {
  if (Invoke-BesuNet @('start')) { Fail 'The Besu nodes could not be started (see blockchain\network-data\node*\besu.log).' }
  if (Invoke-BesuNet @('wait-ready', '--min-nodes', '3', '--timeout', '180')) {
    Write-Warn2 'Besu is not producing blocks yet. The app starts anyway; evidence is anchored when the network is ready.'
  }
}
if (-not $ledgerNote) {
  # Stage 8 historical migration: additive and repeat-safe (a marker document makes later runs no-ops).
  Push-Location $Backend
  try { Set-LedgerEnv; & $Python -m app.chain.migration | Out-Null; if ($LASTEXITCODE) { Write-Warn2 'Ledger migration reported a problem.' } else { Write-Ok 'Ledger migration checked (additive, runs once)' } }
  finally { Pop-Location }
}

Write-Step '4/5  FastAPI backend (+ ledger worker)'
if (Test-Port 8000) { Write-Ok 'Already running' }
else {
  Open-Window 'PharmaSentinel - FastAPI backend' (Join-Path $PSScriptRoot 'start-backend.ps1')
  if (-not (Wait-Port 8000 'FastAPI backend' 60)) { Fail "The backend did not start. Look at the 'FastAPI backend' window." }
}
try {
  $s = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/system/status' -TimeoutSec 10
  Write-Ok "Backend talks to project $($s.projectId), seed $($s.seedVersion)"
} catch { Fail "The backend answered with an error: $($_.Exception.Message)" }

if (-not $NoFrontend) {
  Write-Step '5/5  Flutter app (Chrome, Emulator/API mode) - the first build takes about a minute'
  Open-Window 'PharmaSentinel - Flutter app' (Join-Path $PSScriptRoot 'start-frontend.ps1')
}

Write-Host @"

Everything is starting. Useful addresses:
  App (Chrome)        http://localhost:$WebPort
  Emulator UI         http://127.0.0.1:4000   (see users, Firestore data, password-reset links)
  API documentation   http://127.0.0.1:8000/docs
  Blockchain explorer (regulator)  http://localhost:$WebPort/#/regulator/ledger   (Besu RPC 127.0.0.1:8545, local only)
Demo logins: manufacturer@demo.example, warehouse@demo.example, driver@demo.example,
  distributor@demo.example, pharmacy@demo.example, regulator@demo.example, driver2..driver6@demo.example
  password for all of them: DemoOnly123!   (local demo only)
Stop everything safely (data is saved first):  scripts\stop-all.ps1
"@ -ForegroundColor Green
