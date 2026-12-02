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
    bounds_re = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")

    def valid_bounds(node):
        value = node.attrib.get("bounds", "")
        return bounds_re.fullmatch(value) is not None

    matches = [n for n in nodes if n.attrib.get("text") in labels]
    if not matches:
        matches = [n for n in nodes if any(label.lower() in n.attrib.get("text", "").lower()
                                           for label in labels)]
    # Ignore virtual/accessibility nodes without usable screen coordinates.
    matches = [n for n in matches if valid_bounds(n)]
    if not matches:
        print(f"UI hierarchy while looking for {labels}:\n{xml}")
        raise SystemExit(f"FAIL: UI text with valid bounds not found: {labels}")

    if prefer_bottom:
        matches.sort(key=lambda n: int(bounds_re.fullmatch(n.attrib["bounds"]).group(4)),
                     reverse=True)

    node = matches[0]
    parents = {child: parent for parent in nodes for child in list(parent)}
    target = node
    while target.attrib.get("clickable") != "true" and target in parents:
        parent = parents[target]
        # Only promote to a clickable ancestor if it has usable bounds.
        if parent.attrib.get("clickable") == "true" and valid_bounds(parent):
            target = parent
            break
        target = parent if valid_bounds(parent) else target

    if not valid_bounds(target):
        target = node
    match = bounds_re.fullmatch(target.attrib["bounds"])
    x1, y1, x2, y2 = map(int, match.groups())
    adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
    time.sleep(3)
    print(f"Tapped: {node.attrib.get('text')} (target: {target.attrib.get('class')})")


# MainActivity is exported; SetupActivity is intentionally private. Exercise the
# Settings navigation repeatedly through visible UI controls, not direct activity launch.
settings_labels = ["Settings", "Настройки", "Paramètres", "Ajustes"]


def open_settings():
    adb("shell", "am", "start", "-n", "app.buddy.assistant/.MainActivity")
    time.sleep(3)
    tap_text(settings_labels, prefer_bottom=True)
    time.sleep(2)
    activities = adb("shell", "dumpsys", "activity", "activities", capture=True)
    if "SetupActivity" not in activities:
        raise SystemExit("FAIL: Settings menu (SetupActivity) did not open from bottom navigation")


for cycle in range(1, 4):
    open_settings()
    print(f"PASS: Settings navigation cycle {cycle}/3")
    if cycle < 3:
        adb("shell", "input", "keyevent", "4")
        time.sleep(2)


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
