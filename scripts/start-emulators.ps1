# Starts the Firebase Local Emulator Suite (Auth, Firestore, Realtime Database,
# Storage, Emulator UI) for project demo-pharmasentinel-ai, on 127.0.0.1 only.
#
# Persistence: data is imported from firebase\emulator-data when it exists and
# exported back there when the emulators stop (Ctrl+C in this window, or
# scripts\stop-all.ps1 which exports first). Closing the window with the X
# button skips the export - use stop-all.ps1 instead.
. "$PSScriptRoot\common.ps1"
Assert-Setup
$null = Use-Java
if (Test-Port 8080) { Write-Warn2 'Something already listens on port 8080 - the emulators may already be running.' }
Push-Location $FirebaseDir
try {
  $import = @()
  if (Test-Path (Join-Path $EmulatorData 'firebase-export-metadata.json')) {
    $import = @("--import=$EmulatorData")
    Write-Ok "Loading saved data from $EmulatorData"
  } else {
    Write-Warn2 'No saved data yet - the database starts empty (start-all.ps1 seeds it once).'
  }
  & $FirebaseCli emulators:start --project $ProjectId --only 'auth,firestore,database,storage' @import "--export-on-exit=$EmulatorData"
} finally { Pop-Location }
