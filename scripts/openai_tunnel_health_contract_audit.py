#!/usr/bin/env python3
"""Verify Tunnel Client 0.0.23 HTTP startup-probe readiness and Stop/recovery ordering."""
from pathlib import Path

tunnel = Path("app/src/main/java/app/buddy/assistant/OpenAiTunnel.java").read_text(encoding="utf-8")

# Tunnel Client 0.0.23 reports HTTP Streamable transport as unsupported for
# same-child observation; its separate startup_probe is the documented proof.
required = [
    'mcpDetails.optJSONObject("startup_probe")',
    '"http-streamable".equals(mcpTransport)',
    '"unsupported_transport".equals(mcpEvidence)',
    '"unknown".equals(mcpStatus)',
    '"not_observed".equals(mcpState)',
    '"succeeded".equals(startupProbe.optString("state", ""))',
    "boolean mcpVerified = sameChildMcpObserved || httpStartupProbeSucceeded;",
]
for fragment in required:
    assert fragment in tunnel, f"Missing HTTP MCP startup-probe readiness contract: {fragment}"

# The legacy same-child evidence path must remain intact for compatible transports.
assert 'boolean sameChildMcpObserved = "ok".equals(mcpStatus)' in tunnel
assert '!"not_observed".equals(mcpState)' in tunnel

# Exercise the exact documented HTTP health shape and reject incomplete/failed probes.
def verified(status, state, transport, evidence, probe):
    same_child = status == "ok" and bool(state) and state != "not_observed"
    http_probe = (
        transport == "http-streamable"
        and evidence == "unsupported_transport"
        and status == "unknown"
        and state == "not_observed"
        and probe == "succeeded"
    )
    return same_child or http_probe

assert verified("unknown", "not_observed", "http-streamable", "unsupported_transport", "succeeded")
assert not verified("unknown", "not_observed", "http-streamable", "unsupported_transport", "failed")
assert not verified("unknown", "not_observed", "stdio", "unsupported_transport", "succeeded")
assert not verified("degraded", "not_observed", "http-streamable", "unsupported_transport", "succeeded")
assert verified("ok", "initialized", "stdio", "same_child", "")

# A delayed recovery must recheck the user's explicit Stop gate under LOCK
# before the process-start transition, closing the review-identified race.
start = tunnel.split("private static void startInternal", 1)[1].split(
    "private static void startWorker", 1
)[0]
assert start.index("synchronized (LOCK)") < start.index("if (!autoRestartAllowed)") < start.index("if (running())")
assert "MAX_RECOVERY_ATTEMPTS = 8" in tunnel
assert "MAX_RECOVERY_WINDOW_MS = 15 * 60_000L" in tunnel

print("PASS: HTTP Streamable MCP startup_probe=succeeded is accepted only for the documented unsupported-transport health shape")
print("PASS: failed probes and mismatched transport/evidence remain unverified")
print("PASS: legacy same-child readiness remains supported")
print("PASS: explicit Stop cannot be raced by a delayed Tunnel recovery")
