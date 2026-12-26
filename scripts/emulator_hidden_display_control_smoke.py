#!/usr/bin/env python3
"""Exercise the real Shizuku shell helper's hidden-display control path on API 29."""
import atexit
import socket
import re
import subprocess
import time
import xml.etree.ElementTree as ET

PACKAGE = "app.buddy.assistant"
HELPER_PORT = 18771
FORWARD_PORT = 18772
CHAT = "controlsmoke"
helper_process = None
helper_pid = None
HELPER_TOKEN = "0123456789abcdef0123456789abcdef0123456789abcdef"


def adb(*args, check=True, timeout=30):
    result = subprocess.run(
        ["adb", *args], text=True, capture_output=True, timeout=timeout, check=False
    )
    output = (result.stdout or "") + (result.stderr or "")
    if check and result.returncode:
        raise SystemExit(
            f"FAIL: adb {' '.join(args)} returned {result.returncode}\n{output[-4000:]}"
        )
    return output.strip()


def receive_line(sock):
    data = bytearray()
    while not data.endswith(b"\n"):
        part = sock.recv(1)
        if not part:
            raise RuntimeError("helper closed the socket before its response")
        data.extend(part)
        if len(data) > 4096:
            raise RuntimeError("helper response header is too long")
    return bytes(data[:-1]).decode("utf-8", "replace")


def helper(command):
    with socket.create_connection(("127.0.0.1", FORWARD_PORT), timeout=10) as sock:
        sock.settimeout(30)
        sock.sendall((HELPER_TOKEN + "\n" + command + "\n").encode("utf-8"))
        header = receive_line(sock)
        if not header.startswith("OK"):
            raise RuntimeError(f"{command.split(chr(9), 1)[0]} failed: {header}")
        if command.startswith("frame\t") or command == "physical-frame":
            size = int(header[3:].strip())
            body = bytearray()
            while len(body) < size:
                part = sock.recv(min(65536, size - len(body)))
                if not part:
                    raise RuntimeError("helper returned a truncated frame")
                body.extend(part)
            return bytes(body)
        return header[3:].strip() if len(header) > 3 else ""


def cleanup():
    global helper_process, helper_pid
    if helper_process is not None and helper_process.poll() is None:
        try:
            helper("quit")
        except Exception:
            pass
        if helper_pid is not None:
            adb("shell", "kill", str(helper_pid), check=False)
        try:
            helper_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            helper_process.terminate()
            try:
                helper_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                helper_process.kill()
                helper_process.wait(timeout=5)
    try:
        adb("forward", "--remove", f"tcp:{FORWARD_PORT}", check=False)
    except Exception:
        pass

atexit.register(cleanup)

# Read the install-local MCP token. Shell.main checks that the real Buddy MCP
# endpoint is alive before it opens the Shizuku-compatible helper listener.
prefs_text = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
root = ET.fromstring(prefs_text)
mcp_token = next(
    (node.text for node in root.findall("string") if node.attrib.get("name") == "token"),
    None,
)
if not mcp_token:
    raise SystemExit("FAIL: local MCP token is missing")

apk_line = adb("shell", "pm", "path", PACKAGE).splitlines()[0]
if not apk_line.startswith("package:"):
    raise SystemExit("FAIL: Buddy APK path was not found")
apk_path = apk_line.split(":", 1)[1]
helper_command = (
    f"CLASSPATH='{apk_path}' app_process /system/bin "
    f"app.buddy.assistant.ShellLooperSmoke {HELPER_PORT} {HELPER_TOKEN} {mcp_token} stay"
)
# Keep app_process in the foreground of this adb shell transport. Do not detach
# it with '&' or replace the shell with exec: the host retains the session and
# can capture startup errors and terminate the exact helper PID after the test.
# Install the forward before the listener starts. Otherwise a very fast helper
# can bind and pass its own loopback readiness probe before adb has installed
# the host-side forward, creating a false-negative startup race.
adb("forward", f"tcp:{FORWARD_PORT}", f"tcp:{HELPER_PORT}")
helper_process = subprocess.Popen(
    # adb shell already starts the device shell; pass the full command as one
    # argument so the helper's CLASSPATH assignment and app_process invocation
    # are not split into positional arguments to a second, empty shell -c.
    ["adb", "shell", helper_command],
    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
)

