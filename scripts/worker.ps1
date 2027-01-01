<#
.SYNOPSIS
    The AI category worker on this PC (docs/AI_CATEGORIES.md): install it to start at sign-in,
    run it once, or remove it.
.DESCRIPTION
    install   register the Windows task 'Mail Tidy AI worker' (starts at every sign-in, without
              a window, and every 15 minutes starts it if it isn't running, say after it failed
              or was stopped from outside) and start it now; output in data\worker.log
    once      categorise one batch in this window, to check the settings
    status    whether the task is registered and running, and the end of its log
    remove    stop and unregister the task
    Settings: .env.worker in the repository (copy .env.worker.example).
#>
param([ValidateSet('install', 'once', 'status', 'remove')][string]$Action = 'status')

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $repo 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$log = Join-Path $repo 'data\worker.log'
$name = 'Mail Tidy AI worker'

function Assert-Ready {
    if (-not (Test-Path $python)) { throw "No $python. In backend\: uv sync (docs/RUN_LOCALLY.md)." }
    if (-not (Test-Path (Join-Path $repo '.env.worker'))) {
        throw "No .env.worker. Copy .env.worker.example to .env.worker and add the worker key from Settings."
    }
}

# Stopping the task can leave its Python running, so end that too (only this folder's worker).
function Stop-Worker {
    Stop-ScheduledTask -TaskName $name
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" |
        Where-Object { $_.CommandLine -like "*$python*-m app.worker*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

switch ($Action) {
    'once' {
        Assert-Ready
        Push-Location $backend
        try { & $python -m app.worker --once; exit $LASTEXITCODE } finally { Pop-Location }
    }
    'install' {
        Assert-Ready
        New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
        if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Stop-Worker }
        $cmd = "& '$python' -m app.worker *> '$log'"
        # conhost --headless: no window. With Windows Terminal as the default terminal,
        # -WindowStyle Hidden alone can leave one open. (The task's last result is then always 0.)
        $taskAction = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -WindowStyle Hidden -Command `"$cmd`"" -WorkingDirectory $backend
        $atLogOn = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        # A stopped (not failed) worker isn't restarted by RestartCount: this brings it back. While
        # it runs, the default MultipleInstances (IgnoreNew) makes the repeat do nothing.
        $every15 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
        $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
        Register-ScheduledTask -TaskName $name -Action $taskAction -Trigger @($atLogOn, $every15) -Settings $settings -Description 'Categorises Mail Tidy emails with the local model (dev-gmail docs/AI_CATEGORIES.md)' -Force | Out-Null
        Start-ScheduledTask -TaskName $name
        Write-Host "Registered and started '$name'. Log: $log"
    }
    'status' {
        $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        if (-not $task) { Write-Host "'$name' is not registered (scripts\worker.ps1 install)."; break }
        Write-Host "'$name': $($task.State)"
        if (Test-Path $log) { Get-Content $log -Tail 10 }
    }
    'remove' {
        if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
            Stop-Worker
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
            Write-Host "Removed '$name'."
        } else { Write-Host "'$name' is not registered." }
    }
}
