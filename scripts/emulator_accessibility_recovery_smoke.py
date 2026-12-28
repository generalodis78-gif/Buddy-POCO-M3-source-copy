#!/usr/bin/env python3
"""Exercise API 29 Accessibility recovery through a persistent shell-UID helper."""
import atexit
import concurrent.futures
import http.client
import json
import socket
import shlex
import subprocess
import time
import xml.etree.ElementTree as ET

PACKAGE = "app.buddy.assistant"
SERVICE = "app.buddy.assistant/app.buddy.assistant.BuddyService"
HELPER_PID = "/data/local/tmp/buddy-recovery-helper.pid"
HELPER_LOG = "/data/local/tmp/buddy-recovery-helper.log"
FORWARD_PORT = 18771

def adb(*args, check=True):
    return subprocess.run(
        ["adb", *args],
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=30,
    ).stdout.strip()

def run_as(script):
    # Pass one quoted remote-shell command to adb. Splitting the command across
    # adb shell argv can leave semicolon-separated fragments running as UID 2000.
    command = "run-as " + PACKAGE + " /system/bin/sh -c " + shlex.quote(script)
    return adb("shell", command, check=False)

def cleanup():
    try:
        pid = adb("shell", "cat", HELPER_PID, check=False).strip()
        if pid.isdigit():
            adb("shell", "kill", pid, check=False)
        adb("shell", "rm", "-f", HELPER_PID, HELPER_LOG, check=False)
        adb("forward", "--remove", f"tcp:{FORWARD_PORT}", check=False)
    except Exception:
        pass

atexit.register(cleanup)

# The disposable emulator has no physical Shizuku pairing. Seed only the
# persisted "previously paired" state; run the actual shell helper as UID 2000.
# The helper token is test-only. It is not a release credential.
adb("shell", "pm", "grant", PACKAGE, "android.permission.WRITE_SECURE_SETTINGS")
helper_token = "0123456789abcdef0123456789abcdef0123456789abcdef"
seed_script = (
    "cd /data/user/0/" + PACKAGE + " 2>/dev/null || cd /data/data/" + PACKAGE + " 2>/dev/null || exit 20; "
    "test -d shared_prefs || exit 21; "
    "sed '/name=\\\"bg_paired\\\"/d; /name=\\\"a11y_restored_at\\\"/d; /name=\\\"bg_token\\\"/d; "
    "s#</map>#<boolean name=\\\"bg_paired\\\" value=\\\"true\\\" />"
    "<long name=\\\"a11y_restored_at\\\" value=\\\"0\\\" />"
    "<string name=\\\"bg_token\\\">" + helper_token + "</string></map>#' "
    "shared_prefs/buddy.xml > shared_prefs/buddy.xml.tmp && "
    "cat shared_prefs/buddy.xml.tmp > shared_prefs/buddy.xml && "
    "rm shared_prefs/buddy.xml.tmp && echo BUDDY_PREFS_SEEDED"
)
identity = adb("shell", "run-as " + PACKAGE + " id", check=False)
if not identity.startswith("uid=") or "uid=2000" in identity:
    raise SystemExit("FAIL: run-as did not switch to the Buddy app UID: " + repr(identity))
seed = run_as(seed_script)
if "BUDDY_PREFS_SEEDED" not in seed:
    diagnostics = run_as(
        "echo ---identity---; id; echo ---cwd---; pwd; "
        "echo ---data-dirs---; ls -ld /data/user/0/" + PACKAGE + " /data/data/" + PACKAGE + " 2>&1; "
        "echo ---prefs-dir---; ls -ld /data/user/0/" + PACKAGE + "/shared_prefs /data/data/" + PACKAGE + "/shared_prefs 2>&1; "
        "echo ---prefs-files---; ls -la /data/user/0/" + PACKAGE + "/shared_prefs 2>&1"
    )
    raise SystemExit("FAIL: could not seed helper prerequisites: " + repr(seed) + "\\nDiagnostics:\\n" + diagnostics)


