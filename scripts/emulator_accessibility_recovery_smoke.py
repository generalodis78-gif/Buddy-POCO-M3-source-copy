#!/usr/bin/env python3
"""Exercise the API 29 recovery path after the app process is killed."""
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

# Stop Buddy while its Accessibility service is still listed. Doing this
# first prevents Android's orderly onUnbind callback from clearing a11y_wanted.
# Then disable the system service list while the process is stopped.
adb("shell", "am", "force-stop", PACKAGE)
time.sleep(2)
adb("shell", "settings", "delete", "secure", "enabled_accessibility_services")
adb("shell", "settings", "put", "secure", "accessibility_enabled", "0")
time.sleep(2)
process = adb("shell", "pidof", PACKAGE, check=False)
if process:
    raise SystemExit("FAIL: Buddy process is still running before preference seeding: " + process)

# Simulate a previous user-enabled Accessibility service. Background pairing
# is unrelated to Accessibility recovery and may be cleared by startup migration.
prefs = '<map><boolean name="a11y_wanted" value="true"/></map>'
adb("shell", "run-as", PACKAGE, "mkdir", "-p", "shared_prefs")
adb("shell", "run-as", PACKAGE, "rm", "-f", "shared_prefs/buddy.xml.bak")
seed = adb("shell", "run-as", PACKAGE, "sh", "-c",
           "printf '%s' '" + prefs + "' > shared_prefs/buddy.xml", check=False)
if seed and "error" in seed.lower():
    raise SystemExit("FAIL: could not seed recovery preferences through run-as: " + seed)
seeded = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
if 'name="a11y_wanted" value="true"' not in seeded:
    raise SystemExit("FAIL: Accessibility recovery preference was not seeded: " + seeded)

# Start from an empty enabled-service list. The recovery assertion concerns
# Buddy's own component; no fictitious third-party service is used as a probe.
adb("shell", "settings", "put", "secure", "accessibility_enabled", "1")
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
assert SERVICE in bound, "Buddy was listed but did not bind after recovery"
print("PASS: Android 10 restores Buddy after process stop and reconnects Accessibility")
