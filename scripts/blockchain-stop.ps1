# Stops the Besu nodes gracefully (CTRL+C to each JVM, database closed cleanly) and saves a verified
# copy of the chain data. Prefer scripts\stop-all.ps1, which also quiesces the backend first.
param([switch]$NoBackup)
. "$PSScriptRoot\common.ps1"
if (Invoke-BesuNet @('stop')) { Fail 'A node did not stop cleanly - no copy taken.' }
if (-not $NoBackup -and -not (Save-BlockchainData)) { Fail 'Backup verification failed; the previous copy is unchanged.' }
