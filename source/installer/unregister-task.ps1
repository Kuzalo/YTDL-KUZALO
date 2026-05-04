#requires -Version 5.1
# Removes the "YTDL-Kuzalo Daemon" scheduled task. Idempotent: succeeds even
# if the task does not exist (so uninstall never fails on a half-installed
# machine).

$ErrorActionPreference = 'SilentlyContinue'

$TaskName = 'YTDL-Kuzalo Daemon'

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Unregistered scheduled task '$TaskName'"
} else {
    Write-Host "Scheduled task '$TaskName' not present, nothing to do"
}

exit 0
