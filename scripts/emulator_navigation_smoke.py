import re
import subprocess
import time
import xml.etree.ElementTree as ET


def adb(*args, capture=False, check=True):
    command = ["adb", *args]
    if capture:
        return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT)
    result = subprocess.run(command, check=False, text=True, capture_output=True)
    if check and result.returncode:
        if result.stdout:
            print(result.stdout)
        if result.stderr:
            print(result.stderr)
        raise subprocess.CalledProcessError(result.returncode, command,
                                            output=result.stdout, stderr=result.stderr)
    return result


def dump_ui():
    adb("shell", "uiautomator", "dump", "/sdcard/buddy-ui.xml")
    return adb("exec-out", "cat", "/sdcard/buddy-ui.xml", capture=True)


def tap_text(labels, prefer_bottom=False, exact_only=False):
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
    if not matches and not exact_only:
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
    # Tap the nearest clickable ancestor. Never drift up to the screen/root
    # container: that would tap its center and silently miss the navigation row.
    target = node
    ancestor = node
    while ancestor in parents:
        ancestor = parents[ancestor]
        if ancestor.attrib.get("clickable") == "true" and valid_bounds(ancestor):
            target = ancestor
            break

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
    # This smoke test targets Settings/Background navigation, not the separate
    # six-step onboarding UI. Seed the debug build's own preference before
    # launching MainActivity so a fresh install does not cover the navigation
    # under test with the first-run guide. run-as is available only because the
    # CI APK is the debuggable test variant; no production app code is changed.
    adb("shell", "run-as", "app.buddy.assistant", "mkdir", "-p", "/data/user/0/app.buddy.assistant/shared_prefs")
    adb("shell", "run-as", "app.buddy.assistant", "sh", "-c",
        """printf '%s' '<map><boolean name="onboarded" value="true" /></map>' > /data/user/0/app.buddy.assistant/shared_prefs/buddy.xml""")
    adb("shell", "am", "start", "-n", "app.buddy.assistant/.MainActivity")
    time.sleep(3)

    ui = dump_ui()
    if not any(label.lower() in ui.lower() for label in settings_labels):
        print("UI before Settings navigation:\\n" + ui)
        raise SystemExit("FAIL: MainActivity bottom navigation is not visible")

    tap_text(settings_labels, prefer_bottom=True)
    activities = ""
    for _ in range(10):
        time.sleep(1)
        activities = adb("shell", "dumpsys", "activity", "activities", capture=True)
        if "SetupActivity" in activities:
            break
    if "SetupActivity" not in activities:
        print("Activity state after tapping Settings:\\n" + activities[-6000:])
        print("Visible UI after tapping Settings:\\n" + dump_ui())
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