prefs_text = adb("shell", "run-as " + PACKAGE + " cat shared_prefs/buddy.xml")
try:
    prefs = ET.fromstring(prefs_text)
except ET.ParseError as error:
    raise SystemExit(f"FAIL: Buddy preferences XML is invalid: {error}") from error

def pref_string(name):
    node = next((item for item in prefs.findall("string") if item.attrib.get("name") == name), None)
    return node.text if node is not None else None

def pref_boolean(name):
    node = next((item for item in prefs.findall("boolean") if item.attrib.get("name") == name), None)
    return node is not None and node.attrib.get("value") == "true"

def pref_long(name):
    node = next((item for item in prefs.findall("long") if item.attrib.get("name") == name), None)
    return node is not None and node.attrib.get("value") == "0"

if not pref_boolean("a11y_wanted"):
    raise SystemExit("FAIL: preceding Accessibility smoke did not leave a11y_wanted=true")
if not pref_boolean("bg_paired"):
    raise SystemExit("FAIL: could not seed the required Background-paired prerequisite")
if not pref_long("a11y_restored_at"):
    raise SystemExit("FAIL: could not reset the Accessibility recovery cooldown")
if pref_string("bg_token") != helper_token:
    raise SystemExit("FAIL: could not seed the shell helper authentication token")
mcp_token = pref_string("token")
if not mcp_token:
    raise SystemExit("FAIL: MCP token missing; run the Accessibility smoke first")

before = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
if SERVICE not in before:
    raise SystemExit("FAIL: Buddy was not enabled before force-stop: " + before)

apk_line = adb("shell", "pm", "path", PACKAGE).strip()
if not apk_line.startswith("package:"):
    raise SystemExit("FAIL: could not locate Buddy APK for shell helper")
apk_path = apk_line.split(":", 1)[1]
helper_command = (
    f"CLASSPATH='{apk_path}' app_process /system/bin "
    f"app.buddy.assistant.ShellLooperSmoke 8771 {helper_token} {mcp_token} stay "
    f"> {HELPER_LOG} 2>&1 & echo $! > {HELPER_PID}"
)
adb("shell", "/system/bin/sh", "-c", helper_command)
adb("forward", f"tcp:{FORWARD_PORT}", "tcp:8771")

# Wait for the real authenticated shell helper listener, not a short-lived probe.
helper_ready = False
for _ in range(15):
    try:
        with socket.create_connection(("127.0.0.1", FORWARD_PORT), timeout=1):
            helper_ready = True
            break
    except OSError:
        time.sleep(1)
if not helper_ready:
    print(adb("shell", "cat", HELPER_LOG, check=False))
    raise SystemExit("FAIL: persistent shell-UID helper did not open port 8771")

# Ask ActivityManager to crash Buddy without force-stopping the package.
# run-as cannot signal another app process on Android 10 because SELinux denies
# the signal even when the numeric UID matches. am crash uses the system's own
# process-management path and should preserve the enabled Accessibility setting.
buddy_pid = adb("shell", "pidof", PACKAGE, check=False).split()
if not buddy_pid or not buddy_pid[0].isdigit():
    raise SystemExit("FAIL: Buddy app process was not running before the crash test")
# Start a deliberately long safe tool call, wait until its durable "running" marker exists,
# then crash Buddy. A retry after recovery must be rejected as outcome-unknown, not re-executed.
interrupted_body = json.dumps({
    "jsonrpc": "2.0",
    "id": "idem-interrupted-1",
    "method": "tools/call",
    "params": {"name": "wait", "arguments": {"ms": 5000}},
})
interrupted_headers = {
    "Authorization": "Bearer " + mcp_token,
    "Content-Type": "application/json",
    "Accept": "application/json",
    "X-Request-Id": "buddy-contract-idempotency-interrupted",
}

def issue_interrupted_call():
    connection = http.client.HTTPConnection("127.0.0.1", 18765, timeout=10)
    connection.request("POST", "/mcp", body=interrupted_body, headers=interrupted_headers)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, data

