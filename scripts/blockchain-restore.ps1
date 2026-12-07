# Restores blockchain\backups\latest (checksums verified). The current data is moved aside, never deleted.
# Restore the matching Firebase save too (firebase\emulator-data) - chain and database belong together.
. "$PSScriptRoot\common.ps1"
if (Invoke-BesuNet @('restore')) { Fail 'Restore failed (are the nodes stopped?).' }
