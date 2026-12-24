@echo off
ver
wmic cpu get name,numberoflogicalprocessors
rem Papka udalyonnogo hraneniya ne podhodit dlya zapuska, kopiruem ustanovshchik vnutr
copy C:\s\build\Poruchenie-Setup.exe C:\setup.exe >nul
start /wait C:\setup.exe /VERYSILENT /SUPPRESSMSGBOXES /LOG=C:\setup.log
echo ustanovka: %errorlevel%
set P=%LOCALAPPDATA%\Programs\Poruchenie
"%P%\python\python.exe" C:\s\tools\priemka.py --quit || goto bad
"%P%\python\python.exe" C:\s\tools\prostaya.py || goto bad
start /wait "" "%P%\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES
ping -n 6 127.0.0.1 >nul
if exist "%P%\app\main.py" (echo udalenie: ostalis fayly) else (echo udalenie: chisto)
exit /b 0
:bad
if exist C:\setup.log type C:\setup.log | findstr /i "error"
if exist "%LOCALAPPDATA%\Poruchenie\ii.log" type "%LOCALAPPDATA%\Poruchenie\ii.log"
exit /b 1
