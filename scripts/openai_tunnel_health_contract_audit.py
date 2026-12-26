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

print("PASS: Tunnel status distinguishes process, local readiness, external polling, MCP and accepted response delivery")
