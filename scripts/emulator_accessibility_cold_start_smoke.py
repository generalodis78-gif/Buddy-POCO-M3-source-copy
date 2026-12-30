#!/usr/bin/env python3
"""T-07/T-09/T-11: cold Accessibility recovery with no prestarted helper or MCP."""
from __future__ import annotations

import http.client
import json
import re
import shlex
import socket
import subprocess
import time
import xml.etree.ElementTree as ET

PACKAGE = "app.buddy.assistant"
SERVICE = "app.buddy.assistant/app.buddy.assistant.BuddyService"
SENTINEL = "com.example.keep/.KeepAccessibility"
HELPER_LOCAL = 18771
MCP_LOCAL = 18765
HELPER_LOG = "/data/local/tmp/buddy-cold-start-helper.log"


def adb(*args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["adb", *args], text=True, capture_output=True, timeout=45, check=False
    )
    if check and result.returncode:
        raise RuntimeError(
            "adb {} failed ({}): {}{}".format(
                " ".join(args), result.returncode, result.stdout, result.stderr
            )
        )
    return result.stdout + result.stderr


def process_alive(pid: str) -> bool:
    if not pid.isdigit():
        return False
    result = subprocess.run(
        ["adb", "shell", "kill", "-0", pid],
        text=True, capture_output=True, timeout=15, check=False
    )
    return result.returncode == 0


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.6):
            return True
    except OSError:
        return False


def device_port_open(port: int) -> bool:
    # Check the Android-side listening socket, not the host ADB-forward socket.
    # adb forward keeps the local port open even when the remote service is absent.
    table = adb("shell", "cat", "/proc/net/tcp", "/proc/net/tcp6", check=False)
    expected = "{:04X}".format(port)
    for line in table.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 4 or fields[3] != "0A":
            continue
        local = fields[1].split(":")
        if len(local) == 2 and local[1].upper() == expected:
            return True
    return False


def mcp_open() -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", MCP_LOCAL, timeout=2)
    try:
        connection.request("GET", "/mcp")
        response = connection.getresponse()
        response.read()
        return True
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def component_matches(actual: str, expected: str) -> bool:
    """Compare flattened Android components independent of short/full class notation."""
    actual = actual.strip()
    if "/" not in actual or "/" not in expected:
        return actual == expected
    actual_package, actual_class = actual.split("/", 1)
    expected_package, expected_class = expected.split("/", 1)
    if actual_class.startswith("."):
        actual_class = actual_package + actual_class
    if expected_class.startswith("."):
        expected_class = expected_package + expected_class
    return actual_package == expected_package and actual_class == expected_class


def has_component(value: str, expected: str) -> bool:
    return any(component_matches(item, expected) for item in value.split(":") if item)


def buddy_accessibility_bound() -> bool:
    # Inspect the Accessibility Manager's actual bound-service list. Do not infer
    # Buddy's binding from ActivityManager's generic "hasBound=true" fields, which
    # can belong to unrelated services (for example the system MMS service).
    dump = adb("shell", "dumpsys", "accessibility", check=False)
    match = re.search(
        r"(?ms)^\s*Bound services:\s*(.*?)(?=^\s*(?:Enabled|Binding) services:|\Z)",
        dump,
    )
    if match is None:
        raise RuntimeError("Could not locate Bound services in dumpsys accessibility:\n" + dump[-4000:])
    bound_services = match.group(1)
    # Android 10's dumpsys accessibility renders the service as a localized
    # label (for this CI APK: "Buddy assistant") rather than its component name.
    # The enabled-services setting is checked separately against the exact
    # component, so use the service label only for the bound-list assertion.
    return (
        PACKAGE in bound_services
        or re.search(r"Service\\[label=Buddy assistant(?:[,\\]])", bound_services) is not None
    )


