; Установка для одного пользователя: без прав администратора, без автозапуска, без изменений системы.
[Setup]
AppId={{6E0C5B0B-6F0B-4C1C-9B55-7A1C0E1F2D31}
AppName=Поручение экспедитору
AppVersion={#Version}
AppPublisher=Пробная версия
DefaultDirName={localappdata}\Programs\Poruchenie
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=PoruchenieEkspeditoru
OutputDir={#Out}
OutputBaseFilename=Poruchenie-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
InfoBeforeFile={#Src}\o-programme.txt
UninstallDisplayName=Поручение экспедитору (пробная версия)

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; Если рядом с установщиком лежит файл модели, он копируется сразу: так можно поставить программу без интернета.
Source: "{src}\*.gguf"; DestDir: "{localappdata}\Poruchenie\models"; Flags: external skipifsourcedoesntexist

[Icons]
Name: "{userdesktop}\Поручение экспедитору"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\main.py"""; WorkingDir: "{app}"; IconFilename: "{app}\app\icon.ico"
Name: "{userprograms}\Поручение экспедитору"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\main.py"""; WorkingDir: "{app}"; IconFilename: "{app}\app\icon.ico"

[Run]
; К установщику мог быть дописан перенос с прежнего компьютера: программа посмотрит в нём сама
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\main.py"" --perenos ""{srcexe}"""; WorkingDir: "{app}"; Description: "Открыть программу"; Flags: postinstall nowait skipifsilent
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\main.py"" --perenos ""{srcexe}"" --no-browser"; WorkingDir: "{app}"; Flags: nowait; Check: Proba

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\Poruchenie"

[Code]
{ Проверка сборки: установка без вопросов с ключом /proba=1 открывает программу без браузера }
function Proba: Boolean;
begin
  Result := ExpandConstant('{param:proba|0}') = '1';
end;

{ Вместе с программой убирается и её строка в автозапуске }
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'PoruchenieEkspeditoru');
end;

{ Настройки, память и всё, чему программа научилась, удаляются, только если человек согласился }
function InitializeUninstall: Boolean;
begin
  Result := True;
  if not UninstallSilent then
    Result := MsgBox('Вместе с программой удалятся её настройки, память о поручениях и исправлениях и файл ИИ. Сами договоры и файл «Список договоров» останутся.' + #13#10#13#10 + 'Чтобы обновить программу, удалять её не нужно: просто запустите новый установщик.' + #13#10#13#10 + 'Удалить?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;
