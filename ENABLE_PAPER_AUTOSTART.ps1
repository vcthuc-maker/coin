$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$worker = Join-Path $root 'paper_worker.py'
if (-not (Test-Path $python)) { throw 'Run SETUP_PAPER_WINDOWS.bat first.' }
$name = 'PrePump-Survival100-Paper'
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $python -Argument ('"'+$worker+'"') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 99 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -DisallowHardTerminate
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Registered $name. It starts at your next Windows logon; no administrator or exchange credentials needed."
Write-Host "To start now: Start-ScheduledTask -TaskName '$name'; to stop: Stop-ScheduledTask -TaskName '$name'"
