#!/usr/bin/env python3
"""Exercise MCP JSON-RPC contracts, authentication, batching and reconnect on API 29."""
import concurrent.futures
import hashlib
import http.client
import json
import re
import select
import socket
import subprocess
import time
import xml.etree.ElementTree as ET

HOST = "127.0.0.1"
PORT = 18765
PACKAGE = "app.buddy.assistant"


def adb(*args):
    result = subprocess.run(
        ["adb", *args], text=True, capture_output=True, timeout=30, check=False
    )
    if result.returncode:
        raise SystemExit(
            "FAIL: adb {} returned {}\n{}{}".format(
                " ".join(args), result.returncode, result.stdout, result.stderr
            )
        )
    return result.stdout + result.stderr


prefs = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
try:
    root = ET.fromstring(prefs)
except ET.ParseError as error:
    raise SystemExit("FAIL: Buddy preferences XML is invalid: {}".format(error)) from error
token = next(
    (node.text for node in root.findall("string") if node.attrib.get("name") == "token"),
    None,
)
if not token or not re.fullmatch(r"[0-9a-f]{48}", token):
    raise SystemExit("FAIL: Buddy did not persist a valid MCP token")


def request(body=None, auth=token, request_id=None, timeout=20):
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if auth is not None:
        headers["Authorization"] = "Bearer " + auth
    if request_id is not None:
        headers["X-Request-Id"] = request_id
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    conn.request("POST", "/mcp", body=body, headers=headers)
    response = conn.getresponse()
    payload = response.read()
    status = response.status
    conn.close()
    if status not in (200, 202):
        raise AssertionError("unexpected HTTP {}: {!r}".format(status, payload[:1000]))
    if status == 202:
        return status, None
    try:
        return status, json.loads(payload)
    except json.JSONDecodeError as error:
        raise AssertionError("MCP returned invalid JSON: {!r}".format(payload[:1000])) from error


def request_with_response_id(body, request_id):
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": "Bearer " + token,
        "X-Request-Id": request_id,
    }
    conn = http.client.HTTPConnection(HOST, PORT, timeout=10)
    conn.request("POST", "/mcp", body=body, headers=headers)
    response = conn.getresponse()
    status = response.status
    echoed_id = response.getheader("X-Request-Id")
    payload = response.read()
    conn.close()
    if status != 200:
        raise AssertionError("request-id echo probe returned HTTP {}".format(status))
    return json.loads(payload), echoed_id


def rpc(method, params=None, request_id=1):
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
        **({"params": params} if params is not None else {}),
    }


def journal_for(request_id, tool_name="wait"):
    correlation = hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:12]
    lines = adb("logcat", "-d", "-s", "BuddyMcp:V", "*:S").splitlines()
    return [
        line for line in lines
        if "correlation={} ".format(correlation) in line
        and re.search(r"\bname={}($|\s)".format(re.escape(tool_name)), line)
    ]


def assert_replayed_once(request_id, expected_replays=1, expected_deduplicated=0):
    lines = journal_for(request_id)
    completed = [line for line in lines if "tool-complete " in line]
    replayed = [line for line in lines if "tool-replay " in line]
    deduplicated = [line for line in lines if "tool-deduplicated " in line]
    if (len(completed) != 1 or len(replayed) != expected_replays
            or len(deduplicated) != expected_deduplicated):
        raise SystemExit(
            "FAIL: MCP execution journal mismatch for request {!r}: "
            "completed={}, replayed={}, deduplicated={}, journal={!r}".format(
                request_id, len(completed), len(replayed), len(deduplicated), lines[-20:]
            )
        )


def expect_error(body, code, request_id=None):
    status, payload = request(body)
    if status != 200 or not isinstance(payload, dict):
        raise AssertionError("expected one JSON-RPC error response, got {!r}".format(payload))
    error = payload.get("error", {})
    if error.get("code") != code:
        raise AssertionError("expected JSON-RPC error {}, got {!r}".format(code, error))
    if payload.get("id") != request_id:
        raise AssertionError("expected error id {!r}, got {!r}".format(request_id, payload.get("id")))
    return payload


