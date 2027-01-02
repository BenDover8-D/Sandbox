#!/bin/bash
# Собирает приложение для симулятора без подписи, запускает и делает снимок.
set -euo pipefail
xcodebuild -version
mkdir -p screens
xcodebuild -project ios/App/App.xcodeproj -scheme App -configuration Debug -sdk iphonesimulator \
  -destination 'generic/platform=iOS Simulator' -derivedDataPath build CODE_SIGNING_ALLOWED=NO -quiet build
ID=$(xcrun simctl list devices available | grep -m1 -E 'iPhone [0-9]+ Pro Max' | grep -oE '[0-9A-F-]{36}')
xcrun simctl bootstatus "$ID" -b
xcrun simctl install "$ID" build/Build/Products/Debug-iphonesimulator/App.app
xcrun simctl launch "$ID" com.glasbible.app
sleep 20
xcrun simctl io "$ID" screenshot screens/ios.png
xcrun simctl spawn "$ID" launchctl list | grep -q com.glasbible.app && echo 'ok   приложение живо'
sips -Z 1100 -s format jpeg screens/ios.png --out screens/ios.jpg >/dev/null
echo "SHOT screens/ios.jpg $(base64 -i screens/ios.jpg | tr -d '\n')"
