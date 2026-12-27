#!/usr/bin/env python3
"""Exercise Tunnel Client 0.0.23 local dev-proxy forwarding against Buddy API-29; no hosted control plane."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import select
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

HOST = "127.0.0.1"
PORT = 18765
PACKAGE = "app.buddy.assistant"
CLIENT = os.environ.get("TUNNEL_CLIENT_BIN", "tunnel-client")
LOG = Path("/tmp/buddy-tunnel-client-dev-proxy.log")


def adb(*args: str) -> str:
    result = subprocess.run(
        ["adb", *args], text=True, capture_output=True, timeout=30, check=False
    )
    if result.returncode:
        raise RuntimeError(
            "adb {} failed: {}{}".format(" ".join(args), result.stdout, result.stderr)
        )
    return result.stdout + result.stderr


def read_token() -> str:
    prefs = adb("shell", "run-as", PACKAGE, "cat", "shared_prefs/buddy.xml")
    root = ET.fromstring(prefs)
    token = next(
        (node.text for node in root.findall("string")
         if node.attrib.get("name") == "token"),
        None,
    )
    if not token or not re.fullmatch(r"[0-9a-f]{48}", token):
        raise RuntimeError("Buddy did not persist a valid MCP token")
    return token


def rpc(method: str, params: dict | None = None, request_id: str | int = 1) -> dict:
    value = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        value["params"] = params
    return value


def post(url: str, payload: dict, request_id: str | None = None, timeout: int = 30, auth: str | None = None):
    parsed = urlsplit(url)
    if parsed.scheme != "http" or not parsed.hostname or not parsed.port:
        raise RuntimeError("Unsupported tunnel-client MCP URL: {!r}".format(url))
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if request_id:
        headers["X-Request-Id"] = request_id
    if auth:
        headers["Authorization"] = "Bearer " + auth
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=timeout)
    try:
        connection.request(
            "POST", parsed.path or "/",
            body=json.dumps(payload, separators=(",", ":")),
            headers=headers,
        )
        response = connection.getresponse()
        raw = response.read()
        if response.status not in (200, 202):
            raise RuntimeError(
                "Tunnel ingress returned HTTP {}: {!r}".format(response.status, raw[:1000])
            )
        if response.status == 202:
            return response.status, None
        try:
            return response.status, json.loads(raw)
        except json.JSONDecodeError as error:
            raise RuntimeError("Tunnel ingress returned invalid JSON: {!r}".format(raw[:1000])) from error
    finally:
        connection.close()


def get_json(url: str) -> dict:
    parsed = urlsplit(url)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        connection.request("GET", parsed.path or "/")
        response = connection.getresponse()
        raw = response.read()
        if response.status != 200:
            raise RuntimeError("Tunnel health returned HTTP {}".format(response.status))
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise RuntimeError("Tunnel health response is not a JSON object")
        return value
    finally:
        connection.close()


def start_proxy(token: str):
    binary = Path(CLIENT)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise RuntimeError("Tunnel Client 0.0.23 binary is missing or not executable: {}".format(CLIENT))
    env = os.environ.copy()
    # Keep the per-install MCP token out of argv and CI logs.
    env["BUDDY_MCP_TEST_AUTHORIZATION"] = "Bearer " + token
    env["MCP_EXTRA_HEADERS"] = "Authorization: env:BUDDY_MCP_TEST_AUTHORIZATION"
    # Tunnel Client 0.0.23 uses a separate header set for startup discovery/probes;
    # include the same per-install token there or initialize readiness fails with 401.
    env["MCP_DISCOVERY_EXTRA_HEADERS"] = "Authorization: env:BUDDY_MCP_TEST_AUTHORIZATION"
    command = [
        str(binary), "dev", "proxy",
        "--mcp-server-url", "http://127.0.0.1:{}/mcp".format(PORT),
        "--health-listen-addr", "127.0.0.1:0",
        "--readiness-timeout", "30s",
        "--print-json",
    ]
    log = LOG.open("w", encoding="utf-8")
    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=log, bufsize=0, env=env
    )
    output = bytearray()
    deadline = time.monotonic() + 60
    try:
        if process.stdout is None:
            raise RuntimeError("Tunnel Client stdout was not created")
        stdout_fd = process.stdout.fileno()
        # Read the pipe at the file-descriptor level. select() on a buffered
        # TextIOWrapper can miss additional pretty-printed JSON lines already
        # held in Python's internal buffer after the first readline().
        os.set_blocking(stdout_fd, False)
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("Tunnel Client exited during startup ({}); stdout={!r}; stderr={}".format(
                    process.returncode,
                    output.decode("utf-8", errors="replace"),
                    LOG.read_text(encoding="utf-8")[-5000:]
                ))
            ready, _, _ = select.select([stdout_fd], [], [], 0.5)
            if not ready:
                continue
            chunk = os.read(stdout_fd, 4096)
            if not chunk:
                continue
            output.extend(chunk)
            try:
                info = json.loads(output.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if not isinstance(info, dict) or not info.get("mcp_url"):
                raise RuntimeError("Tunnel Client printed incomplete proxy information: {!r}".format(info))
            process.stdout.close()
            return process, log, info
        raise RuntimeError("Timed out waiting for Tunnel Client dev proxy readiness; stdout={!r}; stderr={}".format(
            output.decode("utf-8", errors="replace"),
            LOG.read_text(encoding="utf-8")[-5000:]
        ))
    except Exception:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if process.stdout is not None and not process.stdout.closed:
            process.stdout.close()
        log.close()
        raise


def stop_proxy(process, log) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    log.close()


def main() -> None:
    token = read_token()
    process, log, info = start_proxy(token)
    try:
        mcp_url = info["mcp_url"]
        health_url = info.get("health_url")
        print("PASS: Tunnel Client 0.0.23 local in-memory dev proxy started with Buddy MCP as its backend")

        # The 2026-07-28 self-contained path must work without initialize.
        modern_params = {"_meta": {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {
                "name": "buddy-tunnel-client-modern-itest", "version": "0.0.23",
            },
            "io.modelcontextprotocol/clientCapabilities": {},
        }}
        status, discovered = post(
            mcp_url, rpc("server/discover", modern_params, "modern-server-discover")
        )
        discovery = discovered.get("result", {}) if isinstance(discovered, dict) else {}
        server_meta = discovery.get("_meta", {}).get("io.modelcontextprotocol/serverInfo", {})
        if status != 200 or not isinstance(discovered, dict) or discovered.get("error"):
            raise RuntimeError("Modern server/discover failed: {!r}".format(discovered))
        if discovery.get("resultType") != "complete" or "2026-07-28" not in discovery.get("supportedVersions", []):
            raise RuntimeError("Modern server/discover returned an incomplete version contract: {!r}".format(discovery))
        if server_meta.get("name") != "buddy-phone" or server_meta.get("version") != "2.4.20":
            raise RuntimeError("Modern server/discover returned incorrect Buddy serverInfo: {!r}".format(server_meta))
        print("PASS: modern server/discover works without initialize and advertises 2026-07-28")

        status, modern_listed = post(
            mcp_url, rpc("tools/list", modern_params, "modern-tools-list")
        )
        modern_tools = modern_listed.get("result", {}) if isinstance(modern_listed, dict) else {}
        modern_names = [item.get("name") for item in modern_tools.get("tools", [])]
        if status != 200 or modern_listed.get("error") or modern_tools.get("resultType") != "complete":
            raise RuntimeError("Modern tools/list did not return a complete catalog: {!r}".format(modern_listed))
        if "read_screen" not in modern_names or "wait" not in modern_names:
            raise RuntimeError("Modern tools/list omitted required Buddy tools: {!r}".format(modern_names))
        print("PASS: modern tools/list returns the complete Buddy catalog ({} tools)".format(len(modern_names)))

        # Prove idempotency from Buddy's own execution journal, not a fragile
        # wall-clock threshold affected by emulator and proxy scheduling.
        adb("logcat", "-c")
        expected_correlation = hashlib.sha256(
            b"buddy-modern-tool-call"
        ).hexdigest()[:12]

        modern_call_params = dict(modern_params)
        modern_call_params["_meta"] = dict(modern_params["_meta"])
        modern_call_params["_meta"]["progressToken"] = "retry-metadata-one"
        modern_call_params.update({"name": "wait", "arguments": {"ms": 700}})
        first_call_started = time.monotonic()
        status, modern_called = post(
            mcp_url, rpc("tools/call", modern_call_params, "modern-tool-call"),
            request_id="buddy-modern-tool-call",
        )
        first_call_elapsed = time.monotonic() - first_call_started
        modern_result = modern_called.get("result", {}) if isinstance(modern_called, dict) else {}
        if status != 200 or modern_called.get("error") or modern_result.get("resultType") != "complete":
            raise RuntimeError("Modern tools/call failed: {!r}".format(modern_called))
        if modern_result.get("isError") or not modern_result.get("content"):
            raise RuntimeError("Modern tools/call returned an empty/error result: {!r}".format(modern_result))
        if first_call_elapsed < 0.55:
            raise RuntimeError("Modern wait action returned too quickly to verify replay timing")

        # Retry the same action and X-Request-Id with refreshed protocol metadata.
        # Metadata is not part of the action fingerprint; the completed result must replay.
        retry_params = dict(modern_call_params)
        retry_params["_meta"] = dict(modern_call_params["_meta"])
        retry_params["_meta"]["progressToken"] = "retry-metadata-two"
        retry_started = time.monotonic()
        retry_status, retry_response = post(
            mcp_url, rpc("tools/call", retry_params, "modern-tool-call-retry"),
            request_id="buddy-modern-tool-call",
        )
        retry_elapsed = time.monotonic() - retry_started
        retry_result = retry_response.get("result", {}) if isinstance(retry_response, dict) else {}
        if retry_status != 200 or retry_response.get("error") or retry_response.get("id") != "modern-tool-call-retry":
            raise RuntimeError("Modern tools/call retry failed: {!r}".format(retry_response))
        if retry_result.get("resultType") != "complete" or retry_result.get("isError"):
            raise RuntimeError("Modern tools/call retry returned an invalid replay: {!r}".format(retry_result))
        execution_log = adb(
            "logcat", "-d", "-s", "BuddyMcp:I", "BuddyMcp:W", "*:S"
        )
        correlation_lines = [
            line for line in execution_log.splitlines()
            if "correlation={} ".format(expected_correlation) in line
            and "name=wait" in line
        ]
        completed = [line for line in correlation_lines if "tool-complete " in line]
        replayed = [line for line in correlation_lines if "tool-replay " in line]
        if len(completed) != 1 or len(replayed) != 1:
            raise RuntimeError(
                "Modern retry was not proven to replay exactly once: "
                "expected one tool-complete and one tool-replay for correlation {}; "
                "completed={}, replayed={}, journal={!r}".format(
                    expected_correlation, len(completed), len(replayed),
                    correlation_lines[-20:]
                )
            )
        print("PASS: modern tools/call executed exactly once and retry hit Buddy replay journal "
              "(first {:.2f}s, retry {:.2f}s)".format(first_call_elapsed, retry_elapsed))

        # The same action/request id may be retried after a client protocol change.
        # The cached action is replayed, but the response envelope must match legacy.
        legacy_replay_started = time.monotonic()
        legacy_replay_status, legacy_replay = post(
            mcp_url,
            rpc("tools/call", {"name": "wait", "arguments": {"ms": 700}}, "legacy-tool-call-replay"),
            request_id="buddy-modern-tool-call",
        )
        legacy_replay_elapsed = time.monotonic() - legacy_replay_started
        legacy_replay_result = legacy_replay.get("result", {}) if isinstance(legacy_replay, dict) else {}
        if legacy_replay_status != 200 or legacy_replay.get("error") or legacy_replay.get("id") != "legacy-tool-call-replay":
            raise RuntimeError("Legacy replay of modern action failed: {!r}".format(legacy_replay))
        if "resultType" in legacy_replay_result or legacy_replay_result.get("isError") or not legacy_replay_result.get("content"):
            raise RuntimeError("Legacy replay kept an incompatible modern result envelope: {!r}".format(legacy_replay_result))
        legacy_log = adb(
            "logcat", "-d", "-s", "BuddyMcp:I", "BuddyMcp:W", "*:S"
        )
        legacy_lines = [
            line for line in legacy_log.splitlines()
            if "correlation={} ".format(expected_correlation) in line
            and "name=wait" in line
        ]
        legacy_replays = [line for line in legacy_lines if "tool-replay " in line]
        legacy_completions = [line for line in legacy_lines if "tool-complete " in line]
        if len(legacy_replays) != 2 or len(legacy_completions) != 1:
            raise RuntimeError(
                "Cross-protocol replay was not proven: expected two replay journal hits "
                "and one execution for correlation {}; completions={}, replays={}, journal={!r}".format(
                    expected_correlation, len(legacy_completions), len(legacy_replays),
                    legacy_lines[-20:]
                )
            )
        print("PASS: cached modern action replays with legacy response shape; journal confirms one execution")

        # Keep the original 2025-06-18 initialize/initialized path unchanged.
        status, initialized = post(mcp_url, rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "buddy-tunnel-client-itest", "version": "0.0.23"},
        }, "tunnel-initialize"))
        if status != 200 or not isinstance(initialized, dict):
            raise RuntimeError("Forwarded initialize did not return JSON-RPC")
        if initialized.get("id") != "tunnel-initialize" or "result" not in initialized:
            raise RuntimeError("Forwarded initialize lost its id or result: {!r}".format(initialized))
        if initialized["result"].get("protocolVersion") != "2025-06-18":
            raise RuntimeError("Forwarded initialize negotiated an unexpected protocol version")
        print("PASS: legacy initialize and modern self-contained protocol both work")
        status, notification = post(
            mcp_url,
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        if status != 202 or notification is not None:
            raise RuntimeError("Buddy notifications/initialized must return HTTP 202 without a JSON-RPC body")
        print("PASS: notifications/initialized is accepted without a JSON-RPC response")

        status, listed = post(mcp_url, rpc("tools/list", request_id="tunnel-tools-list"))
        tools = listed.get("result", {}).get("tools", []) if isinstance(listed, dict) else []
        names = [item.get("name") for item in tools]
        if status != 200 or not names or "read_screen" not in names or "wait" not in names:
            raise RuntimeError("Forwarded tools/list returned an incomplete catalog: {!r}".format(names))
        print("PASS: Tunnel Client forwarded tools/list ({} tools)".format(len(names)))

        started = time.monotonic()
        status, called = post(mcp_url, rpc("tools/call", {
            "name": "wait", "arguments": {"ms": 250},
        }, "tunnel-tool-call"), request_id="buddy-tunnel-client-tool-call")
        elapsed = time.monotonic() - started
        result = called.get("result", {}) if isinstance(called, dict) else {}
        if status != 200 or not isinstance(called, dict) or called.get("id") != "tunnel-tool-call" or "error" in called:
            raise RuntimeError("Forwarded tools/call failed: {!r}".format(called))
        if result.get("isError") or not result.get("content"):
            raise RuntimeError("Forwarded tool result was empty or isError: {!r}".format(result))
        if elapsed < 0.15:
            raise RuntimeError("Tool call returned too early; execution may have been skipped")
        print("PASS: Tunnel Client executed Buddy wait tool and returned its result ({:.2f}s)".format(elapsed))

        status, screen = post(mcp_url, rpc("tools/call", {
            "name": "read_screen", "arguments": {},
        }, "tunnel-read-screen"), request_id="buddy-tunnel-client-read-screen")
        screen_result = screen.get("result", {}) if isinstance(screen, dict) else {}
        screen_text = " ".join(
            item.get("text", "") for item in screen_result.get("content", [])
            if isinstance(item, dict)
        )
        if status != 200 or not isinstance(screen, dict) or screen.get("id") != "tunnel-read-screen" or screen_result.get("isError") or not screen_text.strip():
            raise RuntimeError("Tunnel Client read_screen did not return a real device result: {!r}".format(screen))
        print("PASS: Tunnel Client executed read_screen on the Android device and returned screen content")

        # Verify the local control-plane poll and response-upload evidence after a real tool call.
        if not health_url:
            raise RuntimeError("Tunnel Client did not publish its health URL")
        health_base = health_url.rsplit("/readyz", 1)[0]
        control = get_json(health_base + "/health/control-plane")
        control_details = control.get("details", {})
        if control.get("status") != "ok" or control.get("state") not in ("idle", "polling") or not control_details.get("last_success"):
            raise RuntimeError("Tunnel Client control-plane poll was not confirmed: {!r}".format(control))
        mcp = get_json(health_base + "/health/mcp")
        mcp_details = mcp.get("details", {})
        startup_probe = mcp_details.get("startup_probe", {})
        # For HTTP Streamable transport, same-child protocol observation is intentionally
        # unsupported; successful startup initialize is exposed separately in startup_probe.
        if startup_probe.get("state") != "succeeded":
            raise RuntimeError("Tunnel Client HTTP MCP initialize probe was not confirmed: {!r}".format(mcp))
        delivery = get_json(health_base + "/health/response-delivery")
        delivery_details = delivery.get("details", {})
        if delivery.get("status") != "ok" or delivery.get("state") != "accepted" or delivery_details.get("accepted", 0) < 1:
            raise RuntimeError("Tunnel Client response upload was not accepted: {!r}".format(delivery))
        print("PASS: local proxy poll, MCP startup initialize probe and local response delivery are confirmed (hosted OpenAI control plane not exercised)")
    finally:
        stop_proxy(process, log)


if __name__ == "__main__":
    main()
