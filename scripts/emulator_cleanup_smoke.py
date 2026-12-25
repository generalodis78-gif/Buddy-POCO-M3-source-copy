#!/usr/bin/env python3
"""Verify Buddy releases all listener sockets after Accessibility shutdown."""
import subprocess
import sys
import time

WATCHED_PORTS = {8765, 8766, 8767, 8771, 8772, 5138}


def listening_ports():
    table = subprocess.check_output(
        ["adb", "shell", "cat", "/proc/net/tcp", "/proc/net/tcp6"],
        text=True,
    )
    ports = set()
    for line in table.splitlines():
        fields = line.split()
        if len(fields) < 4 or fields[3] != "0A":
            continue
        try:
            ports.add(int(fields[1].rsplit(":", 1)[1], 16))
        except (IndexError, ValueError):
            continue
    return ports


remaining = set()
for _ in range(30):
    remaining = listening_ports() & WATCHED_PORTS
    if not remaining:
        print("PASS: Buddy listener ports closed after Accessibility service shutdown")
        sys.exit(0)
    time.sleep(1)

subprocess.run(
    ["adb", "logcat", "-d", "-s", "AndroidRuntime:E", "BuddyMcp:W"],
    check=False,
)
raise SystemExit(
    "FAIL: Buddy listener ports remained open: "
    + ", ".join(str(port) for port in sorted(remaining))
)
