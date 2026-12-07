# Stage 9: puts the free, open-source OCR engine Tesseract 5.4.0 into tools\tesseract (portable copy,
# nothing is installed system-wide, no account needed). Source: the UB Mannheim Windows build published on
# GitHub. The download is checked against a pinned SHA-256 checksum before anything is extracted.
# Needs 7-Zip (https://www.7-zip.org) to unpack the installer without running it.
# Run:  powershell -ExecutionPolicy Bypass -File scripts\ocr-setup.ps1
. "$PSScriptRoot\common.ps1"

$Url    = 'https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe'
$Sha256 = 'C885FFF6998E0608BA4BB8AB51436E1C6775C2BAFC2559A19B423E18678B60C9'
$Size   = 50175248

if (Test-Path $Tesseract) {
  Write-Ok "Tesseract is already in tools\tesseract: $((& $Tesseract --version 2>&1 | Select-Object -First 1))"
  exit 0
}
$SevenZip = @('C:\Program Files\7-Zip\7z.exe', 'C:\Program Files (x86)\7-Zip\7z.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $SevenZip) { Fail '7-Zip was not found. Install it from https://www.7-zip.org and run this again.' }

$tmp = Join-Path $env:TEMP ('tesseract-dl-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $tmp | Out-Null
$exe = Join-Path $tmp 'tesseract-setup.exe'
try {
  Write-Step 'Downloading Tesseract 5.4.0 (about 50 MB)'
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  Invoke-WebRequest -Uri $Url -OutFile $exe -UseBasicParsing
  $len = (Get-Item $exe).Length
  $hash = (Get-FileHash $exe -Algorithm SHA256).Hash
  if ($len -ne $Size -or $hash -ne $Sha256) { Fail "Checksum mismatch (size $len, SHA-256 $hash). The file was NOT used." }
  Write-Ok 'SHA-256 checksum matches the pinned value'
  Write-Step 'Extracting into tools\tesseract (the installer is not run)'
  & $SevenZip x $exe "-o$TesseractDir" -y | Out-Null
  if ($LASTEXITCODE) { Fail '7-Zip could not extract the installer.' }
  if (-not (Test-Path (Join-Path $TesseractDir 'tessdata\eng.traineddata'))) { Fail 'English language data is missing after extraction.' }
  Write-Ok "Ready: $((& $Tesseract --version 2>&1 | Select-Object -First 1))"
} finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
