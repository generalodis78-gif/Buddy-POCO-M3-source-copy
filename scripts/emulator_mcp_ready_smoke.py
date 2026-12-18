#!/usr/bin/env python3
"""Wait for the real Buddy MCP listener to recover, then verify auth is enforced."""
import socket
import time

HOST = "127.0.0.1"
PORT = 18765  # adb forward to the emulator's real Buddy port 8765
BODY = b'{"jsonrpc":"2.0","id":90,"method":"ping","params":{}}'
REQUEST = (
    b"POST /mcp HTTP/1.1\r\n"
    b"Host: localhost\r\n"
    b"Content-Type: application/json\r\n"
    + f"Content-Length: {len(BODY)}\r\n".encode("ascii")
    + b"Connection: close\r\n\r\n"
    + BODY
)

deadline = time.monotonic() + 30
last = b""
while time.monotonic() < deadline:
    try:
        with socket.create_connection((HOST, PORT), timeout=2) as conn:
            conn.settimeout(2)
            conn.sendall(REQUEST)
            chunks = []
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
            last = b"".join(chunks)
        if last.startswith(b"HTTP/1.1 401 ") or last.startswith(b"HTTP/1.0 401 "):
            print("PASS: recovered MCP listener is ready and rejects unauthenticated access")
            break
    except (OSError, TimeoutError):
        pass
    time.sleep(1)
else:
    raise SystemExit(
        "FAIL: MCP did not become ready after Accessibility recovery; "
        f"last response={last[:300]!r}"
    )
