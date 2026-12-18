#!/usr/bin/env python3
"""Exercise the API-29 shell-helper recovery operation without force-stopping Buddy."""
import atexit
import base64
import socket
import subprocess
import time
import xml.etree.ElementTree as ET

PACKAGE = "app.buddy.assistant"
SERVICE = "app.buddy.assistant/app.buddy.assistant.BuddyService"
SHORT_SERVICE = "app.buddy.assistant/.BuddyService"
helper_process = None
helper_pid = None
HELPER_TOKEN = "0123456789abcdef0123456789abcdef0123456789abcdef"
FORWARD_PORT = 18771


def adb(*args, check=True):
    return subprocess.run(
        ["adb", *args], check=check, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=30
    ).stdout.strip()


def run_as(script):
    command = "run-as " + PACKAGE + " /system/bin/sh -c " + __import__("shlex").quote(script)
    return adb("shell", command, check=False)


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
    with socket.create_connection(("127.0.0.1", FORWARD_PORT), timeout=8) as sock:
        sock.settimeout(20)
        sock.sendall((HELPER_TOKEN + "\n" + command + "\n").encode("utf-8"))
        header = receive_line(sock)
        if not header.startswith("OK"):
            raise RuntimeError(header)
        if command.startswith("exec\t"):
            size = int(header[3:].strip())
            body = bytearray()
            while len(body) < size:
                part = sock.recv(min(65536, size - len(body)))
                if not part:
                    raise RuntimeError("truncated helper exec response")
                body.extend(part)
            return bytes(body).decode("utf-8", "replace")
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

# The disposable emulator has no physical Shizuku pairing. Seed only the
# already-paired preference and test-only helper token in Buddy's private prefs.
adb("shell", "pm", "grant", PACKAGE, "android.permission.WRITE_SECURE_SETTINGS")
seed_script = (
    "cd /data/user/0/" + PACKAGE + " 2>/dev/null || cd /data/data/" + PACKAGE + " 2>/dev/null || exit 20; "
    "test -d shared_prefs || exit 21; "
    "sed '/name=\\\"bg_paired\\\"/d; /name=\\\"bg_token\\\"/d; "
    "s#</map>#<boolean name=\\\"bg_paired\\\" value=\\\"true\\\" />"
    "<string name=\\\"bg_token\\\">" + HELPER_TOKEN + "</string></map>#' "
    "shared_prefs/buddy.xml > shared_prefs/buddy.xml.tmp && "
    "cat shared_prefs/buddy.xml.tmp > shared_prefs/buddy.xml && "
    "rm shared_prefs/buddy.xml.tmp && echo BUDDY_PREFS_SEEDED"
)
seed = run_as(seed_script)
if "BUDDY_PREFS_SEEDED" not in seed:
    raise SystemExit("FAIL: could not seed helper prerequisites: " + seed)

prefs_text = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
prefs = ET.fromstring(prefs_text)
mcp_token = next(
    (node.text for node in prefs.findall("string") if node.attrib.get("name") == "token"),
    None,
)
if not mcp_token:
    raise SystemExit("FAIL: MCP token missing; run the Accessibility smoke first")

before = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
if SERVICE not in before:
    raise SystemExit("FAIL: Buddy was not enabled before helper recovery: " + before)
service_dump = adb("shell", "dumpsys", "activity", "services", PACKAGE)
if "hasBound=true" not in service_dump:
    raise SystemExit("FAIL: Buddy Accessibility was not bound before helper recovery")

apk_line = adb("shell", "pm", "path", PACKAGE).strip()
if not apk_line.startswith("package:"):
    raise SystemExit("FAIL: could not locate Buddy APK for shell helper")
apk_path = apk_line.split(":", 1)[1]
helper_command = (
    f"CLASSPATH='{apk_path}' app_process /system/bin "
    f"app.buddy.assistant.ShellLooperSmoke 8771 {HELPER_TOKEN} {mcp_token} stay"
)
helper_process = subprocess.Popen(
    ["adb", "shell", "/system/bin/sh", "-c", helper_command],
    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
)
adb("forward", f"tcp:{FORWARD_PORT}", "tcp:8771")

ready = False
for _ in range(15):
    try:
        answer = helper("ping")
        if answer.startswith("14 "):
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
    output = ""
    if helper_process is not None:
        if helper_process.poll() is None:
            helper_process.terminate()
        try:
            output = helper_process.communicate(timeout=5)[0] or ""
        except subprocess.TimeoutExpired:
            helper_process.kill()
            output = helper_process.communicate()[0] or ""
    raise SystemExit("FAIL: persistent shell-UID helper did not open port 8771: " + output[-5000:])

# Keep Buddy enabled while adding an uninstalled sentinel. The helper then
# executes the same remove/re-add-only-Buddy operation as restoreThroughHelper().
sentinel = "com.example.keep/.KeepAccessibility"
seed_list = SERVICE + ":" + sentinel
adb("shell", "settings", "put", "secure", "enabled_accessibility_services", seed_list)
adb("shell", "settings", "put", "secure", "accessibility_enabled", "1")
recovery_command = (
    "l=$(settings get secure enabled_accessibility_services); "
    "[ \"$l\" = null ] && l=; "
    "oldifs=$IFS; IFS=:; set -- $l; IFS=$oldifs; n=; "
    "for s do case \"$s\" in '" + SERVICE + "'|'" + SHORT_SERVICE + "') ;; "
    "* ) if [ -n \"$n\" ]; then n=\"$n:$s\"; else n=\"$s\"; fi ;; esac; done; "
    "if [ \"$n\" != \"$l\" ]; then "
    "settings put secure enabled_accessibility_services \"$n\" || exit 4; sleep 1; fi; "
    "if [ -n \"$n\" ]; then n=\"$n:" + SERVICE + "\"; else n='" + SERVICE + "'; fi; "
    "settings put secure enabled_accessibility_services \"$n\" && "
    "settings put secure accessibility_enabled 1"
)
encoded = base64.b64encode(recovery_command.encode("utf-8")).decode("ascii")
result = helper("exec\t10\t" + encoded)
exit_code, _, output = result.partition("\n")
if exit_code.strip() != "0":
    raise SystemExit("FAIL: shell helper recovery command failed: " + repr(result))

deadline = time.time() + 35
enabled = ""
service_dump = ""
while time.time() < deadline:
    enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
    service_dump = adb("shell", "dumpsys", "activity", "services", PACKAGE)
    if SERVICE in enabled and sentinel in enabled and "hasBound=true" in service_dump:
        break
    time.sleep(1)

if SERVICE not in enabled or sentinel not in enabled or "hasBound=true" not in service_dump:
    print("enabled services=" + enabled)
    print("Activity service dump:")
    print(service_dump[-8000:])
    print("Buddy logs:")
    print(adb("logcat", "-d", "-s", "BuddyService:I", "BuddyService:W", "BuddyService:E",
              "BuddyApp:I", "BuddyApp:W", "BuddyApp:E"))
    print("Shell helper process output:")
    if helper_process is not None:
        if helper_process.poll() is None:
            helper_process.terminate()
        try:
            print(helper_process.communicate(timeout=5)[0] or "")
        except subprocess.TimeoutExpired:
            helper_process.kill()
            print(helper_process.communicate()[0] or "")
    raise SystemExit("FAIL: helper did not restore Buddy Accessibility while preserving another entry")

print("PASS: shell-UID helper toggled only Buddy's Android 10 Accessibility entry")
print("PASS: another enabled-services entry was preserved")
print("PASS: BuddyService returned to hasBound=true after helper recovery")
