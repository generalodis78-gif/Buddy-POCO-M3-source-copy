#!/usr/bin/env python3
"""Static contract for truthful OpenAI Secure MCP Tunnel readiness reporting."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
tunnel = (root / "OpenAiTunnel.java").read_text(encoding="utf-8")
setup = (root / "SetupActivity.java").read_text(encoding="utf-8")

assert '"/readyz"' in tunnel, "Local Tunnel readiness probe must remain available"
assert 'healthJson("/health/mcp")' in tunnel
assert 'healthJson("/health/control-plane")' in tunnel
assert 'healthJson("/health/response-delivery")' in tunnel
assert 'lastSuccess != null && lastSuccess != JSONObject.NULL' in tunnel, (
    "External connectivity must require an observed successful control-plane poll"
)
assert 'String controlState = control.optString("state", "");' in tunnel
assert 'boolean pollerActive = "idle".equals(controlState) || "polling".equals(controlState);' in tunnel, (
    "A historical successful poll must not establish readiness after the poller stops or becomes backpressured"
)
assert '"stopped".equals(controlState)' in tunnel
assert '"backpressured".equals(controlState)' in tunnel
assert 'accepted < 1L' in tunnel and '"accepted".equals(deliveryState)' in tunnel, (
    "Connected and ready must require a successfully accepted response upload"
)
assert 'return "Connected and ready";' in tunnel
assert "static boolean verifiedReady()" in tunnel
assert 'return running() && "Connected and ready".equals(state);' in tunnel
assert "watchHealth(started, ticket);" in tunnel
assert 'state = "Local runtime ready; waiting for external MCP verification";' in tunnel, (
    "A local readyz response must not be reported as a verified external connection"
)
assert 'addControlStatus(tunnel, "OpenAI Secure MCP Tunnel", OpenAiTunnel.state(this), OpenAiTunnel.verifiedReady());' in setup
assert 'boolean tunnelRunning = OpenAiTunnel.verifiedReady();' in setup
assert 'if (!base.startsWith("http://127.0.0.1:") && !base.startsWith("http://localhost:"))' in tunnel, (
    "Tunnel health endpoints must remain loopback-only"
)
assert "runtimeKey" not in tunnel.split("String yaml =", 1)[1], (
    "Runtime API key must never be embedded in the tunnel YAML"
)
assert "callback.onResult(false," in tunnel, (
    "Starting a locally ready tunnel must not claim external end-to-end readiness"
)
assert "MAX_RECOVERY_ATTEMPTS = 8" in tunnel
assert "MAX_RECOVERY_WINDOW_MS = 15 * 60_000L" in tunnel
assert "BASE_RECOVERY_DELAY_MS << Math.min(recoveryAttempts, 6)" in tunnel
assert "private static void scheduleRecovery(String reason)" in tunnel
assert "if (unexpected) scheduleRecovery(lastError)" in tunnel
assert "autoRestartAllowed = false;" in tunnel and "cancelRecoveryLocked();" in tunnel
assert 'state = "Recovering Tunnel";' in tunnel, (
    "Unexpected Tunnel process exits must be visible as bounded recovery, not a false ready state"
)

print("PASS: Tunnel readiness requires an active poller, not only a historical successful poll")
print("PASS: stopped and backpressured control-plane states cannot be reported as fully ready")
print("PASS: Tunnel status distinguishes process, local readiness, external polling, MCP and accepted response delivery")
print("PASS: unexpected Tunnel exits use single-flight bounded exponential recovery; explicit stop cancels retries")
