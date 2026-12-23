<#
  allow_voice_typing.ps1 - let Chrome and Edge on THIS computer use the microphone
  on the Kaizen Portal, which runs on a plain http:// address on the company LAN.

  Browsers allow the microphone only on https:// pages and on localhost. This adds
  the portal's address (and only that address) to the browser policy
  "OverrideSecurityRestrictionsOnInsecureOrigin", for Google Chrome and Microsoft Edge.

  Run as administrator, on each shop-floor PC (not needed on the server PC itself
  when it is opened as http://localhost:5000):
      powershell -ExecutionPolicy Bypass -File scripts\allow_voice_typing.ps1 http://192.168.1.10:5000
  To undo:
      powershell -ExecutionPolicy Bypass -File scripts\allow_voice_typing.ps1 http://192.168.1.10:5000 -Remove
  Then close every Chrome / Edge window and open the portal again.
#>
param(
  [Parameter(Mandatory = $true)][string]$Address,
  [switch]$Remove
)
$ErrorActionPreference = 'Stop'

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Write-Host 'Please run this as administrator (right-click PowerShell > Run as administrator).' -ForegroundColor Red
  exit 1
}

# Keep only scheme://host:port, e.g. http://192.168.1.10:5000
if ($Address -notmatch '^https?://[^/\s]+') {
  Write-Host 'Give the portal address like  http://192.168.1.10:5000' -ForegroundColor Red
  exit 1
}
$origin = $Matches[0].ToLower()

$keys = @(
  'HKLM:\SOFTWARE\Policies\Google\Chrome\OverrideSecurityRestrictionsOnInsecureOrigin',
  'HKLM:\SOFTWARE\Policies\Microsoft\Edge\OverrideSecurityRestrictionsOnInsecureOrigin'
)

foreach ($key in $keys) {
  if (-not (Test-Path $key)) {
    if ($Remove) { continue }
    New-Item -Path $key -Force | Out-Null
  }
  $item = Get-ItemProperty -Path $key
  # The list is stored as values named 1, 2, 3 ...
  $entries = @()
  foreach ($p in $item.PSObject.Properties) {
    if ($p.Name -match '^\d+$') { $entries += [pscustomobject]@{ N = [int]$p.Name; V = [string]$p.Value } }
  }
  $others = @($entries | Where-Object { $_.V.ToLower().TrimEnd('/') -ne $origin } | Sort-Object N | ForEach-Object { $_.V })
  $new = if ($Remove) { $others } else { $others + $origin }
  foreach ($e in $entries) { Remove-ItemProperty -Path $key -Name ([string]$e.N) }
  $i = 1
  foreach ($v in $new) { New-ItemProperty -Path $key -Name ([string]$i) -Value $v -PropertyType String | Out-Null; $i++ }
  $browser = if ($key -like '*Chrome*') { 'Chrome' } else { 'Edge' }
  if ($Remove) { Write-Host "$browser : $origin removed." } else { Write-Host "$browser : microphone allowed for $origin" }
}
Write-Host ''
Write-Host 'Done. Close every Chrome / Edge window and open the portal again.' -ForegroundColor Green
Write-Host 'Check: open chrome://policy or edge://policy - "OverrideSecurityRestrictionsOnInsecureOrigin" should list the address.'
