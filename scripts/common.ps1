# Shared helpers for the PharmaSentinel AI developer scripts (Windows PowerShell 5.1+).
# Dot-source it:  . "$PSScriptRoot\common.ps1"

$ErrorActionPreference = 'Stop'
$Root       = Split-Path -Parent $PSScriptRoot
$Backend    = Join-Path $Root 'backend'
$Frontend   = Join-Path $Root 'frontend'
$FirebaseDir = Join-Path $Root 'firebase'
$Venv       = Join-Path $Backend '.venv'
$Python     = Join-Path $Venv 'Scripts\python.exe'
$FirebaseCli = Join-Path $Root 'tools\firebase\node_modules\.bin\firebase.cmd'
$ProjectId  = 'demo-pharmasentinel-ai'
$EmulatorData = Join-Path $FirebaseDir 'emulator-data'
$WebPort    = 7357
$OfflineWebPort = 7358   # Stage 11: offline release build server (scripts\serve-offline-build.ps1)

# Development ports (firebase/firebase.json). Tests use a separate set (firebase.test.json).
$Ports = [ordered]@{
  'Emulator UI'        = 4000
  'Emulator hub'       = 4400
  'Auth emulator'      = 9099
  'Firestore emulator' = 8080
  'Database emulator'  = 9000
  'Storage emulator'   = 9199
  'FastAPI backend'    = 8000
}

function Write-Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Write-Ok($text)   { Write-Host "    [ok] $text" -ForegroundColor Green }
function Write-Warn2($text){ Write-Host "    [!] $text" -ForegroundColor Yellow }
function Fail($text) {
  Write-Host "`n[X] $text" -ForegroundColor Red
  exit 1
}

function Test-Port([int]$Port) {
  $c = New-Object System.Net.Sockets.TcpClient
  try {
    $iar = $c.BeginConnect('127.0.0.1', $Port, $null, $null)
    $ok = $iar.AsyncWaitHandle.WaitOne(400) -and $c.Connected
    return $ok
  } catch { return $false } finally { $c.Close() }
}

function Wait-Port([int]$Port, [string]$Name, [int]$Seconds = 120) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-Port $Port) { Write-Ok "$Name is ready on 127.0.0.1:$Port"; return $true }
    Start-Sleep -Milliseconds 700
  }
  return $false
}

function Find-Java {
  if ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME 'bin\java.exe'))) { return $env:JAVA_HOME }
  $candidates = @(
    'C:\Program Files\Android\Android Studio\jbr',
    "$env:LOCALAPPDATA\Programs\Android Studio\jbr"
  ) + (Get-ChildItem 'C:\Program Files\Eclipse Adoptium', 'C:\Program Files\Microsoft', 'C:\Program Files\Java' `
        -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'jdk|latest' } | ForEach-Object FullName)
  foreach ($c in $candidates) { if ($c -and (Test-Path (Join-Path $c 'bin\java.exe'))) { return $c } }
  $onPath = Get-Command java -ErrorAction SilentlyContinue
  if ($onPath) { return (Split-Path -Parent (Split-Path -Parent $onPath.Source)) }
  return $null
}

function Use-Java {
  $java = Find-Java
  if (-not $java) {
    Fail ("Java (JDK 21 or newer) was not found. The Firestore, Database and Storage emulators need it.`n" +
          "    Install it once with:  winget install EclipseAdoptium.Temurin.21.JDK`n" +
          "    (or install Android Studio, which includes one), then run this script again.")
  }
  # Only for this PowerShell process - no system settings are changed.
  $env:JAVA_HOME = $java
  $env:PATH = (Join-Path $java 'bin') + ';' + $env:PATH
  return $java
}

function Set-EmulatorEnv([switch]$Test) {
  if ($Test) {
    $env:FIRESTORE_EMULATOR_HOST = '127.0.0.1:18080'; $env:FIREBASE_AUTH_EMULATOR_HOST = '127.0.0.1:19099'
    $env:FIREBASE_DATABASE_EMULATOR_HOST = '127.0.0.1:19000'; $env:FIREBASE_STORAGE_EMULATOR_HOST = '127.0.0.1:19199'
  } else {
    $env:FIRESTORE_EMULATOR_HOST = '127.0.0.1:8080'; $env:FIREBASE_AUTH_EMULATOR_HOST = '127.0.0.1:9099'
    $env:FIREBASE_DATABASE_EMULATOR_HOST = '127.0.0.1:9000'; $env:FIREBASE_STORAGE_EMULATOR_HOST = '127.0.0.1:9199'
  }
  $env:FIREBASE_PROJECT_ID = $ProjectId
  $env:PHARMA_ENV = 'development'
  Remove-Item Env:GOOGLE_APPLICATION_CREDENTIALS -ErrorAction SilentlyContinue
}

