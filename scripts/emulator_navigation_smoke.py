import re
import subprocess
import time
import xml.etree.ElementTree as ET


def adb(*args, capture=False, check=True):
    command = ["adb", *args]
    if capture:
        return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT, timeout=45)
    try:
        result = subprocess.run(command, check=False, text=True, capture_output=True, timeout=45)
    except subprocess.TimeoutExpired as exc:
        raise SystemExit(f"FAIL: ADB command timed out after 45s: {command}") from exc
    if check and result.returncode:
        if result.stdout:
            print(result.stdout)
        if result.stderr:
            print(result.stderr)
        raise subprocess.CalledProcessError(result.returncode, command,
                                            output=result.stdout, stderr=result.stderr)
    return result


def dump_ui():
    # /sdcard is not consistently mounted for shell on every API-29 emulator image.
    # Use the shell-owned temp directory, then validate the returned hierarchy:
    # adb exec-out can return exit code 0 even when remote cat itself reports an error.
    path = "/data/local/tmp/buddy-ui.xml"
    result = adb("shell", "uiautomator", "dump", "--compressed", path, capture=True)
    try:
        xml = adb("exec-out", "cat", path, capture=True)
        ET.fromstring(xml)
        return xml
    except (subprocess.CalledProcessError, ET.ParseError):
        print("uiautomator dump output:")
        print(result)
        print("UI hierarchy readback:")
        print(xml if "xml" in locals() else "(no output)")
        print("Current activity/window state:")
        print(adb("shell", "dumpsys", "activity", "activities", capture=True)[-6000:])
        raise SystemExit("FAIL: UI hierarchy could not be dumped/read; see diagnostics above")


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

    matches = [n for n in nodes if n.attrib.get("text") in labels
               or n.attrib.get("content-desc") in labels]
    if not matches and not exact_only:
        matches = [n for n in nodes if any(
            label.lower() in n.attrib.get("text", "").lower()
            or label.lower() in n.attrib.get("content-desc", "").lower()
            for label in labels)]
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


settings_labels = ["Settings", "Настройки", "Paramètres", "Ajustes"]


def open_settings():
    # Stop any first-launch/onboarding task created by the initial monkey launch.
    # SharedPreferences are read in MainActivity.onCreate, so a warm singleTask
    # instance must not be reused after seeding the CI-only onboarding flag.
    adb("shell", "am", "force-stop", "app.buddy.assistant")
    adb("shell", "run-as app.buddy.assistant sh -c \"mkdir -p shared_prefs && echo '<map><boolean name=\\\"onboarded\\\" value=\\\"true\\\" /></map>' > shared_prefs/buddy.xml\"")
    prefs = adb("shell", "run-as", "app.buddy.assistant", "cat", "shared_prefs/buddy.xml", capture=True)
    if 'name="onboarded" value="true"' not in prefs:
        raise SystemExit(f"FAIL: CI onboarding preference was not seeded correctly: {prefs}")
    started = adb("shell", "am", "start", "-n", "app.buddy.assistant/.MainActivity", capture=True)
    print("MainActivity launch result:")
    print(started)
    time.sleep(3)

    ui = dump_ui()
    if not any(label.lower() in ui.lower() for label in settings_labels):
        print("UI before Settings navigation:\n" + ui)
        print("Activity state:")
        print(adb("shell", "dumpsys", "activity", "activities", capture=True)[-6000:])
        raise SystemExit("FAIL: MainActivity bottom navigation is not visible")

    tap_text(settings_labels, prefer_bottom=True)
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


def tap_exact_after_scroll(labels, max_swipes=8):
    # The settings page is a ScrollView with a fixed bottom navigation bar.
    # Search the current hierarchy first; if the exact row is not visible,
    # swipe inside the ScrollView and retry instead of assuming one gesture
    # moved far enough on every emulator density/layout.
    for attempt in range(max_swipes + 1):
        xml = dump_ui()
        root = ET.fromstring(xml)
        bounds_re = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
        for node in root.iter("node"):
            if node.attrib.get("text") not in labels:
                continue
            bounds = bounds_re.fullmatch(node.attrib.get("bounds", ""))
            if not bounds:
                continue
            x1, y1, x2, y2 = map(int, bounds.groups())
            adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
            time.sleep(3)
            print(f"Tapped exact row: {node.attrib.get('text')}")
            return
        if attempt == max_swipes:
            print(f"UI hierarchy after {max_swipes} scroll attempts for {labels}:\n{xml}")
            raise SystemExit(f"FAIL: exact UI text not found after scrolling: {labels}")
        adb("shell", "input", "swipe", "800", "1400", "800", "450", "650")
        time.sleep(1)


tap_exact_after_scroll(["Background and automation", "Фон и автоматизация"])
tap_text(["Background mode", "Фоновый режим"], exact_only=True)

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

# Return from BackgroundActivity to its Settings page, then from that page to the Settings menu.
# Use the visible Back controls: the hardware Back key is not reliable in this emulator flow.
tap_text(["Back"], exact_only=True)
tap_text(["Back"], exact_only=True)

# The Control Center is its own Settings menu entry (not a row inside Tools and connections).
# Open it directly and verify async port diagnostics do not block the UI thread.
tap_exact_after_scroll(["Buddy Control Center"])
activities = ""
for _ in range(10):
    time.sleep(1)
    activities = adb("shell", "dumpsys", "activity", "activities", capture=True)
    if "SetupActivity" in activities:
        break
if "SetupActivity" not in activities:
    print("Activity state after opening Buddy Control Center:\\n" + activities[-6000:])
    raise SystemExit("FAIL: SetupActivity did not remain active after opening Control Center")

control_ui = dump_ui()
if "Diagnostics" not in control_ui:
    print("Control Center UI hierarchy:\\n" + control_ui)
    raise SystemExit("FAIL: Control Center did not finish rendering its diagnostics section")

logs = adb("logcat", "-d", "-s", "AndroidRuntime:E", capture=True)
if "NetworkOnMainThreadException" in logs:
    print(logs)
    raise SystemExit("FAIL: Control Center performed network diagnostics on the Android UI thread")

print("PASS: Control Center renders and completes async port diagnostics without NetworkOnMainThreadException")

