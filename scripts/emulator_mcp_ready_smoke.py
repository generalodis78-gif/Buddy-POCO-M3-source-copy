#!/usr/bin/env python3
"""Wait for Buddy MCP to become ready after Android 10 Accessibility recovery."""
import socket
import subprocess
import sys
import time

HOST = "127.0.0.1"
PORT = 18765  # adb-forwarded host port -> emulator 127.0.0.1:8765


def adb(*args):
    return subprocess.run(
        ["adb", *args], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=20, check=False,
    ).stdout.strip()


def diagnostics():
    print("--- Buddy MCP / service logcat ---", flush=True)
    print(adb("logcat", "-d", "-v", "threadtime", "-s",
              "BuddyMcp:V", "BuddyService:V", "BuddyRuntime:V"), flush=True)
    print("--- Buddy service state ---", flush=True)
    print(adb("shell", "dumpsys", "activity", "services", "app.buddy.assistant"), flush=True)
    print("--- TCP table ---", flush=True)
    print(adb("shell", "cat", "/proc/net/tcp", "/proc/net/tcp6"), flush=True)


deadline = time.monotonic() + 35
last_error = "listener has not responded yet"
while time.monotonic() < deadline:
    try:
        with socket.create_connection((HOST, PORT), timeout=2) as connection:
            connection.settimeout(3)
            connection.sendall(
                b"GET /mcp HTTP/1.1\r\n"
                b"Host: localhost\r\n"
                b"Connection: close\r\n\r\n"
            )
            chunks = []
            while True:
                try:
                    chunk = connection.recv(4096)
                except socket.timeout:
                    raise TimeoutError("MCP accepted TCP but did not complete its HTTP response")
                if not chunk:
                    break
                chunks.append(chunk)
            response = b"".join(chunks)
            if b" 401 " in response or response.startswith(b"HTTP/1.1 401") or response.startswith(b"HTTP/1.0 401"):
                print("PASS: MCP listener on 8765 is ready and rejects unauthenticated access")
                print(response[:1000].decode("utf-8", errors="replace"))
                sys.exit(0)
            last_error = f"unexpected or empty HTTP response: {response[:1000]!r}"
    except (OSError, TimeoutError) as error:
        last_error = repr(error)
    time.sleep(1)

print("FAIL: MCP did not produce the expected HTTP 401 after Accessibility recovery: " + last_error,
      file=sys.stderr, flush=True)
diagnostics()
sys.exit(1)
