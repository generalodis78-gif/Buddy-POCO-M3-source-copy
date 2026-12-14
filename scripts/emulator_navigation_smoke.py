import subprocess
import time


def adb(*args, capture=False, check=True):
    command = ["adb", *args]
    if capture:
        return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT, timeout=45)
    result = subprocess.run(command, check=False, text=True, capture_output=True, timeout=45)
    if check and result.returncode:
        raise SystemExit(
            f"FAIL: ADB command returned {result.returncode}: {command}\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result


def resumed_activity():
    state = adb("shell", "dumpsys", "activity", "activities", capture=True)
    for line in state.splitlines():
        if "mResumedActivity" in line or "ResumedActivity:" in line:
            return line.strip()
    return state[-3000:]


def wait_for_activity(component, timeout=20):
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        last = resumed_activity()
        if component in last:
            print(f"PASS: resumed activity is {component}: {last}")
            return
        time.sleep(1)
    raise SystemExit(
        f"FAIL: {component} did not become the resumed activity within {timeout}s. "
        f"Last state: {last}"
    )


def launch(component, *extras):
    result = adb("shell", "am", "start", "-n", component, *extras, capture=True)
    print(result.strip())
    time.sleep(2)


def assert_no_fatal(label):
    logs = adb("logcat", "-d", "-s", "AndroidRuntime:E", capture=True)
    if "FATAL EXCEPTION" in logs or "Process: app.buddy.assistant" in logs and "Exception" in logs:
        print(logs[-12000:])
        raise SystemExit(f"FAIL: AndroidRuntime reported a crash while opening {label}")


# Seed the CI-only onboarding flag before creating MainActivity.
# Avoid nested shell quoting through "adb shell run-as ... sh -c": adb joins
# remote arguments and Android's shell can split the XML command unexpectedly.
# Push a tiny prefs file to /data/local/tmp, then copy it as the app UID.
import os
import tempfile

adb("shell", "am", "force-stop", "app.buddy.assistant")
with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as prefs_file:
    prefs_file.write('<map><boolean name="onboarded" value="true" /></map>')
    prefs_path = prefs_file.name
try:
    adb("push", prefs_path, "/data/local/tmp/buddy-ci-prefs.xml")
    adb("shell", "run-as", "app.buddy.assistant", "mkdir", "-p", "shared_prefs")
    adb("shell", "run-as", "app.buddy.assistant", "cp",
        "/data/local/tmp/buddy-ci-prefs.xml", "shared_prefs/buddy.xml")
finally:
    os.unlink(prefs_path)
    adb("shell", "rm", "-f", "/data/local/tmp/buddy-ci-prefs.xml", check=False)

prefs = adb("shell", "run-as", "app.buddy.assistant", "cat",
            "shared_prefs/buddy.xml", capture=True)
if 'name="onboarded" value="true"' not in prefs:
    raise SystemExit(f"FAIL: CI onboarding preference was not seeded: {prefs}")

launch("app.buddy.assistant/.MainActivity")
wait_for_activity("MainActivity")
assert_no_fatal("MainActivity")
print("PASS: MainActivity starts on Android 10")

# Launch the two Settings subpages explicitly. This tests their real Activity
# lifecycle/render entry points without depending on UiAutomation's window
# hierarchy service, which returns a null root on this headless API-29 image.
for page in ("background", "control"):
    launch("app.buddy.assistant/.SetupActivity", "--es", "page", page)
    wait_for_activity("SetupActivity")
    time.sleep(2)  # allow onResume/render and the Control Center async probe to run
    assert_no_fatal(f"Settings page '{page}'")
    print(f"PASS: SetupActivity page='{page}' opens and survives its first render")

# Exercise the dedicated BackgroundActivity too; Shizuku is intentionally not
# installed in this emulator, so the screen must remain usable without it.
launch("app.buddy.assistant/.BackgroundActivity")
wait_for_activity("BackgroundActivity")
time.sleep(2)
assert_no_fatal("BackgroundActivity")
print("PASS: BackgroundActivity opens on Android 10 without Shizuku")

# Return to Control Center once more after the background screen transition.
launch("app.buddy.assistant/.SetupActivity", "--es", "page", "control")
wait_for_activity("SetupActivity")
time.sleep(3)
assert_no_fatal("Control Center after BackgroundActivity")

logs = adb("logcat", "-d", "-s", "AndroidRuntime:E", capture=True)
if "NetworkOnMainThreadException" in logs:
    print(logs[-12000:])
    raise SystemExit("FAIL: Control Center performed network diagnostics on the Android UI thread")

print("PASS: Settings, Control Center and Background mode lifecycle smoke tests completed")