ready = False
for _ in range(45):
    try:
        answer = helper("ping")
        if answer.startswith("16 "):
            fields = answer.split()
            if len(fields) > 1 and fields[1].isdigit():
                helper_pid = int(fields[1])
            ready = True
            break
    except Exception:
        if helper_process.poll() is not None:
            break
        time.sleep(1)
if not ready:
    # Preserve process and service diagnostics before terminating the host-side
    # adb transport. This distinguishes a dead app_process from a live helper
    # blocked before bind(), and records Shizuku/MCP startup exceptions.
    process_state = adb("shell", "ps", "-A", check=False)
    shizuku_log = adb("logcat", "-d", "-s", "BuddyShizuku:E", "BuddyMcp:E", check=False)
    runtime = adb("logcat", "-d", "-t", "700", check=False)
    helper_output = ""
    helper_status = None
    if helper_process is not None:
        helper_status = helper_process.poll()
        if helper_status is None:
            helper_process.terminate()
        try:
            helper_output = helper_process.communicate(timeout=5)[0] or ""
        except subprocess.TimeoutExpired:
            helper_process.kill()
            helper_output = helper_process.communicate()[0] or ""
    raise SystemExit(
        "FAIL: authenticated shell helper did not become ready"
        + "\\nhelper adb-process exit=" + repr(helper_status)
        + "\\nhelper process output=" + helper_output[-5000:]
        + "\\napp_process state=" + process_state[-5000:]
        + "\\nBuddy/Shizuku errors=" + shizuku_log[-5000:]
        + "\\nrecent runtime log=" + runtime[-9000:]
    )

# Android 10 has no Accessibility screenshot API. Verify the shell-UID helper can
# capture the physical display separately from the hidden virtual display.
physical_png = helper("physical-frame")
if len(physical_png) <= 1000 or not physical_png.startswith(b"\x89PNG\r\n\x1a\n"):
    raise SystemExit(f"FAIL: physical display screencap did not return a valid PNG ({len(physical_png)} bytes)")
print(f"PASS: physical display screenshot captured through shell helper ({len(physical_png)} bytes)")

display_id = helper(f"open\t{CHAT}\t480\t800\t240")
if not display_id.isdigit() or int(display_id) <= 0:
    raise SystemExit(f"FAIL: helper did not create an isolated virtual display: {display_id!r}")
print(f"PASS: shell helper created hidden display {display_id} on Android 10")

power_state = helper("power")
if "sdk=29" not in power_state or "mode=device" not in power_state:
    raise SystemExit(f"FAIL: API 29 must use device-wide PowerManager.isInteractive(): {power_state!r}")
print(f"PASS: Android 10 uses the legacy device-wide interactivity API: {power_state}")

dimensions = helper(f"size\t{CHAT}")
if dimensions != "480 800":
    raise SystemExit(f"FAIL: hidden display dimensions are incorrect: {dimensions!r}")
print(f"PASS: helper reports the active hidden display size as {dimensions}")

resolved = adb(
    "shell", "cmd", "package", "resolve-activity", "--brief", "--user", "0",
    "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
    "com.android.settings", check=False,
)
component = next((line.strip() for line in reversed(resolved.splitlines()) if "/" in line), "")
if not component:
    component = "com.android.settings/.Settings"
opened = helper(f"start\t{CHAT}\t{component}")
if "Error" in opened or "Exception" in opened:
    raise SystemExit(f"FAIL: could not launch Settings on hidden display: {opened}")