def wait_for(predicate, expected: bool, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if bool(predicate()) == expected:
            return True
        time.sleep(0.5)
    return bool(predicate()) == expected


def run_as(script: str) -> str:
    command = "run-as " + PACKAGE + " /system/bin/sh -c " + shlex.quote(script)
    return adb("shell", command, check=False)


def pref(root: ET.Element, kind: str, name: str) -> str | None:
    node = next(
        (item for item in root.findall(kind) if item.attrib.get("name") == name),
        None,
    )
    if node is None:
        return None
    return node.text if kind == "string" else node.attrib.get("value")


def read_prefs() -> ET.Element:
    raw = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as error:
        raise RuntimeError("Buddy preferences XML is invalid: {}".format(error)) from error


def helper_request(token: str, command: str) -> str:
    with socket.create_connection(("127.0.0.1", HELPER_LOCAL), timeout=4) as connection:
        connection.settimeout(8)
        connection.sendall((token + "\n" + command + "\n").encode("utf-8"))
        with connection.makefile("rb") as stream:
            return stream.readline().decode("utf-8", errors="replace").strip()


def authenticated_mcp_ping(token: str) -> None:
    unauth = http.client.HTTPConnection("127.0.0.1", MCP_LOCAL, timeout=5)
    try:
        unauth.request("GET", "/mcp")
        response = unauth.getresponse()
        response.read()
        if response.status != 401:
            raise RuntimeError("MCP without Bearer token returned HTTP {}, expected 401".format(response.status))
    finally:
        unauth.close()

    connection = http.client.HTTPConnection("127.0.0.1", MCP_LOCAL, timeout=8)
    body = json.dumps({"jsonrpc": "2.0", "id": "cold-recovery-ping", "method": "ping"})
    try:
        connection.request("POST", "/mcp", body=body, headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        response = connection.getresponse()
        raw = response.read()
        if response.status != 200:
            raise RuntimeError("Authenticated MCP ping returned HTTP {}: {!r}".format(response.status, raw[:500]))
        value = json.loads(raw)
        if value.get("id") != "cold-recovery-ping" or "result" not in value:
            raise RuntimeError("Authenticated MCP ping returned an invalid JSON-RPC response: {!r}".format(value))
    finally:
        connection.close()


def main() -> None:
    helper_pid = ""
    watchdog_pid = ""
    adb("forward", "tcp:{}".format(HELPER_LOCAL), "tcp:8771")
    # Earlier smoke stages may alter ADB forwarding. Re-establish the MCP
    # forward locally for this isolated cold-start assertion.
    adb("forward", "--remove", "tcp:{}".format(MCP_LOCAL), check=False)
    adb("forward", "tcp:{}".format(MCP_LOCAL), "tcp:8765")
    try:
        prefs = read_prefs()
        helper_token = pref(prefs, "string", "bg_token")
        mcp_token = pref(prefs, "string", "token")
        if not helper_token or not re.fullmatch(r"[0-9a-f]{48}", helper_token):
            raise RuntimeError("The test helper token is missing or malformed")
        if not mcp_token or not re.fullmatch(r"[0-9a-f]{48}", mcp_token):
            raise RuntimeError("The test MCP token is missing or malformed")
        if pref(prefs, "boolean", "a11y_wanted") != "true":
            raise RuntimeError("The prior Accessibility smoke did not leave a11y_wanted=true")
        if pref(prefs, "boolean", "bg_paired") != "true":
            raise RuntimeError("The prior recovery smoke did not seed Background pairing")

        # Start from the production failure shape: Buddy remains listed, but its process
        # and Accessibility binding are stopped. No helper or MCP listener may exist.
        adb("shell", "am", "force-stop", PACKAGE)
        time.sleep(2)
        # Force the app through its helper path: a direct WRITE_SECURE_SETTINGS
        # grant would let Buddy restore Accessibility itself and bypass the cold
        # helper-start scenario this test is intended to exercise.
        adb("shell", "pm", "revoke", PACKAGE, "android.permission.WRITE_SECURE_SETTINGS", check=False)
        package_dump = adb("shell", "dumpsys", "package", PACKAGE)
        # Android 10 dumpsys package lists requested permissions separately from
        # granted install permissions. A denied install permission is omitted from
        # the latter section rather than printed as granted=false.
        requested_permission = re.search(
            r"^\s*android\.permission\.WRITE_SECURE_SETTINGS\s*$",
            package_dump,
            re.MULTILINE,
        )
        if requested_permission is None:
            relevant = "\n".join(
                line for line in package_dump.splitlines()
                if "WRITE_SECURE_SETTINGS" in line or "permissions:" in line
            )
            raise RuntimeError(
                "Buddy APK does not report WRITE_SECURE_SETTINGS as requested; package dump: "
                + relevant[-2500:]
            )
        permission_match = re.search(
            r"^\s*android\.permission\.WRITE_SECURE_SETTINGS:\s+granted=(true|false)",
            package_dump,
            re.MULTILINE,
        )
        # In Android 10's package dump, presence in requested permissions plus
        # absence from install permissions means the permission is not granted.
        secure_permission = (
            permission_match.group(1).lower() if permission_match else "false"
        )
        if secure_permission != "false":
            raise RuntimeError(
                "Cold-helper fixture requires WRITE_SECURE_SETTINGS to be denied; got granted="
                + secure_permission
            )

        # Android 10 immediately binds Buddy when its component is written to the
        # enabled-services list, even if the global switch was just set to 0. The
        # listed-but-unbound fixture is therefore not reproducible through Settings
        # writes on this emulator. Use the adjacent cold-start shape that reaches the
        # same production restoreThroughHelper() path: Buddy is absent, the sentinel
        # remains enabled, and Background recovery intent is already persisted.
        enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services").strip()
        components = [item for item in enabled.split(":") if item and item != "null" and item != SERVICE]
        if SENTINEL not in components:
            raise RuntimeError(
                "The sentinel Accessibility service is missing from the cold-start fixture: " + enabled
            )
        adb(
            "shell", "settings", "put", "secure", "enabled_accessibility_services",
            ":".join(components)
        )
        enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services").strip()
        components = [item for item in enabled.split(":") if item and item != "null"]
        if SERVICE in components or SENTINEL not in components:
            raise RuntimeError(
                "Could not construct the reproducible Buddy-disabled cold-start state: " + enabled
            )

        adb("shell", "settings", "put", "secure", "accessibility_enabled", "0")
        accessibility_enabled = adb(
            "shell", "settings", "get", "secure", "accessibility_enabled"
        ).strip()
        if accessibility_enabled != "0":
            raise RuntimeError(
                "Could not hold Accessibility globally disabled for the cold-start fixture"
            )

        reset = run_as(
            "cd /data/user/0/" + PACKAGE + " 2>/dev/null || cd /data/data/" + PACKAGE + " 2>/dev/null || exit 20; "
            "sed 's#<long name=\"a11y_restored_at\" value=\"[^\"]*\" />#"
            "<long name=\"a11y_restored_at\" value=\"0\" />#' shared_prefs/buddy.xml > "
            "shared_prefs/buddy.xml.tmp && cat shared_prefs/buddy.xml.tmp > shared_prefs/buddy.xml && "
            "rm shared_prefs/buddy.xml.tmp && echo BUDDY_COOLDOWN_RESET"
        )
        if "BUDDY_COOLDOWN_RESET" not in reset:
            raise RuntimeError("Could not reset the test-only recovery cooldown: " + reset[-1000:])

        if not wait_for(mcp_open, False, 8):
            raise RuntimeError("MCP 8765 is still listening after Buddy force-stop; cold state is invalid")
        if device_port_open(8771):
            # The preceding recovery smoke can leave Buddy's shell-UID helper alive:
            # it is intentionally independent of the app process and survives force-stop.
            # Authenticate to that exact listener, obtain its own PID from ping, and stop
            # only that helper before asserting the cold-start precondition.
            stale_reply = helper_request(helper_token, "ping")
            stale_pid_match = re.search(r"(\d+)\s*$", stale_reply)
            if stale_reply.startswith("OK ") and stale_pid_match:
                stale_pid = stale_pid_match.group(1)
            else:
                # A stale helper from an earlier emulator scenario may have a different
                # in-memory token or may no longer answer. Identify it by its exact
                # app_process entry point; never kill an arbitrary owner of port 8771.
                process_list = adb("shell", "ps", "-A")
                owned = []
                for process_line in process_list.splitlines():
                    if ("app_process" in process_line
                            and "app.buddy.assistant.ShellLooperSmoke" in process_line):
                        fields = process_line.split()
                        if len(fields) > 1 and fields[1].isdigit():
                            owned.append(fields[1])
                if len(owned) != 1:
                    raise RuntimeError(
                        "Port 8771 is occupied but no unique Buddy ShellLooperSmoke process "
                        "could be identified safely; authenticated reply={!r}; candidates={!r}".format(
                            stale_reply, owned
                        )
                    )
                stale_pid = owned[0]
            if not stale_pid.isdigit():
                raise RuntimeError("Refusing to stop a helper with an invalid PID: " + stale_pid)
            adb("shell", "kill", stale_pid, check=False)
            if not wait_for(lambda: device_port_open(8771), False, 10):
                raise RuntimeError(
                    "Could not stop the authenticated helper left by the preceding recovery smoke; pid="
                    + stale_pid
                )
            print("PASS: stopped the authenticated helper retained by the preceding recovery smoke")

        # Start with a clean log so earlier scenarios cannot satisfy this assertion.
        adb("shell", "logcat", "-c")

        # Launch Buddy without an Accessibility binding. The first recovery attempt must fail
        # cleanly because CI has no Shizuku daemon; a short failure backoff permits the next
        # watchdog tick to use the shell-UID UserService stand-in started below.
        adb("shell", "monkey", "-p", PACKAGE, "1")
        time.sleep(22)
        accessibility_dump = adb("shell", "dumpsys", "accessibility", check=False)
        if buddy_accessibility_bound() or mcp_open():
            raise RuntimeError(
                "Buddy Accessibility rebound before the cold-helper test could run; "
                "the unbound cold-start state was not reproduced.\n" + accessibility_dump[-4000:]
            )
        # One VERBOSE filter per tag includes every priority; repeated filters for the
        # same BuddyService tag can hide the INFO-level recovery reason.
        recovery_logs = adb("logcat", "-d", "-s", "BuddyApp:V", "BuddyService:V")
        if "background helper could not be started" not in recovery_logs:
            raise RuntimeError(
                "The expected initial Shizuku-unavailable recovery attempt was not observed.\n"
                + recovery_logs[-6000:]
            )

        apk_line = adb("shell", "pm", "path", PACKAGE).strip()
        if not apk_line.startswith("package:"):
            raise RuntimeError("Could not locate the installed debug APK for app_process")
        apk_path = apk_line.split(":", 1)[1]
        helper_command = (
            "CLASSPATH='" + apk_path + "' app_process /system/bin "
            "app.buddy.assistant.ShellLooperSmoke 8771 " + helper_token + " " + mcp_token
            + " stay-long > " + HELPER_LOG + " 2>&1 & echo $!"
        )
        helper_pid = adb("shell", "sh -c " + shlex.quote(helper_command)).strip().splitlines()[-1]
        if not helper_pid.isdigit():
            raise RuntimeError("Could not launch the cold-start Shizuku UserService stand-in: " + helper_pid)

        if not wait_for(lambda: device_port_open(8771), True, 30):
            raise RuntimeError(
                "Helper did not open 8771 while MCP was absent. Shell log:\n"
                + adb("shell", "cat", HELPER_LOG, check=False)[-5000:]
            )
        if mcp_open():
            raise RuntimeError("MCP appeared before the helper listener; cold-start ordering was not proven")
        wrong_helper_token = "0" * 48
        if wrong_helper_token == helper_token:
            wrong_helper_token = "f" * 48
        wrong_header = helper_request(wrong_helper_token, "ping")
        if wrong_header != "ERR no":
            raise RuntimeError("Helper accepted an invalid helper token: " + wrong_header)
        valid_header = helper_request(helper_token, "ping")
        if not valid_header.startswith("OK "):
            raise RuntimeError("Helper rejected its valid helper token: " + valid_header)
        print("PASS T-07: authenticated helper listener opened on 8771 before MCP 8765; invalid helper token rejected")

        # The first Shizuku attempt failed. The next 60-second watchdog tick must retry
        # after the 30-second failure backoff, use the now-live helper, preserve the sentinel,
        # and cause Android to bind Buddy and start MCP.
        deadline = time.monotonic() + 110
        bound = False
        while time.monotonic() < deadline:
            current_enabled = adb("shell", "settings", "get", "secure", "enabled_accessibility_services").strip()
            current_dump = adb("shell", "dumpsys", "accessibility", check=False)
            service_enabled = has_component(current_enabled, SERVICE)
            sentinel_enabled = has_component(current_enabled, SENTINEL)
            service_bound = buddy_accessibility_bound()
            mcp_reachable = mcp_open()
            if service_enabled and sentinel_enabled and service_bound and mcp_reachable:
                bound = True
                break
            time.sleep(2)
        if not bound:
            print("Cold recovery condition snapshot: enabled={!r}, service_enabled={}, sentinel_enabled={}, service_bound={}, mcp_reachable={}, mcp_forward={!r}".format(
                current_enabled, has_component(current_enabled, SERVICE),
                has_component(current_enabled, SENTINEL), buddy_accessibility_bound(),
                mcp_open(), adb("forward", "--list", check=False)))
            print("BuddyService dump:\n" + current_dump[-6000:])
            print("Accessibility logs:\n" + adb("logcat", "-d", "-s", "BuddyApp:V", "BuddyService:V")[-8000:])
            print("Helper log:\n" + adb("shell", "cat", HELPER_LOG, check=False)[-5000:])
            raise RuntimeError("Buddy did not satisfy all cold-start recovery checks within 110 seconds")

        final_components = [item for item in current_enabled.split(":") if item]
        service_count = sum(1 for item in final_components if component_matches(item, SERVICE))
        if service_count != 1 or not has_component(current_enabled, SENTINEL):
            raise RuntimeError("Recovery lost or duplicated Accessibility components: " + current_enabled)
        if not device_port_open(8771):
            raise RuntimeError("Helper exited immediately after MCP recovered")
        authenticated_mcp_ping(mcp_token)
        print("PASS T-07/T-09: watchdog retry recovered Accessibility and MCP after helper-first startup; sentinel preserved")
        print("PASS MCP auth: unauthenticated request returned 401 and authenticated JSON-RPC ping returned 200")

        # T-13: prove completed MCP operations replay after the cold recovery path,
        # even when the retry carries a different JSON-RPC id.
        replay_key = "buddy-cold-recovery-explicit-replay"
        first_body = json.dumps({
            "jsonrpc": "2.0", "id": "cold-recovery-first",
            "method": "tools/call",
            "params": {"name": "wait", "arguments": {"ms": 450}},
        })
        first = http.client.HTTPConnection("127.0.0.1", MCP_LOCAL, timeout=10)
        try:
            first.request("POST", "/mcp", body=first_body, headers={
                "Authorization": "Bearer " + mcp_token,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Request-Id": replay_key,
            })
            first_response = first.getresponse()
            first_payload = json.loads(first_response.read())
            if first_response.status != 200 or "result" not in first_payload or first_payload.get("error"):
                raise RuntimeError("Cold-recovery MCP seed operation failed: {!r}".format(first_payload))
        finally:
            first.close()

        retry_body = json.dumps({
            "jsonrpc": "2.0", "id": "cold-recovery-retry",
            "method": "tools/call",
            "params": {"name": "wait", "arguments": {"ms": 450}},
        })
        retry = http.client.HTTPConnection("127.0.0.1", MCP_LOCAL, timeout=5)
        retry_started = time.monotonic()
        try:
            retry.request("POST", "/mcp", body=retry_body, headers={
                "Authorization": "Bearer " + mcp_token,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Request-Id": replay_key,
            })
            retry_response = retry.getresponse()
            retry_payload = json.loads(retry_response.read())
        finally:
            retry.close()
        if (retry_response.status != 200 or retry_payload.get("id") != "cold-recovery-retry"
                or retry_payload.get("result") != first_payload.get("result")
                or time.monotonic() - retry_started > 0.5):
            raise RuntimeError(
                "Cold-recovery MCP replay did not return the cached result exactly once: {!r}".format(retry_payload)
            )
        print("PASS T-13: completed MCP operation replayed after cold recovery without re-execution")

        # T-11: force-stop Buddy, then prove a helper without any MCP owner releases
        # its listener and process after the existing 120-second grace.
        adb("shell", "kill", helper_pid, check=False)
        if not wait_for(lambda: device_port_open(8771), False, 10):
            raise RuntimeError("Could not stop the first cold-recovery helper before the orphan test")
        helper_pid = ""
        adb("shell", "am", "force-stop", PACKAGE)
        time.sleep(2)
        if mcp_open():
            raise RuntimeError("MCP 8765 remained open after Buddy force-stop; orphan test is invalid")
        watchdog_command = (
            "CLASSPATH='" + apk_path + "' app_process /system/bin "
            "app.buddy.assistant.ShellLooperSmoke 8771 " + helper_token + " " + mcp_token
            + " stay-long > " + HELPER_LOG + " 2>&1 & echo $!"
        )
        watchdog_pid = adb("shell", "sh -c " + shlex.quote(watchdog_command)).strip().splitlines()[-1]
        if not watchdog_pid.isdigit() or not wait_for(lambda: device_port_open(8771), True, 30):
            raise RuntimeError("The no-MCP helper did not open 8771 for the owner-timeout test")
        started = time.monotonic()
        deadline = started + 135
        while time.monotonic() < deadline and device_port_open(8771):
            time.sleep(2)
        elapsed = time.monotonic() - started
        if device_port_open(8771) or process_alive(watchdog_pid):
            raise RuntimeError(
                "Helper remained alive without MCP beyond the 120-second owner grace; "
                "elapsed={:.1f}s pid={}".format(elapsed, watchdog_pid)
            )
        if elapsed < 110:
            raise RuntimeError("Helper exited before the bounded 120-second grace: {:.1f}s".format(elapsed))
        print("PASS T-11: helper released port 8771 and exited after the 120-second MCP-owner grace")

    finally:
        for pid in (helper_pid, watchdog_pid):
            if pid and process_alive(pid):
                adb("shell", "kill", pid, check=False)
        adb("forward", "--remove", "tcp:{}".format(HELPER_LOCAL), check=False)


if __name__ == "__main__":
    main()
