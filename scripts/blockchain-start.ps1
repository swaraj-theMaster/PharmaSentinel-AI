# Starts the local Besu QBFT network (4 validators, 127.0.0.1 only). start-all.ps1 does this for you.
. "$PSScriptRoot\common.ps1"
if (-not (Test-BlockchainNetwork)) { Fail 'No network yet - run scripts\blockchain-setup.ps1 once.' }
if (Invoke-BesuNet @('start')) { Fail 'Could not start the nodes.' }
if (Invoke-BesuNet @('wait-ready', '--min-nodes', '3', '--timeout', '180')) { Fail 'No blocks yet (see blockchain\network-data\node*\besu.log).' }