# Authentication must reject absent and incorrect credentials without exposing tools.
for auth in (None, "invalid-test-token"):
    headers = {"Content-Type": "application/json"}
    if auth is not None:
        headers["Authorization"] = "Bearer " + auth
    conn = http.client.HTTPConnection(HOST, PORT, timeout=10)
    conn.request("POST", "/mcp", body=json.dumps(rpc("ping", request_id=1)), headers=headers)
    response = conn.getresponse()
    response.read()
    conn.close()
    if response.status != 401:
        raise SystemExit("FAIL: unauthenticated/invalid-token MCP request returned HTTP {}".format(response.status))
print("PASS: missing and invalid MCP credentials are rejected")

# MCP initialize, ping and tools/list with exact JSON-RPC ids.
status, initialized = request(json.dumps(rpc("initialize", {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "buddy-contract-test", "version": "1"},
}, "init-1")))
if initialized.get("id") != "init-1" or "result" not in initialized:
    raise SystemExit("FAIL: initialize did not preserve its id or return a result: {!r}".format(initialized))
if initialized["result"].get("protocolVersion") != "2025-06-18":
    raise SystemExit("FAIL: initialize returned the wrong protocol version")
status, pong = request(json.dumps(rpc("ping", request_id=2)))
if pong.get("id") != 2 or "result" not in pong or "error" in pong:
    raise SystemExit("FAIL: ping contract failed: {!r}".format(pong))
# Reusing a JSON-RPC id alone is correlation, not an idempotency instruction.
# With no explicit X-Request-Id, two identical calls must each execute.
reused_id_body = json.dumps(rpc("tools/call", {
    "name": "wait",
    "arguments": {"ms": 650},
}, "same-jsonrpc-id"))
for attempt in (1, 2):
    started = time.monotonic()
    status, reused_id_result = request(reused_id_body)
    duration = time.monotonic() - started
    if status != 200 or reused_id_result.get("error") or reused_id_result.get("result", {}).get("isError"):
        raise SystemExit("FAIL: repeated JSON-RPC id call {} failed: {!r}".format(attempt, reused_id_result))
    if duration < 0.5:
        raise SystemExit("FAIL: JSON-RPC id reuse without X-Request-Id was incorrectly deduplicated ({:.2f}s)".format(duration))
print("PASS: same JSON-RPC id without X-Request-Id executes as two independent calls")

# The explicit HTTP request id is the idempotency key. A retried request may
# carry a new JSON-RPC id; replay the result but bind it to the current id.
explicit_header = "buddy-contract-explicit-header-replay"
adb("logcat", "-c")
explicit_first_body = json.dumps(rpc("tools/call", {
    "name": "wait",
    "arguments": {"ms": 700},
}, "explicit-first-id"))
started = time.monotonic()
status, explicit_first = request(explicit_first_body, request_id=explicit_header)
first_elapsed = time.monotonic() - started
if status != 200 or explicit_first.get("error") or explicit_first.get("result", {}).get("isError") or first_elapsed < 0.55:
    raise SystemExit("FAIL: explicit request-id seed operation did not execute: {!r}".format(explicit_first))
explicit_retry_body = json.dumps(rpc("tools/call", {
    "name": "wait",
    "arguments": {"ms": 700},
}, "explicit-retry-id"))
status, explicit_retry = request(explicit_retry_body, request_id=explicit_header)
if status != 200:
    raise SystemExit("FAIL: explicit X-Request-Id retry returned HTTP {}".format(status))
assert_replayed_once(explicit_header)
if explicit_retry.get("id") != "explicit-retry-id":
    raise SystemExit("FAIL: replay retained the old JSON-RPC id instead of the current id: {!r}".format(explicit_retry))
if explicit_retry.get("result") != explicit_first.get("result"):
    raise SystemExit("FAIL: replayed MCP result changed across JSON-RPC ids")
print("PASS: explicit X-Request-Id replays across JSON-RPC ids and rewrites the response id")

response_id = "buddy-contract-response-id"
echo_payload, echoed_id = request_with_response_id(
    json.dumps(rpc("ping", request_id="response-id")), response_id
)
if echo_payload.get("id") != "response-id" or echoed_id != response_id:
    raise SystemExit("FAIL: MCP response did not echo the validated X-Request-Id header")
