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
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\main.py"""; WorkingDir: "{app}"; Description: "Открыть программу"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\Poruchenie"