function Assert-Setup {
  if (-not (Test-Path $Python))      { Fail "The Python environment is missing. Run scripts\setup.ps1 first." }
  if (-not (Test-Path $FirebaseCli)) { Fail "The local Firebase CLI is missing. Run scripts\setup.ps1 first." }
}

function Assert-DevEmulators {
  foreach ($p in 8080, 9099, 9000, 9199) {
    if (-not (Test-Port $p)) { Fail "The Firebase emulators are not running (port $p). Start them with scripts\start-emulators.ps1 or scripts\start-all.ps1." }
  }
}

function Save-EmulatorData {
  # Saves the running development emulators to firebase\emulator-data, SAFELY
  # (Stage 4 - uploaded document files must never be silently lost):
  #   1. export into a NEW folder (firebase\emulator-data.saving) - the
  #      previous save is not touched;
  #   2. verify it (backend\tools\verify_export.py --live): Firestore, Auth,
  #      Realtime Database AND every Storage file must be there, and every
  #      document file must match the SHA-256 checksum in Firestore;
  #   3. only then replace the old save (kept as firebase\emulator-data.previous).
  # Returns $true only when everything was saved and verified.
  if (-not (Test-Port 4400)) { Write-Warn2 'Emulators are not running - nothing to save.'; return $false }
  $null = Use-Java
  Set-EmulatorEnv
  $saving = "$EmulatorData.saving"
  $previous = "$EmulatorData.previous"
  if (Test-Path $saving) { Remove-Item $saving -Recurse -Force }
  $ok = $false; $why = $null; $report = ''
  # Native tools may write warnings to stderr; with $ErrorActionPreference = 'Stop'
  # Windows PowerShell would turn them into errors, so run them with 'Continue'.
  $oldPref = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    # 1) the documented CLI command; 2) if the CLI cannot find the running hub
    #    (e.g. after a test run removed its locator file), ask the hub directly.
    Push-Location $FirebaseDir
    try { & $FirebaseCli emulators:export $saving --project $ProjectId --force *> $null; $ok = ($LASTEXITCODE -eq 0) } finally { Pop-Location }
    if (-not $ok) {
      try {
        $body = @{ path = $saving; initiatedBy = 'pharmasentinel-scripts'; targets = @('firestore', 'database', 'auth', 'storage') } | ConvertTo-Json
        $null = Invoke-WebRequest -Uri 'http://127.0.0.1:4400/_admin/export' -Method Post -Body $body -ContentType 'application/json' -UseBasicParsing -TimeoutSec 180
        $ok = $true
      } catch { $why = $_.Exception.Message }
    }
    if ($ok) {
      Push-Location $Backend
      try {
        $report = ((& $Python tools\verify_export.py $saving --live 2>&1) | ForEach-Object { "$_" }) -join "`n"
        $ok = ($LASTEXITCODE -eq 0)
      } catch { $ok = $false; $report = $_.Exception.Message } finally { Pop-Location }
    }
  } catch { $ok = $false; $why = $_.Exception.Message }
  finally { $ErrorActionPreference = $oldPref }
  if (-not $ok) {
    if (Test-Path $saving) { Remove-Item $saving -Recurse -Force -ErrorAction SilentlyContinue }
    Write-Host "`n[X] SAVING FAILED - the data was NOT completely saved.$(if ($why) { " ($why)" })" -ForegroundColor Red
    if ($report) { Write-Host $report -ForegroundColor Red }
    Write-Host @"
    What this means:
      * Your previous save in firebase\emulator-data is unchanged.
      * The emulators are still running, so nothing is lost yet - do NOT close their window.
    What to do:
      1. Run scripts\stop-all.ps1 again (it retries the save).
      2. If it keeps failing, open http://127.0.0.1:4000 to check the emulators, and look at the
         'Firebase emulators' window for errors. Only use scripts\stop-all.ps1 -Force if you accept
         losing the changes since the last successful save.
"@ -ForegroundColor Yellow
    return $false
  }
  if (Test-Path $previous) { Remove-Item $previous -Recurse -Force }
  if (Test-Path $EmulatorData) { Move-Item $EmulatorData $previous }
  Move-Item $saving $EmulatorData
  Write-Ok "Saved and verified to $EmulatorData"
  Write-Ok $report.Replace('[ok] ', '')
  return $true
}

function Open-Window([string]$Title, [string]$ScriptPath, [string[]]$ScriptArgs = @()) {
  $argList = @('-NoExit', '-ExecutionPolicy', 'Bypass', '-Command',
    "`$host.UI.RawUI.WindowTitle = '$Title'; & '$ScriptPath' $($ScriptArgs -join ' ')")
  Start-Process powershell.exe -ArgumentList $argList | Out-Null
}

