#!/bin/bash
# Ставит отладочную сборку в эмулятор, проверяет, что приложение живо, и делает снимок.
set -euo pipefail
sudo chmod 666 /dev/kvm
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
IMG='system-images;android-36;google_apis;x86_64'
set +o pipefail; yes | sdkmanager --install "$IMG" emulator platform-tools >/dev/null; set -o pipefail
export ANDROID_AVD_HOME="$HOME/.android/avd"; mkdir -p "$ANDROID_AVD_HOME" screens
echo no | avdmanager create avd -n t -k "$IMG" -d pixel_6 --force >/dev/null
emulator -avd t -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -no-snapshot >emu.log 2>&1 &
timeout 300 adb wait-for-device shell 'while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 2; done'
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
adb shell pm grant com.glasbible.app android.permission.POST_NOTIFICATIONS
adb shell am start -W -n com.glasbible.app/.MainActivity
sleep 12
adb exec-out screencap -p > screens/android.png
PID=$(adb shell pidof com.glasbible.app) || { adb logcat -d | grep -A30 'FATAL' | head -60; exit 1; }
adb forward tcp:9222 "localabstract:webview_devtools_remote_$PID"
node test-webview.mjs
adb exec-out screencap -p > screens/android-daily.png
adb shell dumpsys alarm | grep -c 'com.glasbible.app' | sed 's/^/будильников в системе, строк: /'
adb emu kill || true
for f in screens/*.png; do echo "SHOT $f $(base64 -w0 "$f")"; done
