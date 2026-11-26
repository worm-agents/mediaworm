# Crea la tarea "MediaWorm - Automatizacion": corre automation.py cada 10 minutos mientras tu sesion de Windows esta abierta.
# Publica solo si la automatizacion esta prendida en Publicaciones y llego un horario. Chrome tiene que estar abierto.
# Para sacarla: Unregister-ScheduledTask -TaskName 'MediaWorm - Automatizacion' -Confirm:$false
$ErrorActionPreference = 'Stop'
$user = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$pythonw = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$action = New-ScheduledTaskAction -Execute $pythonw -Argument 'automation.py' -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 10)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'MediaWorm - Automatizacion' -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description 'Publica la cola de MediaWorm en los horarios elegidos y actualiza las metricas.' -Force | Out-Null
Write-Output "Tarea creada: MediaWorm revisa la cola cada 10 minutos."
