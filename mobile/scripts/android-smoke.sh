#!/usr/bin/env bash
# The built app installed and opened on the running emulator, still alive 40 s later (mobile.yml, android-preview).
set -euo pipefail
apk=mobile/android/app/build/outputs/apk/release/app-release.apk
adb install -r "$apk"
adb logcat -c
adb shell am start -W -n fr.paceforge.mobile/.MainActivity
sleep 40
adb logcat -d > android-smoke.log
adb exec-out screencap -p > android-emulator.png
adb shell pidof fr.paceforge.mobile || { grep -A 30 "FATAL EXCEPTION" android-smoke.log; echo "::error::PaceForge exited after launch"; exit 1; }
if grep -q "FATAL EXCEPTION" android-smoke.log && grep -A 3 "FATAL EXCEPTION" android-smoke.log | grep -q fr.paceforge.mobile; then
  grep -A 30 "FATAL EXCEPTION" android-smoke.log; exit 1
fi
