#!/usr/bin/env python3
"""Exercise API 29 Accessibility after a genuine app-process force-stop."""
import subprocess
import time

PACKAGE = "app.buddy.assistant"
SERVICE = "app.buddy.assistant/app.buddy.assistant.BuddyService"

def adb(*args, check=True):
    return subprocess.run(
        ["adb", *args],
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=30,
    ).stdout.strip()

# The emulator is disposable. Grant the same secure-settings capability the
# already-configured Background helper provides on a real device.
adb("shell", "pm", "grant", PACKAGE, "android.permission.WRITE_SECURE_SETTINGS")

# Record the real state produced by the preceding Accessibility smoke test.
# Do not erase or fabricate enabled_accessibility_services: an empty/unknown
# list is deliberately treated as ambiguous by production code, because
# replacing it could silently disable the user's other Accessibility services.
prefs = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
if 'name="a11y_wanted" value="true"' not in prefs:
    raise SystemExit("FAIL: the preceding Accessibility test did not leave a11y_wanted=true")
before = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
if SERVICE not in before:
    raise SystemExit("FAIL: Buddy was not enabled before force-stop: " + before)

# A real force-stop, followed by an ordinary user launch. Android may keep the
# component in its enabled list and rebind it, or remove it and let Buddy's
# bounded recovery/helper path restore it. In either case, verify the live bind.
adb("shell", "am", "force-stop", PACKAGE)
time.sleep(3)
process = adb("shell", "pidof", PACKAGE, check=False)
if process:
    raise SystemExit("FAIL: Buddy process survived force-stop: " + process)

adb("shell", "monkey", "-p", PACKAGE, "1")
deadline = time.time() + 35
enabled = ""
accessibility = ""
while time.time() < deadline:
    enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
    accessibility = adb("shell", "dumpsys", "accessibility")
    if SERVICE in enabled and SERVICE in accessibility and "Bound services" in accessibility:
        break
    time.sleep(1)

if SERVICE not in enabled or SERVICE not in accessibility or "Bound services" not in accessibility:
    print("Recovery diagnostics:")
    print("enabled_accessibility_services=" + enabled)
    print("accessibility_enabled=" + adb("shell", "settings", "get", "secure", "accessibility_enabled"))
    print("BuddyService log:")
    print(adb("logcat", "-d", "-s", "BuddyService:I", "BuddyService:W", "BuddyService:E", "BuddyApp:I", "BuddyApp:W", "BuddyApp:E"))
    print("process=" + adb("shell", "pidof", PACKAGE, check=False))
    raise SystemExit("FAIL: Buddy Accessibility did not return to a bound state after force-stop")

print("PASS: Android 10 Accessibility is enabled and bound after a genuine Buddy force-stop")
