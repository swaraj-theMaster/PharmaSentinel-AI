# Stage 14: create the PRIVATE Android release-signing key (run ONCE, by the project owner, in their own PowerShell window).
#   scripts\android-create-keystore.ps1 [-KeyDir <private folder>]
# * keytool (from the installed JDK) asks for the password itself, hidden. The password is never written to a file,
#   never passed on a command line and never shown to anyone. Write it down / store it in your own password manager.
# * The keystore is created OUTSIDE the project (default: %USERPROFILE%\PharmaSentinelPrivate\android) and its
#   file permissions are limited to your Windows account. Never commit, upload or share it.
# * Every future update of the app MUST be signed with this same key and keep the package name com.pharmasentinel.ai,
#   otherwise Android refuses to install the update over the old app.
param([string]$KeyDir = (Join-Path $env:USERPROFILE 'PharmaSentinelPrivate\android'))
$ErrorActionPreference = 'Stop'
$keytool = Join-Path $env:JAVA_HOME 'bin\keytool.exe'
if (-not (Test-Path $keytool)) { $keytool = (Get-Command keytool -ErrorAction Stop).Source }
New-Item -ItemType Directory -Force $KeyDir | Out-Null
$ks = Join-Path $KeyDir 'pharmasentinel-release.p12'
if (Test-Path $ks) { throw "A keystore already exists at $ks - it is NEVER replaced (that would break app updates)." }

Write-Host 'keytool will now ask for a NEW keystore password (twice). It is not shown while you type.' -ForegroundColor Cyan
Write-Host 'Use at least 12 characters. Keep it safe: it cannot be recovered.' -ForegroundColor Cyan
& $keytool -genkeypair -v -storetype PKCS12 -keystore $ks -alias pharmasentinel -keyalg RSA -keysize 4096 -validity 10000 `
  -dname 'CN=PharmaSentinel AI, OU=Academic Prototype, O=PharmaSentinel AI Team, C=IN'
if ($LASTEXITCODE -or -not (Test-Path $ks)) { throw 'keytool did not create the keystore.' }

# only the current Windows user (and SYSTEM / Administrators for backup) may read the private files
foreach ($p in @($KeyDir, $ks)) {
  icacls $p /inheritance:r /grant:r "${env:USERNAME}:(F)" 'SYSTEM:(F)' 'Administrators:(F)' | Out-Null
}
Write-Host "[ok] Keystore created: $ks (alias pharmasentinel). Back it up to a private USB drive or your own private cloud." -ForegroundColor Green
Write-Host '     Next: scripts\android-build-release.ps1' -ForegroundColor Green
