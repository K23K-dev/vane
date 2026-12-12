# Install or update the current user's Vane market-data refresh.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $project '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Install the project environment with uv sync in $project first."
}

$taskName = 'Vane Daily Refresh'
# Reuse the original task on upgrades so the same jobs aren't scheduled twice.
if (Get-ScheduledTask -TaskPath '\' -TaskName 'Disclosed Daily Refresh' -ErrorAction SilentlyContinue) {
    $taskName = 'Disclosed Daily Refresh'
}
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $python -Argument '-m quantdesk.daily_refresh --if-due' -WorkingDirectory $project
# An offset-free start boundary follows the Windows timezone through daylight saving time.
$weekdays = 'Monday','Tuesday','Wednesday','Thursday','Friday'
$morning = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $weekdays -At '9:35 AM'
$morning.StartBoundary = [datetime]::Today.AddHours(9).AddMinutes(35).ToString('yyyy-MM-ddTHH:mm:ss')
$afternoon = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $weekdays -At '3:55 PM'
$afternoon.StartBoundary = [datetime]::Today.AddHours(15).AddMinutes(55).ToString('yyyy-MM-ddTHH:mm:ss')
$evening = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $weekdays -At '6:30 PM'
$evening.StartBoundary = [datetime]::Today.AddHours(18.5).ToString('yyyy-MM-ddTHH:mm:ss')
$logon = New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)

$description = 'Refresh QQQ puts at 9:35 AM and 3:55 PM and the full local Vane dashboard at 6:30 PM on weekdays. Catch up on a missed run at sign-in.'
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($morning, $afternoon, $evening, $logon) -Principal $principal -Settings $settings -Description $description -Force | Out-Null
Get-ScheduledTaskInfo -TaskName $taskName | Select-Object TaskName, NextRunTime
