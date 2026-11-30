import re
import subprocess
import time
import xml.etree.ElementTree as ET


def adb(*args, capture=False):
    if capture:
        return subprocess.check_output(["adb", *args], text=True)
    subprocess.run(["adb", *args], check=True)


def tap_text(label):
    adb("shell", "uiautomator", "dump", "/sdcard/buddy-ui.xml")
    xml = adb("exec-out", "cat", "/sdcard/buddy-ui.xml", capture=True)
    root = ET.fromstring(xml)
    node = next(
        (n for n in root.iter("node")
         if n.attrib.get("text") == label and n.attrib.get("clickable") == "true"),
        None,
    )
    if node is None:
        node = next((n for n in root.iter("node") if n.attrib.get("text") == label), None)
    if node is None:
        raise SystemExit(f"FAIL: UI text not found: {label}")
    match = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.attrib["bounds"])
    if match is None:
        raise SystemExit(f"FAIL: Could not parse bounds for {label}")
    x1, y1, x2, y2 = map(int, match.groups())
    adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
    time.sleep(3)
    print(f"Tapped: {label}")


tap_text("Settings")
tap_text("Background and automation")
tap_text("Background mode")

activities = adb("shell", "dumpsys", "activity", "activities", capture=True)
if "BackgroundActivity" not in activities:
    raise SystemExit("FAIL: BackgroundActivity is not active after UI navigation")

adb("shell", "pidof", "app.buddy.assistant")
logs = adb("logcat", "-d", "-s", "AndroidRuntime:E", capture=True)
if "FATAL EXCEPTION" in logs:
    print(logs)
    raise SystemExit("FAIL: BackgroundActivity crashed on Android 10 without Shizuku")

print("PASS: Settings -> Background and automation -> Background mode opens BackgroundActivity without Shizuku")
