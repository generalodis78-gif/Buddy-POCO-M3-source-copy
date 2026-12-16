#!/usr/bin/env python3
"""Exercise Android 10 Accessibility-backed MCP tools and API-29-safe classes."""
import http.client
import json
import re
import subprocess
import time
import xml.etree.ElementTree as ET


def adb(*args, check=True):
    result = subprocess.run(
        ["adb", *args], text=True, capture_output=True, timeout=45, check=False
    )
    if check and result.returncode:
        raise SystemExit(
            f"FAIL: adb {' '.join(args)} returned {result.returncode}\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result.stdout + result.stderr


def mcp(token, name, arguments=None, request_id=1):
    body = json.dumps({
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    })
    conn = http.client.HTTPConnection("127.0.0.1", 18765, timeout=20)
    conn.request("POST", "/mcp", body=body, headers={
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    response = conn.getresponse()
    payload = response.read()
    conn.close()
    if response.status != 200:
        raise SystemExit(
            f"FAIL: authenticated MCP {name} returned HTTP {response.status}: "
            f"{payload[:1000]!r}"
        )
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"FAIL: MCP {name} returned invalid JSON: {payload[:1000]!r}") from exc
    if "error" in data:
        raise SystemExit(f"FAIL: MCP {name} JSON-RPC error: {data['error']}")
    result = data.get("result", {})
    if result.get("isError"):
        raise SystemExit(f"FAIL: MCP {name} tool error: {result}")
    texts = [
        item.get("text", "")
        for item in result.get("content", [])
        if item.get("type") == "text"
    ]
    return "\n".join(texts)


# Wait for onServiceConnected to finish; an enabled setting or a pending bind is not enough.
startup = ""
for _ in range(30):
    startup = adb("logcat", "-d", "-s", "BuddyService:I")
    if "Accessibility service startup sequence finished" in startup:
        break
    time.sleep(1)
if "Accessibility service startup sequence finished" not in startup:
    activity = adb("shell", "dumpsys", "activity", "services", "app.buddy.assistant")
    raise SystemExit("FAIL: Buddy AccessibilityService never completed onServiceConnected\\n"
                     + startup[-4000:] + "\\n" + activity[-4000:])

# The debug-only smoke APK is debuggable, so read the generated per-install MCP token
# without exposing it in CI logs.
prefs = adb("shell", "run-as", "app.buddy.assistant", "cat",
            "shared_prefs/buddy.xml")
try:
    root = ET.fromstring(prefs)
except ET.ParseError as exc:
    raise SystemExit(f"FAIL: Buddy preferences XML is unreadable: {exc}") from exc
token = next(
    (node.text for node in root.findall("string") if node.attrib.get("name") == "token"),
    None,
)
if not token or not re.fullmatch(r"[0-9a-f]{48}", token):
    raise SystemExit("FAIL: Buddy did not persist a valid local MCP token")
# Simulate the Shizuku process topology: app_process already has a process main
# Looper, then Shell.main() is invoked on a separate worker thread. The probe
# exits after checking the real helper listener, so 8771 must be idle afterwards.
apk_line = adb("shell", "pm", "path", "app.buddy.assistant").strip()
if not apk_line.startswith("package:"):
    raise SystemExit(f"FAIL: could not locate Buddy APK for app_process: {apk_line}")
apk_path = apk_line.split(":", 1)[1]
looper_command = (
    "echo BUDDY_APP_PROCESS_BEGIN; "
    f"CLASSPATH='{apk_path}' app_process /system/bin "
    f"app.buddy.assistant.ShellLooperSmoke 8771 looper-smoke-only {token}; "
    "rc=$?; echo BUDDY_APP_PROCESS_EXIT:$rc; exit $rc"
)
looper_result = subprocess.run(
    ["adb", "shell", "sh", "-c", looper_command],
    text=True, capture_output=True, timeout=20, check=False,
)
looper_probe = (
    looper_result.stdout + looper_result.stderr
    + f"\\n[adb shell exit code: {looper_result.returncode}]"
)
if "PASS: Shell opened port 8771" not in looper_probe:
    raise SystemExit("FAIL: Shizuku-style helper Looper smoke test failed:\\n" + looper_probe[-5000:])
print("PASS: Shizuku-style existing-main-Looper path starts the 8771 helper listener")

# read_screen exercises Tools.windows(), AccessibilityNodeInfo traversal and the
# API-29 stateDescription fallback through the real authenticated MCP path.
screen = mcp(token, "read_screen", request_id=1)
if not re.search(r"Screen\s+\d+x\d+\s+px", screen):
    raise SystemExit(f"FAIL: read_screen returned no screen dimensions: {screen[:1200]}")
print("PASS: authenticated read_screen traverses Android 10 accessibility windows")

# A harmless Back action enters the stepped-tool path and forces StepLog to load.
# On API 29 this must not resolve Android 11 screenshot callback/result classes.
back = mcp(token, "press", {"button": "back"}, request_id=2)
if "Pressed" not in back:
    raise SystemExit(f"FAIL: accessibility Back action did not complete: {back[:1200]}")
print("PASS: stepped phone action loads StepLog without Android 11 class-linkage errors")

# The real-screen screenshot tool is API 30+ only. On Android 10 it must
# return a clear unsupported message without resolving the absent callback class.
screenshot = mcp(token, "screenshot", request_id=3)
if "requires Android 11 (API 30)" not in screenshot:
    raise SystemExit("FAIL: Android 10 screenshot tool did not return its API-29 fallback: "
                     + screenshot[:1200])
print("PASS: screenshot tool degrades gracefully on Android 10 without API linkage errors")

time.sleep(2)
logs = adb("logcat", "-d", "-s", "AndroidRuntime:E")
bad = [
    marker for marker in (
        "FATAL EXCEPTION", "NoSuchMethodError", "NoClassDefFoundError",
        "NetworkOnMainThreadException",
    ) if marker in logs
]
if bad:
    raise SystemExit("FAIL: Android 10 runtime errors after accessibility MCP calls: "
                     + ", ".join(bad) + "\n" + logs[-6000:])
print("PASS: no Android 10 fatal/API-linkage errors during Accessibility MCP calls")
