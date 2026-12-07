# Deploys the PharmaSentinelLedger contract ONCE (refused if the manifest's contract already exists).
. "$PSScriptRoot\common.ps1"
if (Invoke-BesuNet @('deploy')) { Fail 'Deployment refused or failed (see above).' }
