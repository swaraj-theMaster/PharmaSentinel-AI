# One-time setup: Python environment, local Firebase CLI, Flutter packages.
# Run:  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
. "$PSScriptRoot\common.ps1"

Write-Step 'Checking the tools on this computer'
$py = $null
foreach ($v in '3.13', '3.12', '3.11', '3.10') {
  & py "-$v" --version *> $null
  if ($LASTEXITCODE -eq 0) { $py = $v; break }
}
if (-not $py) { Fail 'Python 3.10+ was not found. Install Python 3.13 from https://www.python.org/downloads/ and run this again.' }
Write-Ok "Python $py"
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Fail 'Node.js was not found. Install the LTS version from https://nodejs.org and run this again.' }
Write-Ok "Node.js $(node --version)"
if (-not (Get-Command flutter -ErrorAction SilentlyContinue)) { Fail 'Flutter was not found on PATH.' }
Write-Ok 'Flutter found'
$java = Use-Java
Write-Ok "Java: $java"

Write-Step "Creating the Python virtual environment (backend\.venv, Python $py)"
if (-not (Test-Path $Python)) { & py "-$py" -m venv $Venv; if ($LASTEXITCODE) { Fail 'Could not create the virtual environment.' } }
& $Python -m pip install --quiet --upgrade pip
& $Python -m pip install --quiet -r (Join-Path $Backend 'requirements.txt')
if ($LASTEXITCODE) { Fail 'pip could not install backend\requirements.txt (check the internet connection).' }
Write-Ok 'Backend packages installed'

Write-Step 'Installing the project-local Firebase CLI (tools\firebase, pinned version)'
Push-Location (Join-Path $Root 'tools\firebase')
try {
  if (Test-Path 'package-lock.json') { npm ci --no-fund --no-audit } else { npm install --no-fund --no-audit }
  if ($LASTEXITCODE) { Fail 'npm could not install the Firebase CLI.' }
} finally { Pop-Location }
Write-Ok "Firebase CLI $(& $FirebaseCli --version)"

Write-Step 'Getting Flutter packages'
Push-Location $Frontend
try { flutter pub get | Out-Null; if ($LASTEXITCODE) { Fail 'flutter pub get failed.' } } finally { Pop-Location }
Write-Ok 'Flutter packages ready'

Write-Step 'Stage 9: local OCR engine (Tesseract)'
if (Test-Path $Tesseract) { Write-Ok 'Tesseract found in tools\tesseract' }
else { Write-Warn2 'Tesseract is not set up yet - automatic OCR stays off until you run scripts\ocr-setup.ps1' }

Write-Host "`nSetup finished. Next: scripts\start-all.ps1" -ForegroundColor Green
