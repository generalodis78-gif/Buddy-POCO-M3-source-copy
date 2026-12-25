#!/usr/bin/env python3
"""Wait for the Android 10 MCP listener after Accessibility recovery and capture diagnostics on failure."""
import socket
import subprocess
import sys
import time


def adb(*args):
    result = subprocess.run(
        ["adb", *args],
        text=True,
        capture_output=True,
        timeout=30,
    )
    return (result.stdout or "") + (result.stderr or "")


last_response = b""
last_error = ""
for attempt in range(15):
    try:
        with socket.create_connection(("127.0.0.1", 18765), timeout=3) as sock:
            sock.settimeout(3)
            sock.sendall(
                b"GET /mcp HTTP/1.1\r\n"
                b"Host: localhost\r\n"
                b"Connection: close\r\n\r\n"
            )
            chunks = bytearray()
            while len(chunks) < 4096:
                part = sock.recv(4096 - len(chunks))
                if not part:
                    break
                chunks.extend(part)
                if b"\r\n\r\n" in chunks:
                    break
            last_response = bytes(chunks)
        if b"401" in last_response:
            print(
                "PASS: MCP listener on 8765 responds and rejects unauthenticated access "
                "(attempt {})".format(attempt + 1)
            )
            break
        last_error = "HTTP probe returned {!r}".format(last_response)
    except Exception as error:
        last_error = "{}: {}".format(type(error).__name__, error)
    print("MCP recovery probe {}/15: {}".format(attempt + 1, last_error))
    time.sleep(1)
else:
    print("FAIL: MCP listener did not return HTTP 401 within 15 seconds after Accessibility recovery")
    print("Last probe: " + last_error)
    for label, args in (
        ("Buddy PID", ["shell", "pidof", "app.buddy.assistant"]),
        ("Accessibility services", ["shell", "settings", "get", "secure", "enabled_accessibility_services"]),
        ("Accessibility state", ["shell", "dumpsys", "accessibility"]),
        ("Buddy service state", ["shell", "dumpsys", "activity", "services", "app.buddy.assistant"]),
        ("TCP listeners", ["shell", "cat", "/proc/net/tcp", "/proc/net/tcp6"]),
        ("Recent Android logcat", ["logcat", "-d", "-t", "1200"]),
    ):
        print("--- {} ---".format(label))
        try:
            print(adb(*args)[-16000:])
        except Exception as error:
            print("Diagnostic command failed: {}".format(error))
    sys.exit(1)