with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
    interrupted_future = executor.submit(issue_interrupted_call)
    running_marker = False
    marker_deadline = time.time() + 4
    while time.time() < marker_deadline:
        operation_store = run_as("cat shared_prefs/mcp_operations.xml 2>/dev/null")
        if "running" in operation_store:
            running_marker = True
            break
        time.sleep(0.1)
    if not running_marker:
        raise SystemExit("FAIL: MCP did not persist the in-flight operation marker before execution")
    adb("shell", "am", "crash", PACKAGE, check=False)
    try:
        interrupted_future.result(timeout=5)
    except Exception:
        # The client connection is expected to close when Android kills the MCP process.
        pass

crash_deadline = time.time() + 15
restarted_pid = buddy_pid[0]
while time.time() < crash_deadline:
    current = adb("shell", "pidof", PACKAGE, check=False).split()
    if not current or current[0] != buddy_pid[0]:
        restarted_pid = current[0] if current else ""
        break
    time.sleep(1)
if restarted_pid == buddy_pid[0]:
    raise SystemExit("FAIL: ActivityManager crash request did not terminate/restart Buddy; original PID remains " + buddy_pid[0])
time.sleep(2)
after_crash = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
if SERVICE not in after_crash:
    raise SystemExit("FAIL: Android removed Buddy Accessibility after app-process crash; this is not a valid crash-recovery state")

deadline = time.time() + 40
enabled = ""
service_dump = ""
accessibility = ""
while time.time() < deadline:
    enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
    accessibility = adb("shell", "dumpsys", "accessibility")
    service_dump = adb("shell", "dumpsys", "activity", "services", PACKAGE)
    if SERVICE in enabled and "BuddyService" in service_dump and "hasBound=true" in service_dump:
        break
    time.sleep(1)

if SERVICE not in enabled or "BuddyService" not in service_dump or "hasBound=true" not in service_dump:
    print("Crash-recovery diagnostics:")
    print("enabled before process crash=" + before)
    print("enabled after process crash=" + after_crash)
    print("enabled after crash recovery=" + enabled)
    print("accessibility_enabled=" + adb("shell", "settings", "get", "secure", "accessibility_enabled"))
    print("Accessibility service dump:")
    print(accessibility[-8000:])
    print("Activity service dump:")
    print(service_dump[-8000:])
    print("Buddy logs:")
    print(adb("logcat", "-d", "-s", "BuddyService:I", "BuddyService:W", "BuddyService:E", "BuddyApp:I", "BuddyApp:W", "BuddyApp:E"))
    print("Shell helper log:")
    print(adb("shell", "cat", HELPER_LOG, check=False))
    raise SystemExit("FAIL: Buddy Accessibility did not return to a live bound state after app-process crash")

# Exercise the distinct failure seen on the phone: Buddy is still listed as enabled,
# but its service process/binding is gone. Keep a second (uninstalled) component
# in the setting as a sentinel so the test proves the helper preserves other entries.
adb("shell", "am", "force-stop", PACKAGE)
time.sleep(2)
sentinel = "com.example.keep/.KeepAccessibility"
seed_list = SERVICE + ":" + sentinel
adb("shell", "settings", "put", "secure", "enabled_accessibility_services", seed_list)
reset_cooldown = (
    "cd /data/user/0/" + PACKAGE + " 2>/dev/null || cd /data/data/" + PACKAGE + " 2>/dev/null || exit 20; "
    "test -d shared_prefs || exit 21; "
    "sed 's#<long name=\\\"a11y_restored_at\\\" value=\\\"[^\\\"]*\\\" />#"
    "<long name=\\\"a11y_restored_at\\\" value=\\\"0\\\" />#' "
    "shared_prefs/buddy.xml > shared_prefs/buddy.xml.tmp && "
    "cat shared_prefs/buddy.xml.tmp > shared_prefs/buddy.xml && "
    "rm shared_prefs/buddy.xml.tmp && echo BUDDY_COOLDOWN_RESET"
)
reset = run_as(reset_cooldown)
if "BUDDY_COOLDOWN_RESET" not in reset:
    raise SystemExit("FAIL: could not reset the recovery cooldown for the listed-but-unbound case: " + reset)

