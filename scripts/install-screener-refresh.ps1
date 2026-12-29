# Install or update the current user's after-close Vane screener task.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $project '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Install the project environment with uv sync in $project first."
}

$taskName = 'Vane Screener Refresh'
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute $python -Argument '-m backend.screener.refresh_neon --warm-seconds 600' -WorkingDirectory $project
$weekdays = 'Monday','Tuesday','Wednesday','Thursday','Friday'

# Floating boundaries track daylight saving time on Eastern Windows systems.
# Elsewhere, cover both UTC offsets. Python checks the Eastern calendar and
# skips the extra triggers locally, even on short sessions and holidays.
$eastern = [System.TimeZoneInfo]::Local.Id -eq 'Eastern Standard Time'
$hours = if ($eastern) { 13,16,18 } else { 17,18,20,21,22,23 }
$triggers = foreach ($hour in $hours) {
    $when = [datetime]::Today.AddHours($hour).AddMinutes(20)
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $weekdays -At $when
    $trigger.StartBoundary = $when.ToString('yyyy-MM-ddTHH:mm:ss')
    if (-not $eastern) { $trigger.StartBoundary += 'Z' }
    $trigger
}
$triggers += New-ScheduledTaskTrigger -AtLogOn -User $identity
$settings = New-ScheduledTaskSettingsSet -Hidden -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)
$description = 'Refresh the Vane stock and ETF screener at 1:20 PM on early closes or 4:20 PM on regular closes (Eastern). Retry at 6:20 PM and catch up at sign-in.'
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Description $description -Force | Out-Null
Get-ScheduledTaskInfo -TaskName $taskName | Select-Object TaskName, NextRunTime
