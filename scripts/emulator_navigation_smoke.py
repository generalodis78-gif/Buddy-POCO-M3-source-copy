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


def tap_text(labels):
    if isinstance(labels, str):
        labels = [labels]
    xml = dump_ui()
    root = ET.fromstring(xml)
    nodes = list(root.iter("node"))
    node = next((n for n in nodes if n.attrib.get("text") in labels), None)
    if node is None:
        node = next((n for n in nodes if any(label.lower() in n.attrib.get("text", "").lower()
                                             for label in labels)), None)
    if node is None:
        print(f"UI hierarchy while looking for {labels}:\\n{xml}")
        raise SystemExit(f"FAIL: UI text not found: {labels}")
    match = re.search(r"\\[(\\d+),(\\d+)\\]\\[(\\d+),(\\d+)\\]", node.attrib["bounds"])
    if match is None:
        raise SystemExit(f"FAIL: Could not parse bounds for {labels}: {node.attrib.get('bounds')}")
    x1, y1, x2, y2 = map(int, match.groups())
    adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
    time.sleep(3)
    print(f"Tapped: {node.attrib.get('text')}")


# MainActivity is exported; SetupActivity is intentionally private. Navigate as a user would.
adb("shell", "am", "start", "-n", "app.buddy.assistant/.MainActivity")
time.sleep(4)

# Select the third (Settings) item in Buddy's bottom navigation. Calculate its center
# from the emulator's actual dimensions/density instead of assuming a fixed resolution.
size = adb("shell", "wm", "size", capture=True)
density = adb("shell", "wm", "density", capture=True)
size_match = re.search(r"(\\d+)x(\\d+)", size)
density_match = re.search(r"(\\d+)", density)
if not size_match or not density_match:
    raise SystemExit(f"FAIL: Could not read emulator dimensions: {size!r}, {density!r}")
width, height = map(int, size_match.groups())
dpi = int(density_match.group(1))
settings_x = width * 5 // 6
settings_y = height - round(42 * dpi / 160)
adb("shell", "input", "tap", str(settings_x), str(settings_y))
time.sleep(4)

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
