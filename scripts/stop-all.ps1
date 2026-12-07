# Stops the development services safely (coordinated Firebase + blockchain save):
#   0. asks the backend to QUIESCE (Stage 8): new changes are refused, the truck
#      simulation stops writing and the ledger worker finishes the blockchain
#      transaction in flight (pending events stay pending - nothing is lost);
#      then the backend is stopped. Moving trucks come back PAUSED after the next start;
#   1. saves the emulator data to firebase\emulator-data and VERIFIES it
#      (database records incl. the ledger queue, logins and every uploaded document file);
#   2. stops the Besu nodes GRACEFULLY (CTRL+C to each JVM - the chain database is closed
#      cleanly) and saves a VERIFIED copy of the chain data + contract manifest
#      (blockchain\backups\latest; the previous good copy is kept if verification fails);
#   2b. (Stage 9) saves a VERIFIED copy of the ML model store (backend\ml\model-backups\latest);
#   3. stops ONLY the processes listening on this project's development ports
#      (emulators, FastAPI, Flutter web server, offline build server 7358) - nothing else is touched.
# If saving fails, NOTHING is stopped (so no data is lost) unless you add -Force.
#   scripts\stop-all.ps1            -> save + verify, then stop
#   scripts\stop-all.ps1 -Force     -> stop even if saving failed (unsaved changes are lost)
#   scripts\stop-all.ps1 -NoExport  -> stop without saving
param([switch]$NoExport, [switch]$Force)
. "$PSScriptRoot\common.ps1"

$allowed = 'java', 'node', 'python', 'python3', 'dart', 'dartvm', 'dartaotruntime', 'flutter_tester', 'uvicorn'
function Stop-PortOwner([int]$port) {
  $n = 0
  $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
  foreach ($pid2 in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
    $proc = Get-Process -Id $pid2 -ErrorAction SilentlyContinue
    if (-not $proc) { continue }
    if ($allowed -contains $proc.ProcessName.ToLower()) {
      Stop-Process -Id $pid2 -Force -Confirm:$false
      Write-Ok "Stopped $($proc.ProcessName) (pid $pid2) on port $port"
      $n++
    } else {
      Write-Warn2 "Port $port is used by '$($proc.ProcessName)' (pid $pid2) - not ours, left running."
    }
  }
  return $n
}

# Stage 6: quiesce the simulation engine (it lives in the backend) before saving.
$backendPort = $Ports['FastAPI backend']
$stopped = 0
if (Test-Port $backendPort) {
  Write-Step 'Quiescing the backend (no new changes; simulation and ledger worker stop safely)'
  $tokenFile = Join-Path $Backend '.runtime\quiesce.token'
  if (Test-Path $tokenFile) {
    try {
      $q = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/internal/quiesce' -Method Post -TimeoutSec 90 `
        -Headers @{ 'X-Quiesce-Token' = (Get-Content $tokenFile -Raw).Trim() }
      Write-Ok "Writes refused; simulation stopped=$($q.simulationStopped); ledger transaction in flight=$(if ($q.ledger) { $q.ledger.inflight } else { 'n/a' })"
    } catch { Write-Warn2 "Quiesce request failed ($($_.Exception.Message)) - stopping the backend anyway (recovery on the next start)." }
  }
  Write-Step 'Stopping the backend'
  $stopped += Stop-PortOwner $backendPort
  for ($i = 0; $i -lt 20 -and (Test-Port $backendPort); $i++) { Start-Sleep -Milliseconds 250 }
}

if (-not $NoExport -and (Test-Port 4400) -and (Test-Path $FirebaseCli)) {
  Write-Step 'Saving and verifying emulator data'
  $saved = Save-EmulatorData
  if (-not $saved -and -not $Force) {
    Write-Host "`nThe emulators were NOT stopped, because the data could not be saved completely." -ForegroundColor Red
    Write-Host 'Only the backend was stopped (so the simulation could not change data during the save).' -ForegroundColor Yellow
    Write-Host 'Start it again with scripts\start-backend.ps1, or retry scripts\stop-all.ps1.' -ForegroundColor Yellow
    exit 1
  }
  if (-not $saved) { Write-Warn2 '-Force: stopping anyway. Changes since the last successful save are lost.' }
}

if (Test-BlockchainNetwork) {
  Write-Step 'Stopping the Besu nodes gracefully and saving the chain data (verified)'
  if (Invoke-BesuNet @('stop')) {
    Write-Host '[X] A Besu node did not stop cleanly. No copy was taken (never copy a running chain database).' -ForegroundColor Red
    if (-not $Force) { exit 1 }
  } elseif (-not $NoExport) {
    if (-not (Save-BlockchainData)) {
      Write-Host '[X] The blockchain copy could not be verified. The previous good copy (blockchain\backups\latest) is unchanged; the live chain data on disk is intact.' -ForegroundColor Red
      if (-not $Force) { exit 1 }
    }
  }
}

if (-not $NoExport -and (Test-Path $Python)) {
  # Stage 9: verified copy of the trusted ML model store (checksums checked before and after copying).
  Write-Step 'Saving a verified copy of the ML models (backend\ml\model-backups\latest)'
  $env:PYTHONIOENCODING = 'utf-8'
  Push-Location $Backend
  try { & $Python -m ml backup | Out-Null; if ($LASTEXITCODE) { Write-Warn2 'Model copy failed verification - the previous good copy is unchanged (models themselves are untouched).' } else { Write-Ok 'Model store copied and verified' } }
  finally { Pop-Location }
}

Write-Step 'Stopping services'
$ports = @($Ports.Values) + @($WebPort, $OfflineWebPort, 4500, 9150)   # Stage 11: also the offline build server
foreach ($port in $ports) { $stopped += Stop-PortOwner $port }
if ($stopped -eq 0) { Write-Ok 'Nothing was running.' }
Write-Host "`nDone. Start again with scripts\start-all.ps1 (your data will be loaded back)." -ForegroundColor Green
