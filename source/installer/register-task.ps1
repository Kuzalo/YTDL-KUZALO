#requires -Version 5.1
# Registers the "YTDL-Kuzalo Daemon" scheduled task to launch the local Flask
# server at logon. Replaces the legacy schtasks.exe /Create call which fails
# with "Access is denied" for non-admin installs (PrivilegesRequired=lowest):
# schtasks.exe (v1 API) requires admin to register tasks; the v2 COM API used
# by Register-ScheduledTask honors the per-user creation right.

$ErrorActionPreference = 'Stop'

$TaskName  = 'YTDL-Kuzalo Daemon'
$ServerExe = Join-Path $PSScriptRoot 'ytdl-kuzalo-server.exe'

if (-not (Test-Path -LiteralPath $ServerExe)) {
    throw "Server executable not found: $ServerExe"
}

$user = "$env:USERDOMAIN\$env:USERNAME"

$action    = New-ScheduledTaskAction -Execute $ServerExe
$trigger   = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = 'PT10S'
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings  = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -DontStopIfGoingOnBatteries `
    -AllowStartIfOnBatteries

Register-ScheduledTask `
    -TaskName  $TaskName `
    -Action    $action `
    -Trigger   $trigger `
    -Principal $principal `
    -Settings  $settings `
    -Force | Out-Null

Write-Host "Registered scheduled task '$TaskName' for $user"
exit 0
