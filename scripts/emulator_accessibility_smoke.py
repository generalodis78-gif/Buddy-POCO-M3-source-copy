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
    raise SystemExit("FAIL: Buddy AccessibilityService never completed onServiceConnected\n"
                     + startup[-4000:] + "\n" + activity[-4000:])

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
    f"app.buddy.assistant.ShellLooperSmoke 18770 looper-smoke-only {token}; "
    "rc=$?; echo BUDDY_APP_PROCESS_EXIT:$rc; exit $rc"
)
looper_result = subprocess.run(
    ["adb", "shell", "sh", "-c", looper_command],
    text=True, capture_output=True, timeout=45, check=False,
)
looper_probe = (
    looper_result.stdout + looper_result.stderr
    + f"\n[adb shell exit code: {looper_result.returncode}]"
)
if "PASS: Shell opened port 18770" not in looper_probe:
    raise SystemExit("FAIL: Shizuku-style helper Looper smoke test failed:\n" + looper_probe[-5000:])
print("PASS: Shizuku-style existing-main-Looper path starts the isolated helper listener on 18770")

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

# Explicit physical mode must use the real display's Accessibility tree and actions,
# even though the same Buddy installation also supports hidden-display control.
route = mcp(token, "display_control", {"action": "set", "mode": "physical"}, request_id=3)
if "Switched to physical" not in route:
    raise SystemExit(f"FAIL: explicit physical route was not selected: {route[:1200]}")
status = mcp(token, "display_control", {"action": "status"}, request_id=4)
if "Display route: physical" not in status:
    raise SystemExit(f"FAIL: physical route status is incorrect: {status[:1200]}")
opened = mcp(token, "open_app", {"app": "com.android.settings"}, request_id=5)
if "Error" in opened:
    raise SystemExit(f"FAIL: Settings did not open on the physical display: {opened[:1200]}")
time.sleep(2)
screen = mcp(token, "read_screen", request_id=6)
if not re.search(r"^Screen \d+x\d+", screen) or not re.search(r"^\s*\[\d+\]", screen, re.M):
    raise SystemExit(f"FAIL: physical read_screen did not return Settings Accessibility elements: {screen[:2500]}")
print("PASS: physical mode reads the real Settings Accessibility tree")

network_line = next((line for line in screen.splitlines()
                     if re.search(r"Network\s*&\s*internet", line, re.I)), None)
if not network_line:
    raise SystemExit(f"FAIL: Settings Network & internet node was not exposed: {screen[:2500]}")
network_id = int(re.search(r"\[(\d+)\]", network_line).group(1))
tapped = mcp(token, "tap", {"element": network_id}, request_id=7)
if "Error" in tapped:
    raise SystemExit(f"FAIL: physical Accessibility tap failed: {tapped[:1200]}")
network_screen = mcp(token, "read_screen", request_id=8)
if not re.search(r"Wi-?Fi|Internet", network_screen, re.I):
    raise SystemExit(f"FAIL: physical tap did not open Network settings: {network_screen[:2500]}")
print("PASS: physical Accessibility element tap opened Network settings")

scrolled = mcp(token, "scroll", {"direction": "down"}, request_id=9)
if "Scrolled" not in scrolled:
    raise SystemExit(f"FAIL: physical display scroll was not accepted: {scrolled[:1200]}")
print("PASS: physical display scroll was accepted")

mcp(token, "press", {"button": "back"}, request_id=10)
main_settings = mcp(token, "read_screen", request_id=11)
search_line = next((line for line in main_settings.splitlines()
                    if re.search(r"Search", line, re.I)), None)
if not search_line:
    raise SystemExit(f"FAIL: Settings search control was not exposed for physical typing: {main_settings[:2500]}")
search_id = int(re.search(r"\[(\d+)\]", search_line).group(1))
search_tap = mcp(token, "tap", {"element": search_id}, request_id=12)
if "Error" in search_tap:
    raise SystemExit(f"FAIL: physical tap on Settings search failed: {search_tap[:1200]}")
search_screen = mcp(token, "read_screen", request_id=13)
if "Search" not in search_screen and "search" not in search_screen.lower():
    raise SystemExit(f"FAIL: physical search field did not open: {search_screen[:2500]}")
typed = mcp(token, "type_text", {"text": "Wi-Fi"}, request_id=14)
if "Error" in typed:
    raise SystemExit(f"FAIL: physical Accessibility text entry failed: {typed[:1200]}")
typed_screen = mcp(token, "read_screen", request_id=15)
if "Wi-Fi" not in typed_screen and "wifi" not in typed_screen.lower():
    raise SystemExit(f"FAIL: physical text entry was not visible in Settings search: {typed_screen[:2500]}")
print("PASS: physical Accessibility text entry reached the Settings search field")
mcp(token, "press", {"button": "back"}, request_id=16)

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
