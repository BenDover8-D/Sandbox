# Для администратора сервера. Программа с ботом будет запускаться при включении сервера, даже если в Windows никто не вошёл.
# Перед этим сотрудник ставит программу под своим именем и включает в ней бота. Запуск от администратора:
#   powershell -ExecutionPolicy Bypass -File avtozapusk.ps1 -User ДОМЕН\сотрудник
# Скрипт спросит пароль этого сотрудника: он нужен Windows, чтобы открывать сетевые папки, программа его не видит.
# Обычному сотруднику скрипт даёт одно право, «Вход в качестве пакетного задания»: без него Windows создаёт задание, но не запускает.
# Отменить: Unregister-ScheduledTask -TaskName "Поручение экспедитору"
param([Parameter(Mandatory)][string]$User, [string]$Folder, [pscredential]$Credential)
$ErrorActionPreference = 'Stop'
if (-not $Folder) { $Folder = $PSScriptRoot }
if (-not (Test-Path "$Folder\app\main.py")) { throw "В папке $Folder программы нет. Укажите её ключом -Folder" }
if (-not $Credential) { $Credential = Get-Credential -UserName $User -Message 'Пароль сотрудника, под именем которого работает программа' }

Add-Type @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class Pravo {
  [StructLayout(LayoutKind.Sequential)] struct Text { public ushort Length, Maximum; public IntPtr Buffer; }
  [StructLayout(LayoutKind.Sequential)] struct Attributes { public int Length; public IntPtr Root, Name; public uint Flags; public IntPtr Security, Quality; }
  [DllImport("advapi32.dll")] static extern uint LsaOpenPolicy(IntPtr system, ref Attributes a, uint access, out IntPtr policy);
  [DllImport("advapi32.dll")] static extern uint LsaAddAccountRights(IntPtr policy, byte[] sid, Text[] rights, uint count);
  [DllImport("advapi32.dll")] static extern uint LsaClose(IntPtr policy);
  [DllImport("advapi32.dll")] static extern int LsaNtStatusToWinError(uint status);
  static void Check(uint status) { if (status != 0) throw new Win32Exception(LsaNtStatusToWinError(status)); }
  public static void Add(byte[] sid, string right) {
    var a = new Attributes(); a.Length = Marshal.SizeOf(a);
    IntPtr policy; Check(LsaOpenPolicy(IntPtr.Zero, ref a, 0x810, out policy));
    var t = new Text(); t.Buffer = Marshal.StringToHGlobalUni(right); t.Length = (ushort)(right.Length * 2); t.Maximum = (ushort)(t.Length + 2);
    try { Check(LsaAddAccountRights(policy, sid, new Text[] { t }, 1)); }
    finally { Marshal.FreeHGlobal(t.Buffer); LsaClose(policy); }
  }
}
'@
$sid = ([Security.Principal.NTAccount]$User).Translate([Security.Principal.SecurityIdentifier])
$bytes = New-Object byte[] $sid.BinaryLength; $sid.GetBinaryForm($bytes, 0)
[Pravo]::Add($bytes, 'SeBatchLogonRight')

$name = 'Поручение экспедитору'
$action = New-ScheduledTaskAction -Execute "$Folder\python\pythonw.exe" -Argument "`"$Folder\app\main.py`" --fon" -WorkingDirectory $Folder
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $name -Trigger (New-ScheduledTaskTrigger -AtStartup) -Action $action -Settings $settings -User $User -Password $Credential.GetNetworkCredential().Password -Force -ErrorAction Stop | Out-Null

# задание сразу пробуется: если программа уже открыта, вторая копия не появится
Start-ScheduledTask -TaskName $name -ErrorAction Stop
$code = 267011  # ещё не запускалось
foreach ($i in 1..30) {
  Start-Sleep 1
  $code = (Get-ScheduledTaskInfo -TaskName $name).LastTaskResult
  if ($code -ne 267011) { break }
}
if ($code -ne 0 -and $code -ne 267009) {  # 267009: работает
  throw "Задание создано, но Windows его не запустила, код $code. Проверьте в политике сервера право «Вход в качестве пакетного задания» для $User и журнал Планировщика."
}
'Готово. Программа работает и будет запускаться при каждом включении сервера.'
