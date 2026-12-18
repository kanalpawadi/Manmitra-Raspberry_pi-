# Prints the laptop's position from the Windows location service as "lat,lng,accuracy_m".
# Used by gps.py when LOCATION_SOURCE=windows (development on a Windows laptop without a GPS module).
# Prints "ERR,<reason>" if location is off or unavailable.
Add-Type -AssemblyName System.Device
$watcher = New-Object System.Device.Location.GeoCoordinateWatcher([System.Device.Location.GeoPositionAccuracy]::High)
$started = $watcher.TryStart($false, [TimeSpan]::FromSeconds(10))
if (-not $started) { Write-Output "ERR,cannot start (location may be turned off)"; exit 0 }
$deadline = (Get-Date).AddSeconds(15)
while (($watcher.Status -ne 'Ready' -or $watcher.Position.Location.IsUnknown) -and (Get-Date) -lt $deadline) {
    if ($watcher.Permission -eq 'Denied') { Write-Output "ERR,permission denied"; exit 0 }
    Start-Sleep -Milliseconds 200
}
$loc = $watcher.Position.Location
if ($loc.IsUnknown) { Write-Output "ERR,no fix (status $($watcher.Status), permission $($watcher.Permission))"; exit 0 }
$inv = [Globalization.CultureInfo]::InvariantCulture
Write-Output ("{0},{1},{2}" -f $loc.Latitude.ToString($inv), $loc.Longitude.ToString($inv), [math]::Round($loc.HorizontalAccuracy))
$watcher.Stop()