# Wait until the target Activity has drawn its real application window.
# A valid JPEG can still be only the launch splash screen; injecting into that
# transient window produces ACTION_CANCEL even though the virtual display is focused.
window_ready = False
window_snapshot = ""
activity_snapshot = ""
for _ in range(60):
    activity_snapshot = adb("shell", "dumpsys", "activity", "activities", check=False)
    display_marker = f"Display #{display_id}"
    display_start = activity_snapshot.find(display_marker)
    display_end = activity_snapshot.find("Display #", display_start + len(display_marker)) if display_start >= 0 else -1
    display_block = (
        activity_snapshot[display_start:display_end if display_end >= 0 else len(activity_snapshot)]
        if display_start >= 0 else ""
    )
    activity_on_target_display = (
        "com.android.settings" in display_block
        and "ResumedActivity:" in display_block
    )

    window_snapshot = adb("shell", "dumpsys", "window", "displays", check=False)
    component_at = window_snapshot.find("component=com.android.settings/")
    activity_start = window_snapshot.rfind("Activity #", 0, component_at) if component_at >= 0 else -1
    next_activity = window_snapshot.find("\n          Activity #", component_at) if component_at >= 0 else -1
    activity_window = (
        window_snapshot[activity_start:next_activity if next_activity >= 0 else len(window_snapshot)]
        if activity_start >= 0 else ""
    )
    activity_drawn = (
        "reportedDrawn=true" in activity_window
        and "firstWindowDrawn=true" in activity_window
    )
    splash_gone = "Splash Screen com.android.settings" not in window_snapshot
    if activity_on_target_display and activity_drawn and splash_gone:
        window_ready = True
        break
    time.sleep(0.5)
if not window_ready:
    raise SystemExit(
        "FAIL: Settings was not resumed on the requested hidden display and fully drawn"
        + "\\n--- ACTIVITY DISPLAY DUMP ---\\n" + activity_snapshot[-12000:]
        + "\\n--- WINDOW DISPLAYS ---\\n" + window_snapshot[-12000:]
    )
print(f"PASS: Settings is resumed on hidden display {display_id} and its application window is fully drawn")

# Move the existing Activity stack to the physical display and back. The same stack ID
# must survive both moves; launching a second copy of Settings is not an acceptable pass.
handoff = helper(f"move-to-user\\t{CHAT}\\tcom.android.settings")
try:
    stack_id = int(handoff.split()[0])
except Exception:
    raise SystemExit(f"FAIL: helper did not return a verified stack id for physical handoff: {handoff!r}")
stack_dump = adb("shell", "cmd", "activity", "stack", "list", check=False)
stack_header = re.search(rf"(?m)^Stack id={stack_id}\\b[^\\r\\n]*\\bdisplayId=0\\b", stack_dump)
stack_task = re.search(r"(?m)^\\s+taskId=\\d+:\\s+com\\.android\\.settings/", stack_dump)
if not stack_header or not stack_task:
    raise SystemExit("FAIL: existing Settings stack was not verified on physical display 0")
tracked = helper(f"track-physical\\t{CHAT}\\tcom.android.settings")
if not tracked.startswith(str(stack_id) + " "):
    raise SystemExit(f"FAIL: helper did not persist the physical Settings task identity: {tracked!r}")
if f"{CHAT}={display_id}" not in helper("list"):
    raise SystemExit("FAIL: hidden display was destroyed during physical handoff")
print(f"PASS: existing Settings stack {stack_id} moved to physical display 0; hidden display {display_id} remained allocated")

restored = helper(f"move-to-background\\t{CHAT}")
if not restored.startswith(str(stack_id) + " "):
    raise SystemExit(f"FAIL: helper did not restore the same task stack: {restored!r}")
stack_dump = adb("shell", "cmd", "activity", "stack", "list", check=False)
stack_header = re.search(rf"(?m)^Stack id={stack_id}\\b[^\\r\\n]*\\bdisplayId={display_id}\\b", stack_dump)
stack_task = re.search(r"(?m)^\\s+taskId=\\d+:\\s+com\\.android\\.settings/", stack_dump)
if not stack_header or not stack_task:
    raise SystemExit("FAIL: the same Settings stack was not verified back on its original hidden display")
print(f"PASS: same Settings stack {stack_id} returned to hidden display {display_id} without relaunch")

frame = b""
for _ in range(12):
    frame = helper(f"frame\t{CHAT}\t0\t90")
    if len(frame) > 1000:
        break
    time.sleep(0.5)
