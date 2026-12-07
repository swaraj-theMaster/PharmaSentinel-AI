# EXPLICIT local reset: wipes the development emulator data (Firestore, Auth,
# Realtime Database, Storage files) and reloads the demo dataset (including
# the sample document files), then saves and verifies it to
# firebase\emulator-data. Every browser session sees the reset.
#   scripts\reset-demo-data.ps1                 -> exact Stage 2 baseline (asks to type RESET)
#   scripts\reset-demo-data.ps1 -Large -Scale 3 -> baseline + larger synthetic test data
#   scripts\reset-demo-data.ps1 -Force          -> no question (for automation)
param([switch]$Large, [int]$Scale = 3, [switch]$Force)
. "$PSScriptRoot\common.ps1"
Assert-Setup
Assert-DevEmulators
Set-EmulatorEnv
if (-not $Force) {
  Write-Host 'This deletes ALL local demo data (orders, batches, logins you registered ...) and reloads the demo dataset.' -ForegroundColor Yellow
  $answer = Read-Host 'Type RESET to continue'
  if ($answer -ne 'RESET') { Write-Host 'Nothing was changed.'; exit 0 }
}
Push-Location $Backend
try {
  if ($Large) { & $Python -m seed load --mode large --scale $Scale --yes } else { & $Python -m seed load --mode baseline --yes }
  if ($LASTEXITCODE) { Fail 'Loading the demo data failed (see above).' }
} finally { Pop-Location }
Write-Step 'Saving the emulator data (so it survives a restart)'
if (-not (Save-EmulatorData)) { Fail 'The reset worked, but saving it failed (see above). The emulators are still running.' }
Write-Ok 'Signed-in browser tabs pick up the reset within a few seconds (or press the refresh button).'
