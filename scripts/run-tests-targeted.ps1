# Stage 13: run SELECTED backend tests on the isolated TEST emulators (same isolation as run-tests.ps1).
#   scripts\run-tests-targeted.ps1 tests\test_stage13_hardening.py
#   scripts\run-tests-targeted.ps1 tests\test_api.py -k register
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$PytestArgs)
. "$PSScriptRoot\common.ps1"
Assert-Setup
$null = Use-Java
foreach ($v in 'GOOGLE_APPLICATION_CREDENTIALS', 'CHAIN_WRITER_AUTHORITY_FILE', 'PRIVATE_STORAGE_DIR', 'FIREBASE_DATABASE_URL') {
  Remove-Item "Env:$v" -ErrorAction SilentlyContinue
}
Set-EmulatorEnv -Test
$testTmp = Join-Path $FirebaseDir '.test-tmp'
New-Item -ItemType Directory -Force $testTmp | Out-Null
$oldTemp, $oldTmp = $env:TEMP, $env:TMP
$env:TEMP = $testTmp; $env:TMP = $testTmp
Push-Location $FirebaseDir
try {
  $quoted = ($PytestArgs | ForEach-Object { if ($_ -match '^tests[\\/]') { "`"$Backend\$_`"" } else { "`"$_`"" } }) -join ' '
  $cmd = "`"$Python`" -m pytest $quoted -q -c `"$Backend\pytest.ini`" --rootdir `"$Backend`""
  & $FirebaseCli emulators:exec --config firebase.test.json --project $ProjectId --only 'auth,firestore,database,storage' $cmd
  if ($LASTEXITCODE) { Fail 'Selected tests failed.' }
} finally {
  Pop-Location
  $env:TEMP, $env:TMP = $oldTemp, $oldTmp
}
Write-Host "`nSelected tests passed." -ForegroundColor Green