print("PASS: MCP request ID is echoed in the HTTP response for Tunnel correlation")
status, listed = request(json.dumps(rpc("tools/list", request_id=3)))
tools = listed.get("result", {}).get("tools", [])
names = [item.get("name") for item in tools]
if not names or "read_screen" not in names or len(names) != len(set(names)):
    raise SystemExit("FAIL: tools/list returned an empty, incomplete or duplicate catalog")
print("PASS: initialize, ping and tools/list; {} unique tools".format(len(names)))
print("MCP_TOOL_COUNT={}".format(len(names)))
print("MCP_TOOL_NAMES={}".format(",".join(sorted(names))))
invalid_tools = [
    item.get("name", "<unnamed>")
    for item in tools
    if not isinstance(item.get("description"), str)
    or not item.get("description", "").strip()
    or not isinstance(item.get("inputSchema"), dict)
    or item["inputSchema"].get("type") != "object"
]
if invalid_tools:
    raise SystemExit("FAIL: tools/list has incomplete descriptions or schemas: {!r}".format(invalid_tools))
print("PASS: every listed tool has a description and object input schema")
for item in sorted(tools, key=lambda value: value["name"]):
    print("MCP_TOOL_REGISTRY_ITEM=" + json.dumps(item, ensure_ascii=False, sort_keys=True))

# A harmless Android read proves tools/call returns a real tool result, not only an accepted command.
status, read_result = request(json.dumps(rpc("tools/call", {
    "name": "read_screen",
    "arguments": {},
}, 4)))
result = read_result.get("result", {})
if "error" in read_result or result.get("isError"):
    raise SystemExit("FAIL: safe read_screen tools/call failed: {!r}".format(read_result))
if not result.get("content"):
    raise SystemExit("FAIL: read_screen returned no result content")
print("PASS: tools/call executes read_screen and returns result content")



# A tool execution exception is a tools/call result with isError=true,
# not a top-level JSON-RPC protocol error.
tool_error = rpc("tools/call", {
    "name": "buddy_runtime_contract_unknown_tool",
    "arguments": {},
}, "tool-error-shape")
status, tool_error_response = request(json.dumps(tool_error))
tool_error_result = tool_error_response.get("result", {})
tool_error_content = tool_error_result.get("content", [])
if status != 200 or "error" in tool_error_response:
    raise SystemExit("FAIL: tool execution exception escaped as a top-level JSON-RPC error: {!r}".format(tool_error_response))
if tool_error_response.get("id") != "tool-error-shape" or tool_error_result.get("isError") is not True:
    raise SystemExit("FAIL: tool execution exception did not return an MCP isError tool result: {!r}".format(tool_error_response))
if not tool_error_content or tool_error_content[0].get("type") != "text" or not tool_error_content[0].get("text"):
    raise SystemExit("FAIL: MCP tool error result omitted text content: {!r}".format(tool_error_response))
print("PASS: tool execution exception uses MCP result.content and isError=true")

# A completed tool call must be replayed, not executed again, when the same Tunnel request id is retried.
adb("logcat", "-c")
completed_body = json.dumps(rpc("tools/call", {
    "name": "wait",
    "arguments": {"ms": 700},
}, "idem-completed-1"))
started = time.monotonic()
status, completed_first = request(completed_body, request_id="buddy-contract-idempotency-completed")
first_duration = time.monotonic() - started
if completed_first.get("error") or completed_first.get("result", {}).get("isError"):
    raise SystemExit("FAIL: initial idempotency wait call failed: {!r}".format(completed_first))
if first_duration < 0.55:
    raise SystemExit("FAIL: initial wait tool did not execute for the expected duration")
status, completed_replay = request(completed_body, request_id="buddy-contract-idempotency-completed")
if completed_replay != completed_first:
    raise SystemExit("FAIL: completed MCP operation response changed during replay")
