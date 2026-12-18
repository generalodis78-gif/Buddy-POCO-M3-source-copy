#!/usr/bin/env python3
"""Exercise the API 29 recovery path after the app process is killed."""
import subprocess
import time

PACKAGE = "app.buddy.assistant"
SERVICE = "app.buddy.assistant/app.buddy.assistant.BuddyService"
PROBE = "com.android.settings/.BuddyRecoveryProbe"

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

# Leave only the independent probe service enabled before stopping Buddy.
# Otherwise Android may immediately rebind Buddy after force-stop and rewrite
# SharedPreferences while the test is seeding its recovery state.
adb("shell", "settings", "put", "secure", "enabled_accessibility_services", PROBE)
adb("shell", "settings", "put", "secure", "accessibility_enabled", "1")
adb("shell", "am", "force-stop", PACKAGE)

# Simulate a previously enabled Accessibility + configured Background mode.
# Buddy is stopped and no longer registered as an enabled service while the
# test seeds preferences, so its process cannot race with this setup.
prefs = '<map><boolean name="a11y_wanted" value="true"/><boolean name="bg_paired" value="true"/></map>'
# A fresh install may not have created shared_prefs yet.
# Create the private directory first, then seed only the two recovery flags.
adb("shell", "run-as", PACKAGE, "mkdir", "-p", "shared_prefs")
seed = adb("shell", "run-as", PACKAGE, "sh", "-c",
           "printf '%s' '" + prefs + "' > shared_prefs/buddy.xml", check=False)
if seed and "error" in seed.lower():
    raise SystemExit("FAIL: could not seed recovery preferences through run-as: " + seed)
seeded = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
if 'name="a11y_wanted" value="true"' not in seeded or 'name="bg_paired" value="true"' not in seeded:
    raise SystemExit("FAIL: recovery preferences were not seeded as expected: " + seeded)

# Keep the independent service enabled so recovery must preserve it.
adb("shell", "monkey", "-p", PACKAGE, "1")

deadline = time.time() + 25
enabled = ""
bound = ""
while time.time() < deadline:
    enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services")
    bound = adb("shell", "dumpsys", "accessibility")
    if SERVICE in enabled and SERVICE in bound and "Bound services" in bound:
        break
    time.sleep(1)

if SERVICE not in enabled or SERVICE not in bound or "Bound services" not in bound:
    print("Recovery diagnostics:")
    print("enabled_accessibility_services=" + enabled)
    print("accessibility_enabled=" + adb("shell", "settings", "get", "secure", "accessibility_enabled"))
    print("BuddyService log:")
    print(adb("logcat", "-d", "-s", "BuddyService:I", "BuddyService:W", "BuddyService:E"))
    print("permission=" + adb("shell", "pm", "check-permission", PACKAGE, "android.permission.WRITE_SECURE_SETTINGS", check=False))
    print("process=" + adb("shell", "pidof", PACKAGE, check=False))
assert SERVICE in enabled, f"Android 10 recovery did not restore Buddy in the enabled list: {enabled}"
assert PROBE in enabled, f"Recovery overwrote another Accessibility service: {enabled}"
assert SERVICE in bound, "Buddy was listed but did not bind after recovery"
print("PASS: Android 10 restores Buddy after process stop, retains the other enabled service, and reconnects Accessibility")