if len(frame) <= 1000 or not frame.startswith(b"\xff\xd8"):
    raise SystemExit(f"FAIL: hidden display did not produce a valid JPEG frame ({len(frame)} bytes)")
print(f"PASS: screenshot frame captured from hidden display ({len(frame)} bytes)")

# Coordinate tap, scroll gesture, and Back are all sent to the virtual display id.
# If Android rejects injection, preserve the live display/input/window state before cleanup.
try:
    helper(f"gesture\t{CHAT}\t70\t240,190")
    helper(f"gesture\t{CHAT}\t350\t240,700\t240,180")
    helper(f"key\t{CHAT}\t4")
except Exception as error:
    display_state = adb("shell", "dumpsys", "display", check=False)
    input_state = adb("shell", "dumpsys", "input", check=False)
    window_state = adb("shell", "dumpsys", "window", "displays", check=False)
    runtime_state = adb("logcat", "-d", "-t", "500", check=False)
    raise SystemExit(
        "FAIL: hidden-display input injection was rejected: " + repr(error)
        + "\\n--- DISPLAY ---\\n" + display_state[-10000:]
        + "\\n--- INPUT ---\\n" + input_state[-14000:]
        + "\\n--- WINDOW DISPLAYS ---\\n" + window_state[-10000:]
        + "\\n--- LOGCAT ---\\n" + runtime_state[-12000:]
    )
time.sleep(1)
frame_after = helper(f"frame\t{CHAT}\t0\t90")
if len(frame_after) <= 1000 or not frame_after.startswith(b"\xff\xd8"):
    raise SystemExit("FAIL: hidden display stopped producing frames after input actions")
print("PASS: coordinate tap, swipe/scroll and Back were accepted on the hidden display")

# API 29 cannot sleep the virtual display independently; keep its last valid frame and resume after rest.
helper(f"rest\t{CHAT}")
rest_frame = helper(f"frame\t{CHAT}\t0\t90")
if len(rest_frame) <= 1000 or not rest_frame.startswith(b"\xff\xd8"):
    raise SystemExit("FAIL: resting display did not preserve its last valid frame")
helper(f"size\t{CHAT}")
fresh_frame = b""
for _ in range(12):
    fresh_frame = helper(f"frame\t{CHAT}\t0\t90")
    if len(fresh_frame) > 1000 and fresh_frame.startswith(b"\xff\xd8"):
        break
    time.sleep(0.5)
if len(fresh_frame) <= 1000 or not fresh_frame.startswith(b"\xff\xd8"):
    raise SystemExit("FAIL: display did not resume frame output after rest")
print("PASS: rest snapshot is retained and frame output resumes after wake")

# API 29 must refuse hidden-display operations while the physical display is off.
adb("shell", "input", "keyevent", "26")
time.sleep(2)
try:
    helper(f"size\t{CHAT}")
except RuntimeError as error:
    if "phone's screen is off" not in str(error):
        raise SystemExit(f"FAIL: screen-off refusal returned an unexpected error: {error}")
else:
    raise SystemExit("FAIL: hidden-display operation succeeded while the physical screen was off")
adb("shell", "input", "keyevent", "26")
recovered = False
for _ in range(20):
    try:
        if helper(f"size\t{CHAT}") == "480 800":
            recovered = True
            break
    except Exception:
        time.sleep(0.5)
if not recovered:
    raise SystemExit("FAIL: hidden display did not resume after the physical screen was turned back on")
print("PASS: screen-off is refused without waking the phone; operations resume after unlock")

listed = helper("list")
if f"{CHAT}=" not in listed:
    raise SystemExit(f"FAIL: active hidden display is missing from helper list: {listed!r}")
helper(f"close\t{CHAT}")
listed_after = helper("list")
if f"{CHAT}=" in listed_after:
    raise SystemExit(f"FAIL: hidden display was not released: {listed_after!r}")
print("PASS: hidden display is listed while active and released on close")

print(f"PASS: app launch and input were routed to non-default display {display_id}; display 0 was not targeted")
