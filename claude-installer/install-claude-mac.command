#!/bin/bash
# Скачивает Claude Desktop на рабочий стол, устанавливает его и агента Claude Code.
set -e
echo "============================================================"
echo "  Установка Claude Desktop и агента Claude Code (macOS)"
echo "============================================================"

DMG="$HOME/Desktop/Claude.dmg"
URL="https://storage.googleapis.com/osprey-downloads-c02f6a0d-347c-492b-a752-3e0651722e97/nest/Claude.dmg"

echo "[1/2] Скачиваю Claude Desktop на рабочий стол: $DMG"
curl -L --fail --progress-bar -o "$DMG" "$URL"

echo "      Устанавливаю в /Applications..."
MNT=$(hdiutil attach "$DMG" -nobrowse -noautoopen | grep -o '/Volumes/.*' | head -1)
rm -rf "/Applications/Claude.app"
cp -R "$MNT/Claude.app" /Applications/
hdiutil detach "$MNT" -quiet
echo "      Claude Desktop установлен."

echo "[2/2] Устанавливаю агента Claude Code..."
curl -fsSL https://claude.ai/install.sh | bash

echo
echo "Готово! Claude — в папке «Программы». Claude Code: откройте новый Терминал и введите  claude"
open -a Claude || true
read -n 1 -s -r -p "Нажмите любую клавишу, чтобы закрыть..."
