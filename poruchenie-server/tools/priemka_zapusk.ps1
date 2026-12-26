# Проверка на чистом Windows: программа открывается сама, поднимается после сбоя и работает под обычным сотрудником, когда в Windows никто не вошёл.
$ErrorActionPreference = 'Stop'
$app = "$env:LOCALAPPDATA\Programs\Poruchenie"; $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
function Wait-Run($file, $old) {
  foreach ($i in 1..90) { if ((Test-Path $file) -and ($t = Get-Content $file -Raw) -and $t -ne $old) { return $t }; Start-Sleep 1 }
  throw "программа не открылась: $file"
}
function Main { Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -match 'main\.py.*--no-browser' }
function All { Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -match 'main\.py' }
function Clear-All { All | Sort-Object { $_.CommandLine -notmatch '--fon' } | ForEach-Object { taskkill /F /T /PID $_.ProcessId 2>$null | Out-Null }; Start-Sleep 2; $global:LASTEXITCODE = 0 }

'1. Включатель на странице и строка в автозапуске'
Clear-All
& "$app\python\python.exe" -c "import sys; sys.path.insert(0, r'$app\app'); import zapusk; assert not zapusk.state()['on']; zapusk.set(True); print(zapusk.state()); assert zapusk.state() == {'can': True, 'on': True, 'windows': True}"
if ($LASTEXITCODE) { throw 'автозапуск не включился' }
$line = (Get-ItemProperty $key).PoruchenieEkspeditoru; "строка: $line"
$run = "$env:LOCALAPPDATA\Poruchenie\zapushcheno.json"; $before = if (Test-Path $run) { Get-Content $run -Raw } else { '' }
Start-Process cmd -ArgumentList "/c start `"`" $line" -WindowStyle Hidden
$first = Wait-Run $run $before; "открылась: $(@(All).Count) процесса"

'2. Программа упала'
Main | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
$null = Wait-Run $run $first; 'открылась снова сама'
Clear-All

'3. Обычный сотрудник без прав администратора, в Windows он не входил'
$name = 'sotrudnik'; $word = "Pr-$(Get-Random -Minimum 10000 -Maximum 99999)-aZ"  # длиннее 14 знаков net user переспрашивает
net user $name $word /add | Out-Null
if ($LASTEXITCODE) { throw 'сотрудник не создан' }
Copy-Item $app C:\Proba -Recurse
powershell -NoProfile -ExecutionPolicy Bypass -Command "& 'C:\Proba\avtozapusk.ps1' -User '$env:COMPUTERNAME\$name' -Credential (New-Object pscredential '$env:COMPUTERNAME\$name', (ConvertTo-SecureString '$word' -AsPlainText -Force))"
if ($LASTEXITCODE) { throw 'задание не создано' }
$task = Get-ScheduledTask 'Поручение экспедитору'; "предел времени: $($task.Settings.ExecutionTimeLimit), вход: $($task.Principal.LogonType), права: $($task.Principal.RunLevel)"
try { $null = Wait-Run "C:\Users\$name\AppData\Local\Poruchenie\zapushcheno.json" '' }
catch {
  Get-ScheduledTaskInfo 'Поручение экспедитору' | Format-List | Out-String
  Get-WinEvent -LogName Microsoft-Windows-TaskScheduler/Operational -MaxEvents 20 -ErrorAction SilentlyContinue | ForEach-Object Message
  throw
}
'открылась и без входа в Windows'
Get-Content "C:\Users\$name\AppData\Local\Poruchenie\zhurnal.txt"
Unregister-ScheduledTask 'Поручение экспедитору' -Confirm:$false
Clear-All
'ВСЁ РАБОТАЕТ'
