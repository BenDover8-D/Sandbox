@echo off
chcp 65001 >nul
setlocal EnableExtensions
title Установка Claude Desktop + Claude Code

echo ============================================================
echo   Установка Claude Desktop и агента Claude Code
echo ============================================================
echo.

rem --- Путь к рабочему столу (учитывает OneDrive) ---
set "DESK=%USERPROFILE%\Desktop"
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set "DESK=%%D"

rem --- Архитектура процессора ---
set "ARCH=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "ARCH=%PROCESSOR_ARCHITEW6432%"
set "BASE=https://storage.googleapis.com/osprey-downloads-c02f6a0d-347c-492b-a752-3e0651722e97"
if /i "%ARCH%"=="ARM64" (
    set "URL=%BASE%/nest-win-arm64/Claude-Setup-arm64.exe"
) else (
    set "URL=%BASE%/nest-win-x64/Claude-Setup-x64.exe"
)
set "SETUP=%DESK%\Claude-Setup.exe"

echo [1/3] Скачиваю Claude Desktop на рабочий стол...
echo       %SETUP%
curl.exe -L --fail --progress-bar -o "%SETUP%" "%URL%"
if errorlevel 1 (
    echo       curl не сработал, пробую через PowerShell...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri '%URL%' -OutFile '%SETUP%'"
)
if not exist "%SETUP%" (
    echo ОШИБКА: не удалось скачать установщик. Проверьте интернет.
    goto :code
)

echo       Запускаю установщик Claude Desktop...
start "" /wait "%SETUP%"
echo       Готово.
echo.

:code
echo [2/3] Проверяю Git (нужен агенту Claude Code в Windows)...
where git >nul 2>&1
if errorlevel 1 (
    where winget >nul 2>&1
    if errorlevel 1 (
        echo       Git не найден и winget недоступен.
        echo       Установите Git вручную: https://git-scm.com/download/win
    ) else (
        echo       Устанавливаю Git for Windows через winget...
        winget install --id Git.Git -e --source winget --accept-source-agreements --accept-package-agreements
    )
) else (
    echo       Git уже установлен.
)
echo.

echo [3/3] Устанавливаю агента Claude Code...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://claude.ai/install.ps1 | iex"

rem --- Добавляем %USERPROFILE%\.local\bin в PATH пользователя, если его там нет ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d = Join-Path $env:USERPROFILE '.local\bin'; $p = [Environment]::GetEnvironmentVariable('Path','User'); if ($p -notlike ('*' + $d + '*')) { [Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';' + $d), 'User'); Write-Host '      Папка' $d 'добавлена в PATH.' }"

echo.
echo ============================================================
echo   Всё готово!
echo   - Claude Desktop: ищите в меню Пуск.
echo   - Claude Code: откройте НОВОЕ окно терминала и введите:  claude
echo ============================================================
echo.
pause