assert_replayed_once("buddy-contract-idempotency-completed")
conflicting_body = json.dumps(rpc("tools/call", {
    "name": "wait",
    "arguments": {"ms": 900},
}, "idem-completed-1"))
status, conflicting_retry = request(
    conflicting_body, request_id="buddy-contract-idempotency-completed"
)
if status != 200 or conflicting_retry.get("error", {}).get("code") != -32600:
    raise SystemExit("FAIL: reusing an operation id with different arguments was not rejected")

# Concurrent retries must be rejected while the original operation is still executing.
adb("logcat", "-c")
inflight_body = json.dumps(rpc("tools/call", {
    "name": "wait",
    "arguments": {"ms": 1800},
}, "idem-inflight-1"))
with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
    original = executor.submit(
        request, inflight_body, token, "buddy-contract-idempotency-inflight", 10
    )
    time.sleep(0.25)
    status, inflight_duplicate = request(
        inflight_body, request_id="buddy-contract-idempotency-inflight"
    )
    if status != 200 or inflight_duplicate.get("error", {}).get("code") != -32002:
        raise SystemExit("FAIL: in-flight duplicate was not rejected safely: {!r}".format(inflight_duplicate))
    status, inflight_first = original.result(timeout=5)
    status, inflight_replay = request(
        inflight_body, request_id="buddy-contract-idempotency-inflight"
    )
    if inflight_replay != inflight_first:
        raise SystemExit("FAIL: completed in-flight operation did not replay its original response")
assert_replayed_once(
    "buddy-contract-idempotency-inflight",
    expected_replays=1,
    expected_deduplicated=1,
)

# Preserve one small result across the later process-restart recovery test.
persisted_body = json.dumps(rpc("tools/call", {
    "name": "wait",
    "arguments": {"ms": 350},
}, "idem-persisted-1"))
status, persisted_result = request(
    persisted_body, request_id="buddy-contract-idempotency-persisted"
)
if persisted_result.get("error") or persisted_result.get("result", {}).get("isError"):
    raise SystemExit("FAIL: persistent idempotency seed operation failed")
print("PASS: completed and in-flight retries are deduplicated; persistent replay seed recorded")

# Invalid requests must produce JSON-RPC errors instead of dropping the TCP connection.
expect_error('{"jsonrpc":"2.0",', -32700, None)
expect_error("", -32700, None)
expect_error("null", -32600, None)
expect_error(json.dumps({"jsonrpc": "1.0", "id": 11, "method": "ping"}), -32600, 11)
expect_error(json.dumps({"jsonrpc": "2.0", "id": 12}), -32600, 12)
expect_error(json.dumps(rpc("ping", [], 13)), -32602, 13)
expect_error(json.dumps(rpc("method/does-not-exist", request_id=14)), -32601, 14)
expect_error(json.dumps(rpc("tools/call", {"arguments": {}}, 15)), -32602, 15)
expect_error(json.dumps(rpc("tools/call", {"name": "read_screen", "arguments": "wrong"}, 16)), -32602, 16)
expect_error(json.dumps({"jsonrpc": "2.0", "id": {"bad": "id"}, "method": "ping"}), -32600, None)
expect_error(json.dumps({
    "jsonrpc": "2.0",
    "id": None,
    "method": "tools/call",
    "params": {"name": "wait", "arguments": {"ms": 10}},
}), -32600, None)
print("PASS: parse errors, invalid requests, invalid params and unknown methods return structured JSON-RPC errors")

