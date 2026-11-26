# Crea (o vuelve a crear) la tarea "MediaWorm - Automatizacion": corre la pasada del gusano (automation.py)
# cada -Minutes minutos (worm.pass_every_minutes; la app la reinstala al cambiarlo) mientras tu sesion de
# Windows esta abierta. Si el gusano esta en pausa, la pasada no hace nada. Chrome tiene que estar abierto.
# Para sacarla: Unregister-ScheduledTask -TaskName 'MediaWorm - Automatizacion' -Confirm:$false
param([ValidateRange(1, 1440)][int]$Minutes = 5)
$ErrorActionPreference = 'Stop'
$user = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$pythonw = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$action = New-ScheduledTaskAction -Execute $pythonw -Argument 'automation.py' -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes $Minutes)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'MediaWorm - Automatizacion' -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description 'La pasada del gusano de MediaWorm: publica en horario, mantiene el colchon de posts, sincroniza tableros y lee metricas.' -Force | Out-Null
Write-Output "Tarea creada: el gusano hace una pasada cada $Minutes minutos."