# ------------------------------------------------------------------ Stage 8: local Besu blockchain
$BlockchainDir = Join-Path $Root 'blockchain'
$BesuNet = Join-Path $BlockchainDir 'scripts\besunet.py'
$BesuManifest = Join-Path $BlockchainDir 'deployment\besu-local.json'
$BesuVersion = '26.11.3'
$FoundryVersion = 'v1.10.1'
$BesuHome = Join-Path $Root "tools\besu\besu-$BesuVersion"
$FoundryDir = Join-Path $Root 'tools\foundry'
$Forge = Join-Path $FoundryDir 'forge.exe'
# Official release archives (GitHub release assets, HTTPS) and their published SHA-256 checksums.
$BlockchainDownloads = @(
  @{ Name = "besu-$BesuVersion.zip"; Url = "https://github.com/besu-eth/besu/releases/download/$BesuVersion/besu-$BesuVersion.zip";
     Sha256 = '54edb2bb3bd99bab12e25bf2233b4769d3062c3c04e4d4b7c6670d90a7de09f3'; Dest = (Join-Path $Root 'tools\besu') },
  @{ Name = "foundry_$($FoundryVersion)_win32_amd64.zip"; Url = "https://github.com/foundry-rs/foundry/releases/download/$FoundryVersion/foundry_$($FoundryVersion)_win32_amd64.zip";
     Sha256 = '997c006ff3ba51f685886c1cb4d4a81eae3643b531ede0a1b84b312507f46d8e'; Dest = $FoundryDir },
  # Besu 26.11 needs Java 25: the free Eclipse Temurin 25 runtime (Adoptium, GPLv2 + Classpath Exception),
  # unpacked into tools\jre and used ONLY for Besu (the Firebase emulators keep their Java 21).
  @{ Name = 'OpenJDK25U-jre_x64_windows_hotspot_25.0.5.1_2.zip'; Url = 'https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.5.1%2B2/OpenJDK25U-jre_x64_windows_hotspot_25.0.5.1_2.zip';
     Sha256 = '3260a1b9899f30ac80d737daafc053042c525249f52d066101fbf81d78d73f25'; Dest = (Join-Path $Root 'tools\jre') }
)
$BesuRpcPorts = 8545, 8546, 8547, 8548
$BesuP2pPorts = 30303, 30304, 30305, 30306

function Invoke-BesuNet([string[]]$NetArgs) {
  $null = Use-Java
  $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { & $Python $BesuNet @NetArgs | Out-Host; return [int]$LASTEXITCODE } finally { $ErrorActionPreference = $old }
}

function Test-BlockchainInstalled {
  $jre = Get-ChildItem (Join-Path $Root 'tools\jre') -Filter java.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
  return (Test-Path (Join-Path $BesuHome 'bin\besu.bat')) -and (Test-Path $Forge) -and [bool]$jre
}
function Test-BlockchainNetwork   { return (Test-Path (Join-Path $BlockchainDir 'network-data\genesis.json')) }

function Set-LedgerEnv {
  $env:PHARMA_LEDGER_MODE = 'besu'
  $env:PHARMA_LEDGER_NETWORK = 'besu-local'
  # Failover order: node1, then node2 (all on 127.0.0.1 only).
  $env:PHARMA_LEDGER_RPC_URLS = 'http://127.0.0.1:8545,http://127.0.0.1:8546'
}

function Save-BlockchainData {
  # Nodes must already be stopped (graceful). Verified copy; the previous good copy is kept on failure.
  if (-not (Test-BlockchainNetwork)) { return $true }
  $code = Invoke-BesuNet @('backup')
  return ($code -eq 0)
}

# Stage 9: local OCR engine (Tesseract, portable copy) and the ML/OCR research commands.
$TesseractDir = Join-Path $Root 'tools\tesseract'
$Tesseract    = Join-Path $TesseractDir 'tesseract.exe'

function Assert-Python {
  if (-not (Test-Path $Python)) { Fail 'The Python environment is missing. Run scripts\setup.ps1 first.' }
}

# Runs "python -m <module> <args>" inside backend\ with UTF-8 output; stops on failure.
function Invoke-BackendModule([string]$Module, [string[]]$Arguments) {
  Assert-Python
  $env:PYTHONIOENCODING = 'utf-8'
  Push-Location $Backend
  try {
    & $Python -m $Module @Arguments
    if ($LASTEXITCODE) { Fail "python -m $Module $($Arguments -join ' ') failed (exit $LASTEXITCODE)." }
  } finally { Pop-Location }
}
