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
    adb("shell", "am", "start", "-n", "app.buddy.assistant/.MainActivity")
    time.sleep(3)

    # A clean install opens the six-step first-run guide above MainActivity.
    # Dismiss it through the same visible confirmation the user sees; don't
    # mistake its first screen for a broken/missing bottom navigation bar.
    # Wait for the first-run UI to finish rendering before deciding whether onboarding is present.
    ui = ""
    for _ in range(15):
        time.sleep(1)
        ui = dump_ui()
        # "Get started" is part of the welcome page and can appear
        # before the header action is exposed by Accessibility. Do not stop
        # polling on it; wait for Skip setup or the actual app navigation.
        if "Skip setup" in ui or any(label.lower() in ui.lower() for label in settings_labels):
            break
    bounds_re = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
    # The clean-install welcome page already exposes Skip setup.
    # Use that explicit visible action instead of Get started: on API 29
    # Get started can leave the welcome page unchanged in the smoke emulator.
    if "Skip setup" in ui:
        # Tap the actual visible button bounds directly. This avoids uiautomator's
        # clickable-ancestor heuristic selecting a non-interactive container.
        root = ET.fromstring(ui)
        skip_node = next((n for n in root.iter("node")
                          if n.attrib.get("text") == "Skip setup"
                          and bounds_re.fullmatch(n.attrib.get("bounds", ""))), None)
        if skip_node is None:
            raise SystemExit("FAIL: Skip setup button has no usable bounds")
        x1, y1, x2, y2 = map(int, bounds_re.fullmatch(skip_node.attrib["bounds"]).groups())
        adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
        time.sleep(2)
        confirm_ui = dump_ui()
        if "Skip the setup guide?" not in confirm_ui:
            print("UI after selecting Skip setup:\\n" + confirm_ui)
            raise SystemExit("FAIL: Skip setup confirmation sheet did not open")
        # Find and tap the exact confirmation action, not the header button.
        root = ET.fromstring(confirm_ui)
        action = next((n for n in root.iter("node")
                       if n.attrib.get("text") == "Skip"
                       and bounds_re.fullmatch(n.attrib.get("bounds", ""))), None)
        if action is None:
            print("Confirmation UI:\\n" + confirm_ui)
            raise SystemExit("FAIL: confirmation action Skip is not visible")
        x1, y1, x2, y2 = map(int, bounds_re.fullmatch(action.attrib["bounds"]).groups())
        adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
        for _ in range(10):
            time.sleep(1)
            ui = dump_ui()
            if "Skip setup" not in ui and "Get started" not in ui:
                break
        if "Skip setup" in ui or "Get started" in ui:
            print("UI after confirming Skip:\\n" + ui)
            raise SystemExit("FAIL: first-run guide did not close after confirming Skip")
        adb("shell", "am", "start", "-n", "app.buddy.assistant/.MainActivity")
        time.sleep(3)

    ui = dump_ui()
    if not any(label.lower() in ui.lower() for label in settings_labels):
        print("UI before Settings navigation:\\n" + ui)
        raise SystemExit("FAIL: MainActivity bottom navigation is not visible after first-run guide")

    tap_text(settings_labels, prefer_bottom=True)
    # Activity launch can be delayed on a cold emulator; poll the actual task
    # state rather than relying on one fixed sleep.
    activities = ""
    for _ in range(10):
        time.sleep(1)
        activities = adb("shell", "dumpsys", "activity", "activities", capture=True)
        if "SetupActivity" in activities:
            break
    if "SetupActivity" not in activities:
        print("Activity state after tapping Settings:\n" + activities[-6000:])
        print("Visible UI after tapping Settings:\n" + dump_ui())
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
