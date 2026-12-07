# Loads demo data into the RUNNING development emulators.
#   scripts\seed-database.ps1             -> load the baseline only if the database is empty (safe)
#   scripts\seed-database.ps1 -Status     -> show what is loaded
#   scripts\seed-database.ps1 -Validate   -> check the live data (IDs, relationships, cartons, ...)
# To REPLACE existing data use scripts\reset-demo-data.ps1 (asks for confirmation).
param([switch]$Status, [switch]$Validate)
. "$PSScriptRoot\common.ps1"
Assert-Setup
Assert-DevEmulators
Set-EmulatorEnv
Push-Location $Backend
try {
  if ($Status)       { & $Python -m seed status }
  elseif ($Validate) { & $Python -m seed validate }
  else               { & $Python -m seed ensure }
  $code = $LASTEXITCODE
} finally { Pop-Location }
exit $code
