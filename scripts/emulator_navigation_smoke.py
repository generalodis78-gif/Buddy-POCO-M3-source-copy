import re
import subprocess
import time
import xml.etree.ElementTree as ET


def adb(*args, capture=False, check=True):
    command = ["adb", *args]
    if capture:
        return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT)
    return subprocess.run(command, check=check, text=True, capture_output=True)


def dump_ui():
    adb("shell", "uiautomator", "dump", "/sdcard/buddy-ui.xml")
    return adb("exec-out", "cat", "/sdcard/buddy-ui.xml", capture=True)


def tap_text(labels, prefer_bottom=False):
    if isinstance(labels, str):
        labels = [labels]
    xml = dump_ui()
    root = ET.fromstring(xml)
    nodes = list(root.iter("node"))
    matches = [n for n in nodes if n.attrib.get("text") in labels]
    if not matches:
        matches = [n for n in nodes if any(label.lower() in n.attrib.get("text", "").lower()
                                           for label in labels)]
    if not matches:
        print(f"UI hierarchy while looking for {labels}:\\n{xml}")
        raise SystemExit(f"FAIL: UI text not found: {labels}")
    bounds_re = re.compile(r"\\[(\\d+),(\\d+)\\]\\[(\\d+),(\\d+)\\]")
    if prefer_bottom:
        matches.sort(key=lambda n: int(bounds_re.search(n.attrib["bounds"]).group(4)), reverse=True)
    node = matches[0]
    parents = {child: parent for parent in nodes for child in list(parent)}
    target = node
    while target in parents and target.attrib.get("clickable") != "true":
        target = parents[target]
    match = bounds_re.search(target.attrib["bounds"])
    if match is None:
        raise SystemExit(f"FAIL: Could not parse bounds for {labels}: {target.attrib.get('bounds')}")
    x1, y1, x2, y2 = map(int, match.groups())
    adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
    time.sleep(3)
    print(f"Tapped: {node.attrib.get('text')} (target: {target.attrib.get('class')})")


# MainActivity is exported; SetupActivity is intentionally private. Navigate as a user would.
adb("shell", "am", "start", "-n", "app.buddy.assistant/.MainActivity")
time.sleep(4)

# Select Settings from the UI hierarchy. Prefer the bottom-most match because
# the main screen can also contain a Settings-related setup card.
tap_text(["Settings", "Настройки", "Paramètres", "Ajustes"], prefer_bottom=True)
activities = adb("shell", "dumpsys", "activity", "activities", capture=True)

if "SetupActivity" not in activities:
    tap_text(["Settings", "Настройки", "Paramètres", "Ajustes"])
    time.sleep(2)
    activities = adb("shell", "dumpsys", "activity", "activities", capture=True)
if "SetupActivity" not in activities:
    raise SystemExit("FAIL: Settings menu (SetupActivity) did not open from the bottom navigation")

tap_text(["Background and automation", "Фон и автоматизация", "Background"])
tap_text(["Background mode", "Фоновый режим", "Background mode"])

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

print("PASS: user navigation opens BackgroundActivity on Android 10 without Shizuku")
