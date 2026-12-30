#!/usr/bin/env bash
set -euo pipefail
DIAG=/tmp/buddy-emulator-diagnostics
mkdir -p "$DIAG"
exec > >(tee -a "$DIAG/runner.log") 2>&1
collect_diagnostics() {
  rc=$?
  set +e
  echo "EMULATOR_SMOKE_EXIT_CODE=$rc"
  adb logcat -d -t 4000 > "$DIAG/logcat.txt" 2>&1
  adb shell dumpsys accessibility > "$DIAG/accessibility.txt" 2>&1
  adb shell dumpsys activity services app.buddy.assistant > "$DIAG/buddy-services.txt" 2>&1
  adb shell dumpsys activity processes > "$DIAG/activity-processes.txt" 2>&1
  adb shell cat /proc/net/tcp /proc/net/tcp6 > "$DIAG/tcp-listeners.txt" 2>&1
  adb shell ps -A > "$DIAG/processes.txt" 2>&1
  adb shell getprop > "$DIAG/getprop.txt" 2>&1
  echo "EMULATOR_DIAGNOSTICS_DIR=$DIAG"
  return "$rc"
}
trap collect_diagnostics EXIT
run_limited() {
  label="$1"; limit="$2"; shift 2
  echo "=== BEGIN $label (limit=${limit}s) ==="
  if timeout --signal=TERM --kill-after=15s "${limit}s" "$@"; then
    echo "=== PASS $label ==="
  else
    rc=$?
    echo "=== FAIL $label exit=$rc ==="
    return "$rc"
  fi
}
# This smoke test exercises Java/UI/MCP lifecycle on x86_64. The production APK remains ARM64;
# native proot libraries are omitted only from this temporary emulator copy.
mkdir -p /tmp/buddy-smoke-apk
unzip -q dist/buddy-debug-test.apk -d /tmp/buddy-smoke-apk
rm -rf /tmp/buddy-smoke-apk/lib /tmp/buddy-smoke-apk/META-INF
(cd /tmp/buddy-smoke-apk && zip -qr /tmp/buddy-smoke-unsigned.apk .)
run_limited "install Android build-tools 35.0.0" 180 sdkmanager --sdk_root=/usr/local/lib/android/sdk --install "build-tools;35.0.0"
run_limited "list installed Android SDK packages" 30 sdkmanager --sdk_root=/usr/local/lib/android/sdk --list_installed
test -x /usr/local/lib/android/sdk/build-tools/35.0.0/zipalign
test -x /usr/local/lib/android/sdk/build-tools/35.0.0/apksigner
/usr/local/lib/android/sdk/build-tools/35.0.0/zipalign -f -p 4 /tmp/buddy-smoke-unsigned.apk /tmp/buddy-smoke-aligned.apk
keytool -genkeypair -keystore /tmp/buddy-smoke.keystore -storepass android -keypass android -alias buddytest -dname "CN=Buddy Emulator Test" -keyalg RSA -keysize 2048 -validity 10000 -noprompt
/usr/local/lib/android/sdk/build-tools/35.0.0/apksigner sign --ks /tmp/buddy-smoke.keystore --ks-key-alias buddytest --ks-pass pass:android --key-pass pass:android --out /tmp/buddy-smoke.apk /tmp/buddy-smoke-aligned.apk
run_limited "install Buddy emulator APK" 120 adb install -r /tmp/buddy-smoke.apk
# First exercise the UI without binding the heavy Accessibility runtime.
# BuddyService starts networking, providers and UI overlays on connection; keeping it
# out of the navigation phase avoids an emulator System UI ANR during cold startup.
adb shell monkey -p app.buddy.assistant 1
sleep 8

# Exercise the actual Settings navigation with a standalone Python script.
adb logcat -c
run_limited "Settings navigation smoke" 180 python3 scripts/emulator_navigation_smoke.py

# Start the real Accessibility-backed runtime only after navigation has passed.
adb logcat -c
adb shell settings put secure enabled_accessibility_services app.buddy.assistant/app.buddy.assistant.BuddyService
adb shell settings put secure accessibility_enabled 1
sleep 12
adb forward tcp:18765 tcp:8765
run_limited "Accessibility service smoke" 180 python3 scripts/emulator_accessibility_smoke.py
run_limited "Tunnel Client 0.0.23 local proxy integration" 240 python3 scripts/emulator_tunnel_client_integration.py
run_limited "MCP protocol and runtime contract" 240 python3 scripts/emulator_mcp_contract.py
mkdir -p /tmp/buddy-display-parser-tests
javac -d /tmp/buddy-display-parser-tests app/src/main/java/app/buddy/assistant/DisplayActivityParser.java scripts/DisplayActivityParserTest.java
java -cp /tmp/buddy-display-parser-tests DisplayActivityParserTest
run_limited "hidden display control smoke" 180 python3 scripts/emulator_hidden_display_control_smoke.py
run_limited "Accessibility crash and recovery smoke" 240 python3 scripts/emulator_accessibility_recovery_smoke.py

run_limited "MCP listener retry smoke" 120 python3 scripts/emulator_mcp_listener_retry.py

adb shell cat /proc/net/tcp /proc/net/tcp6 > /tmp/buddy-tcp.txt
python3 -c 'lines=open("/tmp/buddy-tcp.txt",encoding="utf-8"); rows=[x.split() for x in lines if len(x.split())>=4 and x.split()[3]=="0A"]; listeners=[x[1] for x in rows if int(x[1].rsplit(":",1)[1],16)==8765]; ports={int(x[1].rsplit(":",1)[1],16) for x in rows}; assert len(listeners)==1 and listeners[0].startswith(("0100007F:", "0000000000000000FFFF00000100007F:")), f"Expected one loopback MCP listener, got {listeners}"; assert not ports.intersection({8766,8767,8771,8772,5138}), f"Unexpected idle Buddy listener ports: {ports.intersection({8766,8767,8771,8772,5138})}"; print("PASS: one MCP listener; idle auxiliary ports are closed")'

# Verify the Accessibility-backed runtime survives app backgrounding and screen-off.
adb shell input keyevent 3
sleep 20
python3 -c 'import socket; s=socket.create_connection(("127.0.0.1",18765),timeout=8); s.settimeout(8); s.sendall(b"GET /mcp HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"); response=s.recv(4096); s.close(); assert b"401" in response, f"MCP unavailable after HOME: {response!r}"; print("PASS: MCP remains available after HOME backgrounding")'
adb shell input keyevent 26
sleep 15
python3 -c 'import socket; s=socket.create_connection(("127.0.0.1",18765),timeout=8); s.settimeout(8); s.sendall(b"GET /mcp HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"); response=s.recv(4096); s.close(); assert b"401" in response, f"MCP unavailable with screen off: {response!r}"; print("PASS: MCP remains available with screen off")'
adb shell input keyevent 26

run_limited "cold Accessibility helper startup without MCP (T-07/T-09/T-11)" 300 python3 scripts/emulator_accessibility_cold_start_smoke.py

adb forward --remove-all
adb shell settings delete secure enabled_accessibility_services
adb shell settings put secure accessibility_enabled 0
run_limited "uninstall cleanup smoke" 120 python3 scripts/emulator_cleanup_smoke.py

adb uninstall app.buddy.assistant
# Keep this check POSIX-shell compatible in the emulator runner.
if adb shell pidof app.buddy.assistant >/dev/null 2>&1; then echo "FAIL: Buddy process remains after uninstall"; exit 1; fi
echo "PASS: uninstall leaves no Buddy process"
