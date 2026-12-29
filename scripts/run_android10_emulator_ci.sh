#!/usr/bin/env bash
set -Eeuo pipefail

SDK_ROOT="${ANDROID_HOME:-/usr/local/lib/android/sdk}"
DIAG=/tmp/buddy-emulator-diagnostics
SERIAL=emulator-5554
EMULATOR_PID=""
export PATH="$SDK_ROOT/platform-tools:$SDK_ROOT/cmdline-tools/latest/bin:$SDK_ROOT/emulator:$PATH"
export ANDROID_I_WANT_MY_TCG=yes
SDKMANAGER="$SDK_ROOT/cmdline-tools/latest/bin/sdkmanager"
AVDMANAGER="$SDK_ROOT/cmdline-tools/latest/bin/avdmanager"
ADB="$SDK_ROOT/platform-tools/adb"
mkdir -p "$DIAG"
exec > >(tee -a "$DIAG/orchestrator.log") 2>&1

finish() {
  rc=$?
  trap - EXIT
  set +e
  echo "EMULATOR_CI_EXIT_CODE=$rc"
  timeout 10s "$ADB" devices -l > "$DIAG/adb-devices-final.txt" 2>&1
  timeout 10s "$ADB" -s "$SERIAL" logcat -d -t 3000 > "$DIAG/bootstrap-logcat.txt" 2>&1
  timeout 10s "$ADB" -s "$SERIAL" shell getprop > "$DIAG/bootstrap-getprop.txt" 2>&1
  if [[ -n "$EMULATOR_PID" ]] && kill -0 "$EMULATOR_PID" 2>/dev/null; then
    timeout 10s "$ADB" -s "$SERIAL" emu kill >/dev/null 2>&1
    sleep 2
    kill "$EMULATOR_PID" 2>/dev/null
  fi
  echo "EMULATOR_CI_DIAGNOSTICS=$DIAG"
  exit "$rc"
}
trap finish EXIT

echo "=== Install pinned Android 10 CI SDK components ==="
set +o pipefail
yes | timeout 120s "$SDKMANAGER" --sdk_root="$SDK_ROOT" --licenses >/dev/null
set -o pipefail
timeout 600s "$SDKMANAGER" --sdk_root="$SDK_ROOT" --install \
  "platform-tools" \
  "platforms;android-29" \
  "build-tools;35.0.0" \
  "emulator" \
  "system-images;android-29;default;x86_64"

echo "=== Create clean Android 10 API 29 x86_64 AVD ==="
AVD_HOME="$HOME/.android/avd"
AVD_PATH="$AVD_HOME/buddy-api29.avd"
mkdir -p "$AVD_HOME"
export ANDROID_AVD_HOME="$AVD_HOME"
echo no | timeout 120s "$AVDMANAGER" create avd --force -n buddy-api29 \
  --package "system-images;android-29;default;x86_64" --device "pixel_2" \
  --path "$AVD_PATH"
test -s "$AVD_PATH/config.ini" || {
  echo "FAIL: avdmanager did not create the expected AVD config at $AVD_PATH/config.ini"
  find "$AVD_HOME" -maxdepth 3 -type f -print || true
  exit 1
}
printf 'hw.cpu.ncore=4\nhw.ramSize=4096\nhw.heapSize=512\n' >> "$AVD_PATH/config.ini"
timeout 20s "$AVDMANAGER" list avd

echo "=== Start emulator with bounded ADB readiness polling ==="
"$ADB" start-server
nohup "$SDK_ROOT/emulator/emulator" -port 5554 -avd buddy-api29 \
  -no-window -no-audio -no-boot-anim -no-snapshot \
  -gpu swiftshader_indirect -accel off \
  > "$DIAG/emulator.log" 2>&1 < /dev/null &
EMULATOR_PID=$!
echo "EMULATOR_PID=$EMULATOR_PID"

boot_deadline=$((SECONDS + 720))
booted=0
while (( SECONDS < boot_deadline )); do
  state=""
  completed=""
  state="$(timeout 10s "$ADB" -s "$SERIAL" get-state 2>/dev/null || true)"
  if [[ "$state" == "device" ]]; then
    completed="$(timeout 10s "$ADB" -s "$SERIAL" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)"
    if [[ "$completed" == "1" ]]; then
      booted=1
      break
    fi
  fi
  printf 'BOOT_WAIT elapsed=%ss adb_state=%s sys_boot_completed=%s\n' \
    "$SECONDS" "${state:-unavailable}" "${completed:-unavailable}"
  timeout 10s "$ADB" devices -l > "$DIAG/adb-devices-last.txt" 2>&1 || true
  sleep 5
done

if (( booted != 1 )); then
  echo "FAIL: Android 10 emulator did not become ADB-ready within 720 seconds"
  exit 1
fi

echo "PASS: Android 10 emulator reports sys.boot_completed=1"
# API 29 can report boot_completed before System UI/InputManager has settled.
# Give post-boot services a short grace period, then retry idempotent setup calls
# with explicit per-attempt bounds instead of failing on one transient ADB stall.
sleep 15
run_bootstrap_adb() {
  label="$1"
  shift
  for attempt in 1 2 3; do
    echo "ADB_BOOTSTRAP label=$label attempt=$attempt"
    if timeout --signal=TERM --kill-after=5s 45s "$ADB" -s "$SERIAL" shell "$@"; then
      echo "PASS: ADB bootstrap $label"
      return 0
    else
      rc=$?
      echo "WARN: ADB bootstrap $label attempt=$attempt failed rc=$rc"
      sleep 5
    fi
  done
  echo "FAIL: ADB bootstrap $label failed after 3 bounded attempts"
  return 1
}
run_bootstrap_adb "dismiss keyguard" input keyevent 82
run_bootstrap_adb "disable window animation" settings put global window_animation_scale 0.0
run_bootstrap_adb "disable transition animation" settings put global transition_animation_scale 0.0
run_bootstrap_adb "disable animator duration scale" settings put global animator_duration_scale 0.0

echo "=== Run Buddy Android 10 smoke suite ==="
export ANDROID_SERIAL="$SERIAL"
export BUDDY_DISPLAY_PARSER_CLASSPATH=/tmp/buddy-display-parser-tests
bash scripts/run_android10_emulator_smoke.sh