adb("logcat", "-c")
adb("shell", "monkey", "-p", PACKAGE, "1")
deadline = time.time() + 40
enabled = ""
service_dump = ""
while time.time() < deadline:
    enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
    service_dump = adb("shell", "dumpsys", "activity", "services", PACKAGE)
    if SERVICE in enabled and sentinel in enabled and "hasBound=true" in service_dump:
        break
    time.sleep(1)

if SERVICE not in enabled or sentinel not in enabled or "hasBound=true" not in service_dump:
    print("Listed-but-unbound recovery diagnostics:")
    print("enabled services=" + enabled)
    print("Activity service dump:")
    print(service_dump[-8000:])
    print("Buddy logs:")
    print(adb("logcat", "-d", "-s", "BuddyService:I", "BuddyService:W", "BuddyService:E", "BuddyApp:I", "BuddyApp:W", "BuddyApp:E"))
    print("Shell helper log:")
    print(adb("shell", "cat", HELPER_LOG, check=False))
    raise SystemExit("FAIL: recovery did not rebind an already-listed Buddy service while preserving another entry")

# A normal app start must let Android bind Accessibility before the delayed recovery window.
time.sleep(16)
startup_logs = adb("logcat", "-d", "-s", "BuddyApp:I", "BuddyApp:W", "BuddyApp:E")
if "Accessibility startup recovery cancelled: service connected" not in startup_logs:
    print("Startup recovery lifecycle diagnostics:")
    print("BuddyApp and BuddyService logs:")
    print(adb("logcat", "-d", "-s", "BuddyApp:V", "BuddyService:V"))
    print("Activity service dump:")
    print(adb("shell", "dumpsys", "activity", "services", PACKAGE)[-8000:])
    print("enabled Accessibility services:")
    print(adb("shell", "settings", "get", "secure", "enabled_accessibility_services"))
    raise SystemExit("FAIL: normal Accessibility bind did not cancel the pending startup recovery")
if "Accessibility recovery check started: startup" in startup_logs:
    print("Startup recovery lifecycle diagnostics:")
    print(startup_logs)
    raise SystemExit("FAIL: startup recovery ran despite the normal Accessibility service binding")

print("PASS: shell-UID helper rebound an already-listed Android 10 Accessibility service and preserved the other entry")
print("PASS: normal app startup bound Accessibility before the recovery window; no unnecessary remove/re-add occurred")
print("PASS: shell-UID helper restored Android 10 Accessibility; BuddyService hasBound=true")

# The MCP result cache must survive both the app-process crash and force-stop/rebind above.
replay_body = json.dumps({
    "jsonrpc": "2.0",
    "id": "idem-persisted-1",
    "method": "tools/call",
    "params": {"name": "wait", "arguments": {"ms": 350}},
})
replay_headers = {
    "Authorization": "Bearer " + mcp_token,
    "Content-Type": "application/json",
    "Accept": "application/json",
    "X-Request-Id": "buddy-contract-idempotency-persisted",
}
# A TCP handshake only proves that a socket was briefly bound. Require a real,
# authenticated JSON-RPC response before testing the persisted tool replay.
mcp_ready = False
last_probe_error = "no authenticated response"
ready_body = json.dumps({
    "jsonrpc": "2.0",
    "id": "recovery-ready",
    "method": "ping",
})
ready_headers = {
    "Authorization": "Bearer " + mcp_token,
    "Content-Type": "application/json",
    "Accept": "application/json",
}
for attempt in range(30):
    connection = http.client.HTTPConnection("127.0.0.1", 18765, timeout=3)
    try:
        connection.request("POST", "/mcp", body=ready_body, headers=ready_headers)
        probe_response = connection.getresponse()
        probe_body = probe_response.read()
        if probe_response.status == 200:
            probe_payload = json.loads(probe_body)
            if probe_payload.get("id") == "recovery-ready" and isinstance(probe_payload.get("result"), dict):
                mcp_ready = True
                break
            last_probe_error = "unexpected JSON-RPC ping response: " + repr(probe_payload)
        else:
            last_probe_error = "authenticated ping returned HTTP " + str(probe_response.status)
    except (OSError, http.client.HTTPException, json.JSONDecodeError) as error:
        last_probe_error = type(error).__name__ + ": " + str(error)
    finally:
        connection.close()
    time.sleep(1)
