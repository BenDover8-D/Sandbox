# Для администратора сервера. Программа с ботом будет запускаться при включении сервера, даже если в Windows никто не вошёл.
# Перед этим сотрудник ставит программу под своим именем, включает в ней бота и закрывает её. Запуск от администратора:
#   powershell -ExecutionPolicy Bypass -File avtozapusk.ps1 -User ДОМЕН\сотрудник
# Скрипт спросит пароль этого сотрудника: он нужен Windows, чтобы открывать сетевые папки, программа его не видит. Отменить:
#   Unregister-ScheduledTask -TaskName "Поручение экспедитору"
param([Parameter(Mandatory)][string]$User, [string]$Folder, [pscredential]$Credential)
$ErrorActionPreference = 'Stop'
if (-not $Folder) { $Folder = $PSScriptRoot }
if (-not (Test-Path "$Folder\app\main.py")) { throw "В папке $Folder программы нет. Укажите её ключом -Folder" }
if (-not $Credential) { $Credential = Get-Credential -UserName $User -Message 'Пароль сотрудника, под именем которого работает программа' }
$action = New-ScheduledTaskAction -Execute "$Folder\python\pythonw.exe" -Argument "`"$Folder\app\main.py`" --fon" -WorkingDirectory $Folder
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName 'Поручение экспедитору' -Trigger (New-ScheduledTaskTrigger -AtStartup) -Action $action -Settings $settings -User $User -Password $Credential.GetNetworkCredential().Password -Force -ErrorAction Stop | Out-Null
'Готово. Программа запустится при следующем включении сервера.'