# A valid notification receives no response; an empty batch is an invalid request.
status, notification = request(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
if status != 202 or notification is not None:
    raise SystemExit("FAIL: valid notification should not receive a JSON-RPC response")
expect_error("[]", -32600, None)

# Mixed batches must preserve ids and isolate invalid elements.
batch = [
    rpc("ping", request_id=21),
    rpc("method/does-not-exist", request_id=22),
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    42,
]
status, replies = request(json.dumps(batch))
if not isinstance(replies, list) or len(replies) != 3:
    raise SystemExit("FAIL: mixed batch returned the wrong number of responses: {!r}".format(replies))
if replies[0].get("id") != 21 or "result" not in replies[0]:
    raise SystemExit("FAIL: first batch response lost its id")
if replies[1].get("id") != 22 or replies[1].get("error", {}).get("code") != -32601:
    raise SystemExit("FAIL: unknown method in batch was not isolated")
if replies[2].get("id") is not None or replies[2].get("error", {}).get("code") != -32600:
    raise SystemExit("FAIL: invalid batch element did not receive an Invalid Request response")
print("PASS: mixed batch isolates notifications and invalid batch members")
# A single HTTP request ID may contain multiple distinct JSON-RPC tool calls.
batch_tools = [
    rpc("tools/call", {"name": "wait", "arguments": {"ms": 120}}, "batch-wait-1"),
    rpc("tools/call", {"name": "wait", "arguments": {"ms": 120}}, "batch-wait-2"),
]
status, batch_tool_replies = request(
    json.dumps(batch_tools), request_id="buddy-contract-batch-tools"
)
if status != 200 or not isinstance(batch_tool_replies, list) or [
    item.get("id") for item in batch_tool_replies
] != ["batch-wait-1", "batch-wait-2"]:
    raise SystemExit("FAIL: separate tool calls in one HTTP batch collided in the idempotency cache")
print("PASS: distinct JSON-RPC IDs remain separate within one forwarded HTTP request")

# A client that disconnects halfway through a body must not take down the listener.
sock = socket.create_connection((HOST, PORT), timeout=5)
sock.sendall((
    "POST /mcp HTTP/1.1\r\nHost: localhost\r\n"
    "Authorization: Bearer {}\r\nContent-Type: application/json\r\n"
    "Content-Length: 100\r\nConnection: close\r\n\r\n{{"
).format(token).encode("ascii"))
sock.close()
time.sleep(0.2)
status, pong = request(json.dumps(rpc("ping", request_id=30)))
if pong.get("id") != 30 or "result" not in pong:
    raise SystemExit("FAIL: MCP did not recover after a disconnected request")
print("PASS: MCP remains available after a client disconnects mid-request")

# Measure worker growth under authenticated slow-body pressure before changing the executor policy.
def buddy_thread_count():
    pid = subprocess.run(
        ["adb", "shell", "pidof", PACKAGE + ":buddy"],
        text=True, capture_output=True, timeout=15, check=False
    ).stdout.strip()
    if not pid:
        pid = subprocess.run(
            ["adb", "shell", "pidof", PACKAGE],
            text=True, capture_output=True, timeout=15, check=False
        ).stdout.strip()
    if not pid:
        raise AssertionError("Buddy MCP process PID is unavailable during the load test")
    status = adb("shell", "cat", "/proc/{}/status".format(pid.split()[0]))
    match = re.search(r"^Threads:\s+(\d+)$", status, re.MULTILINE)
    if not match:
        raise AssertionError("Could not read Buddy process thread count")
    return int(match.group(1))


baseline_threads = buddy_thread_count()
held = []
for _ in range(48):
    connection = socket.create_connection((HOST, PORT), timeout=5)
    connection.setblocking(False)
    connection.sendall((
        "POST /mcp HTTP/1.1\r\nHost: localhost\r\n"
        "Authorization: Bearer {}\r\nContent-Type: application/json\r\n"
        "Content-Length: 100\r\nConnection: close\r\n\r\n{{"
    ).format(token).encode("ascii"))
    held.append(connection)
# Keep every slow-body socket open while the accept loop drains its
# kernel backlog and the bounded worker queue. A single short select() can
# observe only the first wave and miss 503 replies from later accepted sockets.
busy_responses = 0
received = {connection: bytearray() for connection in held}
deadline = time.monotonic() + 5.0
while time.monotonic() < deadline:
    pending = [connection for connection in held if connection not in received or not received[connection].endswith(b"\\x00")]
    if not pending:
        break
    readable, _, _ = select.select(pending, [], [], 0.25)
    for connection in readable:
        try:
            chunk = connection.recv(4096)
            if chunk:
                received[connection].extend(chunk)
            else:
                received[connection].extend(b"\\x00")
        except (BlockingIOError, OSError):
            received[connection].extend(b"\\x00")
    busy_responses = sum(
        1 for data in received.values()
        if data.startswith(b"HTTP/1.1 503 ") or data.startswith(b"HTTP/1.0 503 ")
    )
    if busy_responses:
        break
loaded_threads = buddy_thread_count()
for connection in held:
    try:
        connection.close()
    except OSError:
        pass
thread_growth = loaded_threads - baseline_threads
if thread_growth > 16 or busy_responses < 1:
    raise SystemExit(
        "FAIL: authenticated connection pressure was not bounded: "
        "thread growth={}, overload 503 responses={}".format(thread_growth, busy_responses)
    )
print("PASS: authenticated connection pressure is bounded (thread growth {}, 503 responses {})".format(
    thread_growth, busy_responses
))

# Unauthenticated peers must not hold every MCP worker for the normal request timeout.
# Send a complete request line followed by an unterminated header on each worker.
stalled_headers = []
try:
    for _ in range(8):
        sock = socket.create_connection((HOST, PORT), timeout=5)
        sock.sendall(b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nX-Stall: ")
        stalled_headers.append(sock)
    time.sleep(0.2)
    started = time.monotonic()
    recovery_deadline = started + 12.0
    recovered_ping = None
    while time.monotonic() < recovery_deadline:
        remaining = recovery_deadline - time.monotonic()
        # The server deliberately gives unauthenticated headers five seconds; allow margin for it to close all stalled workers.
        conn = http.client.HTTPConnection(HOST, PORT, timeout=min(7.0, remaining))
        try:
            conn.request(
                "POST", "/mcp",
                body=json.dumps(rpc("ping", request_id=88)),
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + token,
                },
            )
            response = conn.getresponse()
            payload = response.read()
            if response.status == 503:
                try:
                    busy = json.loads(payload).get("error") == "server_busy"
                except (json.JSONDecodeError, AttributeError):
                    busy = False
                if busy:
                    time.sleep(min(0.25, max(0.0, recovery_deadline - time.monotonic())))
                    continue
            if response.status != 200:
                raise SystemExit("FAIL: MCP recovery returned HTTP {}: {!r}".format(
                    response.status, payload[:1000]
                ))
            recovered_ping = json.loads(payload)
            break
        except (OSError, http.client.HTTPException):
            # A request queued behind bounded unauthenticated-header cleanup may cross the
            # per-attempt socket timeout while still completing on the server. Ping is safe
            # to retry; keep the overall 12-second recovery deadline as the real assertion.
            time.sleep(min(0.25, max(0.0, recovery_deadline - time.monotonic())))
            continue
        finally:
            conn.close()
    elapsed = time.monotonic() - started
    if recovered_ping is None or recovered_ping.get("id") != 88 or "result" not in recovered_ping:
        raise SystemExit("FAIL: valid MCP request did not recover after bounded overload retries")
    if elapsed > 11.5:
        raise SystemExit("FAIL: unauthenticated header stalls held workers too long ({:.2f}s)".format(elapsed))
    print("PASS: valid MCP request recovers from eight stalled unauthenticated headers ({:.2f}s)".format(elapsed))
finally:
    for sock in stalled_headers:
        try:
            sock.close()
        except OSError:
            pass

# Sequential and concurrent request/response cycles exercise connection reuse and worker contention.
for request_id in range(100, 120):
    status, pong = request(json.dumps(rpc("ping", request_id=request_id)))
    if pong.get("id") != request_id or "result" not in pong:
        raise SystemExit("FAIL: sequential MCP cycle {} failed".format(request_id - 99))
print("PASS: 20 sequential authenticated MCP request/response cycles")

def parallel_ping(request_id):
    status, payload = request(json.dumps(rpc("ping", request_id=request_id)), timeout=20)
    if status != 200 or payload.get("id") != request_id or "result" not in payload:
        raise AssertionError("parallel ping {} failed: {!r}".format(request_id, payload))
    return True

started = time.monotonic()
with concurrent.futures.ThreadPoolExecutor(max_workers=24) as executor:
    results = list(executor.map(parallel_ping, range(200, 232)))
elapsed = time.monotonic() - started
if len(results) != 32:
    raise SystemExit("FAIL: parallel MCP request count mismatch")
print("PASS: 32 parallel authenticated ping requests in {:.2f}s".format(elapsed))
