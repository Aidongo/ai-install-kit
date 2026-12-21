[CmdletBinding()]
param(
    [switch]$Reinstall, [switch]$Audit, [switch]$ListBatches, [string]$Restore,
    [ValidateSet('cli-cache','cli-logs','desktop-cache','desktop-logs')][string[]]$Scope,
    [switch]$Rotate, [switch]$Credentials, [switch]$Taipei,
    [ValidateSet('on','off')][string]$Simple,
    [ValidatePattern('^[0-9a-f]{64}$')][string]$Apply
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run this on native Windows, not WSL/macOS.' }
if ($Audit -and $Restore) { throw 'Choose Audit or Restore, not both.' }
$runner = $null
$prefixArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    $runner = (Get-Command py).Source
    $prefixArgs = @('-3')
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $runner = (Get-Command python).Source
}
if (-not $runner) { throw 'Python 3.10+ is required. Install it from python.org or use your existing Python.' }
& $runner @prefixArgs -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ is required.' }
$scriptPath = Join-Path $PSScriptRoot 'cleanup_windows.py'
$scriptArgs = @()
if ($Reinstall) { $scriptArgs += '--reinstall' }
if ($Audit) { $scriptArgs += '--audit' }
if ($ListBatches) { $scriptArgs += '--list-batches' }
if ($PSBoundParameters.ContainsKey('Restore')) {
    if ([string]::IsNullOrWhiteSpace($Restore)) { throw 'Missing restore batch' }
    $scriptArgs += @('--restore', $Restore)
}
foreach ($item in $Scope) { $scriptArgs += @('--scope', $item) }
if ($Rotate) { $scriptArgs += '--rotate' }
if ($Credentials) { $scriptArgs += '--credentials' }
if ($Taipei) { $scriptArgs += '--taipei' }
if ($Simple) { $scriptArgs += @('--simple', $Simple) }
if ($Apply) { $scriptArgs += @('--apply', $Apply) }
& $runner @prefixArgs -B $scriptPath @scriptArgs
exit $LASTEXITCODE
