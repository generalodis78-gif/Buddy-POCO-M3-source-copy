import re
import subprocess
import time
import xml.etree.ElementTree as ET


def adb(*args, capture=False, check=True):
    if capture:
        return subprocess.check_output(["adb", *args], text=True, stderr=subprocess.STDOUT)
    return subprocess.run(["adb", *args], check=check, text=True, capture_output=True)


def dump_ui():
    adb("shell", "uiautomator", "dump", "/sdcard/buddy-ui.xml")
    return adb("exec-out", "cat", "/sdcard/buddy-ui.xml", capture=True)


def tap_text(label):
    xml = dump_ui()
    root = ET.fromstring(xml)
    node = next(
        (n for n in root.iter("node")
         if n.attrib.get("text") == label and n.attrib.get("clickable") == "true"),
        None,
    )
    if node is None:
        node = next((n for n in root.iter("node") if n.attrib.get("text") == label), None)
    if node is None:
        print(f"UI hierarchy when looking for {label!r}:\\n{xml}")
        raise SystemExit(f"FAIL: UI text not found: {label}")
    match = re.search(r"\\[(\\d+),(\\d+)\\]\\[(\\d+),(\\d+)\\]", node.attrib["bounds"])
    if match is None:
        raise SystemExit(f"FAIL: Could not parse bounds for {label}: {node.attrib.get('bounds')}")
    x1, y1, x2, y2 = map(int, match.groups())
    adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
    time.sleep(3)
    print(f"Tapped: {label}")


# Open Buddy's own Settings menu explicitly. The launcher can show onboarding or Chats
# on a clean emulator, so assuming a visible bottom-nav "Settings" label is brittle.
adb("shell", "am", "start", "-n", "app.buddy.assistant/.SetupActivity")
time.sleep(3)
tap_text("Background and automation")
tap_text("Background mode")

activities = adb("shell", "dumpsys", "activity", "activities", capture=True)
if "BackgroundActivity" not in activities:
    raise SystemExit("FAIL: BackgroundActivity is not active after Settings navigation")

pid = adb("shell", "pidof", "app.buddy.assistant", capture=True).strip()
if not pid:
    raise SystemExit("FAIL: Buddy process is not running")
logs = adb("logcat", "-d", "-s", "AndroidRuntime:E", capture=True)
if "FATAL EXCEPTION" in logs:
    print(logs)
    raise SystemExit("FAIL: BackgroundActivity crashed on Android 10 without Shizuku")

print("PASS: Settings -> Background and automation -> Background mode opens BackgroundActivity without Shizuku")