if not mcp_ready:
    print("MCP authenticated-readiness failure: " + last_probe_error)
    print("MCP listener diagnostics:")
    print(adb("shell", "cat", "/proc/net/tcp", "/proc/net/tcp6", check=False)[-8000:])
    print("Buddy process diagnostics:")
    print(adb("shell", "pidof", PACKAGE, check=False))
    print(adb("shell", "dumpsys", "activity", "services", PACKAGE, check=False)[-8000:])
    print("Buddy MCP and lifecycle logs:")
    print(adb("logcat", "-d", "-s", "BuddyMcp:I", "BuddyMcp:W", "BuddyMcp:E",
              "BuddyService:I", "BuddyService:W", "BuddyService:E",
              "BuddyApp:I", "BuddyApp:W", "BuddyApp:E"))
    raise SystemExit("FAIL: authenticated MCP ping did not return after Accessibility recovery")
started = time.monotonic()
connection = http.client.HTTPConnection("127.0.0.1", 18765, timeout=10)
try:
    connection.request("POST", "/mcp", body=replay_body, headers=replay_headers)
    response = connection.getresponse()
    response_body = response.read()
except (OSError, http.client.HTTPException) as error:
    print("Persistent MCP replay transport failure: " + type(error).__name__ + ": " + str(error))
    print(adb("logcat", "-d", "-s", "BuddyMcp:I", "BuddyMcp:W", "BuddyMcp:E",
              "BuddyService:I", "BuddyService:W", "BuddyService:E"))
    raise SystemExit("FAIL: authenticated MCP was ready but the persisted replay connection closed") from error
finally:
    connection.close()
replay_duration = time.monotonic() - started
if response.status != 200:
    raise SystemExit("FAIL: persistent MCP replay returned HTTP {}".format(response.status))
try:
    replay = json.loads(response_body)
except json.JSONDecodeError as error:
    raise SystemExit("FAIL: persistent MCP replay returned invalid JSON: {}".format(error))
if replay.get("id") != "idem-persisted-1" or "result" not in replay:
    raise SystemExit("FAIL: MCP did not replay the completed operation after process restart: {!r}".format(replay))
if replay_duration > 0.5:
    raise SystemExit("FAIL: MCP re-executed the persisted operation instead of replaying it ({:.2f}s)".format(replay_duration))
print("PASS: completed MCP operation was replayed after Buddy process crash and force-stop without re-execution")

# The in-flight operation was killed with the process. Its durable running marker must block retries.
interrupted_headers["X-Request-Id"] = "buddy-contract-idempotency-interrupted"
started = time.monotonic()
connection = http.client.HTTPConnection("127.0.0.1", 18765, timeout=10)
connection.request("POST", "/mcp", body=interrupted_body, headers=interrupted_headers)
response = connection.getresponse()
interrupted_response_body = response.read()
connection.close()
retry_duration = time.monotonic() - started
if response.status != 200:
    raise SystemExit("FAIL: interrupted MCP operation retry returned HTTP {}".format(response.status))
try:
    interrupted_retry = json.loads(interrupted_response_body)
except json.JSONDecodeError as error:
    raise SystemExit("FAIL: interrupted operation retry returned invalid JSON: {}".format(error))
if interrupted_retry.get("error", {}).get("code") != -32003:
    raise SystemExit("FAIL: interrupted operation was not marked outcome-unknown: {!r}".format(interrupted_retry))
if retry_duration > 0.5:
    raise SystemExit("FAIL: interrupted MCP operation was re-executed after restart ({:.2f}s)".format(retry_duration))
print("PASS: interrupted MCP operation was not repeated after Buddy process crash and force-stop")
