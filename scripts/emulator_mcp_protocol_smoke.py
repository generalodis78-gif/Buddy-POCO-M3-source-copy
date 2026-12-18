#!/usr/bin/env python3
"""Exercise the real Buddy MCP 8765 JSON-RPC contract on the Android 10 emulator.

The token is read from the debuggable smoke install's private preferences and is
never printed. This tests the production McpServer listener and dispatcher.
"""
import http.client
import json
import re
import subprocess
import xml.etree.ElementTree as ET

HOST = "127.0.0.1"
PORT = 18765  # adb forward -> emulator loopback 8765
PACKAGE = "app.buddy.assistant"
PROTOCOL = "2025-06-18"


def adb(*args):
    result = subprocess.run(
        ["adb", *args], text=True, capture_output=True, timeout=30, check=False
    )
    if result.returncode:
        raise SystemExit(
            f"FAIL: adb {' '.join(args)} returned {result.returncode}: "
            f"{result.stdout}{result.stderr}"
        )
    return result.stdout + result.stderr


def read_token():
    prefs = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
    try:
        root = ET.fromstring(prefs)
    except ET.ParseError as exc:
        raise SystemExit(f"FAIL: Buddy preferences XML is invalid: {exc}") from exc
    token = next(
        (node.text for node in root.findall("string")
         if node.attrib.get("name") == "token"),
        None,
    )
    if not token or not re.fullmatch(r"[0-9a-f]{48}", token):
        raise SystemExit("FAIL: no valid Buddy MCP token in private preferences")
    return token


def request(body=None, token=None):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=25)
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    payload = None if body is None else json.dumps(body, separators=(",", ":"))
    conn.request("GET" if body is None else "POST", "/mcp", body=payload, headers=headers)
    response = conn.getresponse()
    status = response.status
    headers_out = {k.lower(): v for k, v in response.getheaders()}
    raw = response.read()
    conn.close()
    return status, headers_out, raw


def rpc(token, method, params, request_id):
    status, headers, raw = request({
        "jsonrpc": "2.0", "id": request_id, "method": method, "params": params
    }, token)
    if status != 200:
        raise SystemExit(
            f"FAIL: authenticated {method} returned HTTP {status}: {raw[:500]!r}"
        )
    if "application/json" not in headers.get("content-type", "").lower():
        raise SystemExit(
            f"FAIL: {method} response has unexpected Content-Type: "
            f"{headers.get('content-type')!r}"
        )
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"FAIL: {method} response is not JSON: {raw[:500]!r}") from exc
    if data.get("jsonrpc") != "2.0" or data.get("id") != request_id:
        raise SystemExit(f"FAIL: {method} returned invalid JSON-RPC envelope: {data!r}")
    if "error" in data:
        raise SystemExit(f"FAIL: {method} returned JSON-RPC error: {data['error']!r}")
    if not isinstance(data.get("result"), dict):
        raise SystemExit(f"FAIL: {method} has no object result: {data!r}")
    return data["result"]


token = read_token()

# Missing and incorrect credentials must both be rejected by the real listener.
status, _, raw = request({"jsonrpc": "2.0", "id": 90, "method": "ping", "params": {}}, None)
if status != 401:
    raise SystemExit(f"FAIL: missing bearer token returned HTTP {status}: {raw[:300]!r}")
status, _, raw = request({"jsonrpc": "2.0", "id": 91, "method": "ping", "params": {}}, "0" * 48)
if status != 401:
    raise SystemExit(f"FAIL: invalid bearer token returned HTTP {status}: {raw[:300]!r}")
print("PASS: MCP 8765 rejects missing and invalid bearer credentials")

initialized = rpc(token, "initialize", {
    "protocolVersion": PROTOCOL,
    "capabilities": {},
    "clientInfo": {"name": "buddy-ci-contract", "version": "1"},
}, 101)
if initialized.get("protocolVersion") != PROTOCOL:
    raise SystemExit(f"FAIL: initialize negotiated unexpected protocol: {initialized!r}")
if initialized.get("serverInfo", {}).get("name") != "buddy-phone":
    raise SystemExit(f"FAIL: initialize returned unexpected server identity: {initialized!r}")
if "tools" not in initialized.get("capabilities", {}):
    raise SystemExit(f"FAIL: initialize did not advertise tools capability: {initialized!r}")
print("PASS: authenticated initialize negotiates MCP protocol and advertises Buddy tools")

pong = rpc(token, "ping", {}, 102)
if pong != {}:
    raise SystemExit(f"FAIL: ping returned unexpected result: {pong!r}")
print("PASS: authenticated MCP ping")

listed = rpc(token, "tools/list", {}, 103)
tools = listed.get("tools")
if not isinstance(tools, list) or not tools:
    raise SystemExit(f"FAIL: tools/list returned no tools: {listed!r}")
by_name = {item.get("name"): item for item in tools if isinstance(item, dict)}
if "read_screen" not in by_name:
    raise SystemExit("FAIL: tools/list omitted the required read_screen tool")
schema = by_name["read_screen"].get("inputSchema")
if not isinstance(schema, dict) or schema.get("type") != "object":
    raise SystemExit(f"FAIL: read_screen has no valid object inputSchema: {schema!r}")
print(f"PASS: tools/list returned {len(tools)} tools with read_screen schema")

# Invoke a real, read-only Buddy tool through the production dispatcher.
called = rpc(token, "tools/call", {
    "name": "read_screen", "arguments": {}
}, 104)
if called.get("isError") is True:
    raise SystemExit(f"FAIL: read_screen tool returned isError: {called!r}")
content = called.get("content")
if not isinstance(content, list):
    raise SystemExit(f"FAIL: tools/call returned no MCP content array: {called!r}")
texts = [part.get("text", "") for part in content
         if isinstance(part, dict) and part.get("type") == "text"]
joined = "\n".join(texts)
if not re.search(r"Screen\s+\d+x\d+\s+px", joined):
    raise SystemExit(f"FAIL: read_screen returned no real screen dimensions: {joined[:1000]!r}")
print("PASS: tools/call dispatched read_screen and returned structured screen data")

# Unknown methods must be a JSON-RPC method-not-found error, not an HTTP/auth failure.
status, headers, raw = request({
    "jsonrpc": "2.0", "id": 105, "method": "buddy/ci_unknown_method", "params": {}
}, token)
if status != 200:
    raise SystemExit(f"FAIL: unknown JSON-RPC method returned HTTP {status}: {raw[:300]!r}")
try:
    unknown = json.loads(raw)
except json.JSONDecodeError as exc:
    raise SystemExit("FAIL: unknown-method response is not JSON") from exc
if unknown.get("jsonrpc") != "2.0" or unknown.get("id") != 105:
    raise SystemExit(f"FAIL: unknown-method response envelope is invalid: {unknown!r}")
if unknown.get("error", {}).get("code") != -32601:
    raise SystemExit(f"FAIL: unknown method did not return JSON-RPC -32601: {unknown!r}")
print("PASS: JSON-RPC unknown method returns -32601 with matching request ID")
print("PASS: authenticated MCP 8765 protocol contract completed")
