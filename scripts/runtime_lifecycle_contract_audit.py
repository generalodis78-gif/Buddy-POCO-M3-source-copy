#!/usr/bin/env python3
"""Contract for separating transient Accessibility recovery from Stop All."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
runtime = (root / "BuddyRuntime.java").read_text(encoding="utf-8")
service = (root / "BuddyService.java").read_text(encoding="utf-8")
mcp = (root / "McpServer.java").read_text(encoding="utf-8")
helper = (root / "Helper.java").read_text(encoding="utf-8")

assert "void stop() {\n        stop(true, true);" in runtime, (
    "Explicit Stop All must stop the helper and revoke per-run credentials"
)
transient = runtime.split("void stopForAccessibilityRestart()", 1)[1].split(
    "private synchronized void stop(boolean stopBackgroundHelper, boolean revokeRuns)", 1
)[0]
assert "stop(false, false);" in transient, (
    "Transient Accessibility recovery must preserve the helper and per-run credentials"
)
shutdown = runtime.split(
    "private synchronized void stop(boolean stopBackgroundHelper, boolean revokeRuns)", 1
)[1].split("\n    }\n}", 1)[0]
assert "if (stopBackgroundHelper) Background.stopHelper(service);" in shutdown
assert "if (revokeRuns) McpServer.revokeAllRuns();" in shutdown, (
    "Credential revocation must be conditional on a true full stop"
)
assert "McpServer.revokeAllRuns();" not in transient, (
    "Transient Accessibility recovery must not revoke active run tokens"
)

destroy = service.split("public void onDestroy()", 1)[1].split(
    "Handler mainHandler()", 1
)[0]
assert "if (Prefs.accessWanted(this)) runtime.stopForAccessibilityRestart();" in destroy
assert "else runtime.stop();" in destroy, (
    "An orderly user disable must still perform a complete shutdown"
)
assert service.index('startupStep("mcp-session-state", () -> McpServer.load(this));') < service.index(
    'startupStep("mcp-runtime", () -> {'
), "Persisted run credentials must load before the replacement MCP runtime starts"

assert "RUN_KEPT_MS = 24 * 3600_000L" in mcp
assert 'getSharedPreferences("runs"' in mcp
assert "kept.edit().putString(t.toString(), chat + \"|\" + System.currentTimeMillis()).apply();" in mcp
assert "if (now - at > RUN_KEPT_MS) e.remove(v.getKey());" in mcp
assert "if (p == null || !p.isAlive()) {" in helper and "McpServer.revoke(runToken);" in helper, (
    "A per-run credential must be revoked when its helper actually ends"
)

print("PASS: transient Accessibility recovery preserves active run tokens and helper grace period")
print("PASS: full Stop All still revokes credentials and stops the helper")
print("PASS: a replacement MCP runtime reloads retained credentials before accepting calls")
