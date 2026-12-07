# Saves a verified copy of the STOPPED chain data + contract manifest to blockchain\backups\latest
# (previous copy kept as blockchain\backups\previous). Refuses while nodes run.
. "$PSScriptRoot\common.ps1"
if (-not (Save-BlockchainData)) { Fail 'Backup failed or refused (stop the nodes first: scripts\blockchain-stop.ps1).' }
