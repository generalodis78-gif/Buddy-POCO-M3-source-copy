#!/usr/bin/env python3
"""Exercise API 29 Accessibility recovery with its documented prerequisites."""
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

# The test APK is debuggable. Give this disposable emulator the same secure
# settings grant required by the direct recovery path.
adb("shell", "pm", "grant", PACKAGE, "android.permission.WRITE_SECURE_SETTINGS")

# restoreAccess() intentionally requires Background mode to have been paired.
# The emulator has no physical wireless-ADB pairing, so seed only the persisted
# prerequisite that represents a previously completed pairing. The direct
# WRITE_SECURE_SETTINGS grant means this test does not depend on a fake helper.
# Reset the cooldown so this run is deterministic and independent of prior runs.
adb("shell", "run-as", PACKAGE, "sh", "-c",
    "sed -i '/name=\"bg_paired\"/d; /name=\"a11y_restored_at\"/d; "
    "s#</map>#<boolean name=\"bg_paired\" value=\"true\" />"
    "<long name=\"a11y_restored_at\" value=\"0\" /></map>#' "
    "shared_prefs/buddy.xml")

prefs = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
if 'name="a11y_wanted" value="true"' not in prefs:
    raise SystemExit("FAIL: the preceding Accessibility smoke test did not leave a11y_wanted=true")
if 'name="bg_paired" value="true"' not in prefs:
    raise SystemExit("FAIL: could not seed the required Background-paired prerequisite")
if 'name="a11y_restored_at" value="0"' not in prefs:
    raise SystemExit("FAIL: could not reset the Accessibility recovery cooldown")

before = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
if SERVICE not in before:
    raise SystemExit("FAIL: Buddy was not enabled before force-stop: " + before)

# A real force-stop, then ordinary app launch. Do not clear the system service
# list: recovery must preserve it and add Buddy only if Android removed Buddy.
adb("shell", "am", "force-stop", PACKAGE)
time.sleep(3)
process = adb("shell", "pidof", PACKAGE, check=False)
if process:
    raise SystemExit("FAIL: Buddy process survived force-stop: " + process)

after_stop = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
adb("shell", "monkey", "-p", PACKAGE, "1")
deadline = time.time() + 40
enabled = ""
accessibility = ""
while time.time() < deadline:
    enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
    accessibility = adb("shell", "dumpsys", "accessibility")
    service_dump = adb("shell", "dumpsys", "activity", "services", PACKAGE)
    if SERVICE in enabled and "BuddyService" in service_dump and "hasBound=true" in service_dump:
        break
    time.sleep(1)

if SERVICE not in enabled or "BuddyService" not in service_dump or "hasBound=true" not in service_dump:
    print("Recovery diagnostics:")
    print("enabled before force-stop=" + before)
    print("enabled after force-stop=" + after_stop)
    print("enabled after relaunch=" + enabled)
    print("accessibility_enabled=" + adb("shell", "settings", "get", "secure", "accessibility_enabled"))
    print("Accessibility service dump:")
    print(accessibility[-8000:])
    print("Activity service dump:")
    print(service_dump[-8000:])
    print("Buddy logs:")
    print(adb("logcat", "-d", "-s", "BuddyService:I", "BuddyService:W", "BuddyService:E", "BuddyApp:I", "BuddyApp:W", "BuddyApp:E"))
    print("process=" + adb("shell", "pidof", PACKAGE, check=False))
    raise SystemExit("FAIL: Buddy Accessibility did not return to a live bound state after force-stop")

print("PASS: Android 10 Accessibility is enabled and BuddyService hasBound=true after force-stop")
