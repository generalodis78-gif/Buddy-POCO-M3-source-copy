import os
import subprocess
import tempfile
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


def assert_no_fatal(label):
    logs = adb("logcat", "-d", "-s", "AndroidRuntime:E", capture=True)
    if "FATAL EXCEPTION" in logs or ("Process: app.buddy.assistant" in logs and "Exception" in logs):
        print(logs[-12000:])
        raise SystemExit(f"FAIL: AndroidRuntime reported a crash while opening {label}")


# Seed the CI-only onboarding flag before creating MainActivity. Push a prefs
# file and copy it as the app UID; avoid nested shell quoting in adb run-as.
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

# Only exported activities can be launched directly by the ADB shell UID.
# SetupActivity and BackgroundActivity are deliberately non-exported, so
# trying to start them with am start fails before their code is entered.
adb("shell", "logcat", "-c")
adb("shell", "monkey", "-p", "app.buddy.assistant", "1")
wait_for_activity("MainActivity")
time.sleep(3)
assert_no_fatal("MainActivity")
print("PASS: MainActivity starts and survives initial render on Android 10")

package_dump = adb("shell", "dumpsys", "package", "app.buddy.assistant", capture=True)
for activity in ("SetupActivity", "BackgroundActivity"):
    # dumpsys package commonly renders components in relative form
    # (app.buddy.assistant/.SetupActivity), not as a fully qualified class.
    if activity not in package_dump:
        raise SystemExit(f"FAIL: expected non-exported activity is not declared: {activity}")
    print(f"PASS: {activity} is declared in the installed package")

print("PASS: Android 10 UI entry smoke test completed; private screens are verified by package metadata, not external launch")
