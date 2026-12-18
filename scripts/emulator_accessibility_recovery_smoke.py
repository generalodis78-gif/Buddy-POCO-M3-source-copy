#!/usr/bin/env python3
"""Exercise the API 29 recovery path after the app process is killed."""
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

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

# Seed a clean recovery fixture. Push an XML file to the emulator and copy it
# into the app's private directory as the app UID; this avoids depending on
# Android shell base64 implementations or fragile nested shell quoting.
prefs = '<?xml version="1.0" encoding="utf-8" standalone="yes" ?><map><boolean name="a11y_wanted" value="true"/><boolean name="bg_paired" value="true"/></map>'
adb("shell", "run-as", PACKAGE, "mkdir", "-p", "shared_prefs")
adb("shell", "run-as", PACKAGE, "rm", "-f",
    "shared_prefs/buddy.xml", "shared_prefs/buddy.xml.bak", "shared_prefs/buddy.xml.tmp")
with tempfile.NamedTemporaryFile("w", encoding="utf-8") as fixture:
    fixture.write(prefs)
    fixture.flush()
    adb("push", fixture.name, "/data/local/tmp/buddy-recovery-prefs.xml")
adb("shell", "run-as", PACKAGE, "cp",
    "/data/local/tmp/buddy-recovery-prefs.xml", "shared_prefs/buddy.xml")
seeded = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
try:
    root = ET.fromstring(seeded)
    values = {node.attrib.get("name"): node.attrib.get("value") for node in root}
except ET.ParseError:
    raise SystemExit("FAIL: recovery preference fixture is not valid XML")
if values.get("a11y_wanted") != "true" or values.get("bg_paired") != "true":
    # Do not print the preferences file: it contains the per-install MCP token.
    raise SystemExit("FAIL: recovery preference fixture did not contain both expected flags")
if adb("shell", "pidof", PACKAGE, check=False):
    raise SystemExit("FAIL: Buddy process restarted before recovery test launch; fixture may have raced")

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
