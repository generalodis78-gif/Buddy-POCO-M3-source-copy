#!/usr/bin/env python3
"""Static safety and lifecycle coverage contract for Buddy's persistent journal."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
journal = (root / "LifecycleJournal.java").read_text(encoding="utf-8")
app = (root / "BuddyApp.java").read_text(encoding="utf-8")
service = (root / "BuddyService.java").read_text(encoding="utf-8")
runtime = (root / "BuddyRuntime.java").read_text(encoding="utf-8")
mcp = (root / "McpServer.java").read_text(encoding="utf-8")
background = (root / "Background.java").read_text(encoding="utf-8")
tunnel = (root / "OpenAiTunnel.java").read_text(encoding="utf-8")
check = (root / "CheckActivity.java").read_text(encoding="utf-8")

assert 'new File(context.getFilesDir(), DIR)' in journal, "Journal must survive cache clearing"
assert "context.getCacheDir()" not in journal, "Journal must not be stored in cache"
assert "MAX_BYTES = 96 * 1024" in journal and "MAX_LINES = 60" in journal
assert "rotateIfNeeded(file)" in journal and "out.getFD().sync()" in journal
assert "process.previous_missing" in journal and "unavailable-api29" in journal
assert "getHistoricalProcessExitReasons" in journal, "Use Android exit evidence where API 30+ provides it"
assert "LifecycleJournal.processStarted(this)" in app
for event in (
    "accessibility.connected", "accessibility.instance_active", "accessibility.startup_complete",
    "accessibility.interrupted", "accessibility.unbound", "accessibility.destroy",
    "accessibility.helper_recovery_requested", "accessibility.helper_response",
    "accessibility.helper_recovery_success", "accessibility.helper_recovery_failed",
):
    assert event in service, f"Missing Accessibility lifecycle event: {event}"
for event in ("accessibility.watchdog_missing", "accessibility.recovery_check_started",
              "accessibility.recovery_check_finished", "accessibility.recovery_check_error"):
    assert event in app, f"Missing Accessibility watchdog event: {event}"
assert "startup.stage_complete" in service and "startup.stage_failed" in service
assert "linux.helper_ping_ok" in service and "linux.helper_ping_failed" in service
for event in ("mcp.server_start_requested", "mcp.server_stop", "mcp.listener_bound", "mcp.listener_bind_failed"):
    assert event in mcp, f"Missing actual MCP listener event: {event}"
for event in ("runtime.start", "mcp.start_requested", "runtime.stop", "mcp.stop"):
    assert event in runtime, f"Missing runtime/MCP event: {event}"
for event in ("helper.start_requested", "helper.start_timeout", "helper.start_completed", "helper.start_failed",
              "helper.stop_requested", "helper.quit_sent", "helper.quit_failed", "helper.shizuku_unbound"):
    assert event in background, f"Missing helper lifecycle event: {event}"
for event in ("tunnel.start_requested", "tunnel.process_started", "tunnel.local_ready",
              "tunnel.process_exit", "tunnel.recovery_scheduled", "tunnel.health_state_changed"):
    assert event in tunnel, f"Missing Tunnel lifecycle event: {event}"
assert "LifecycleJournal.recent(this)" in check, "Check Buddy report must include journal history"
setup = (root / "SetupActivity.java").read_text(encoding="utf-8")
assert "LifecycleJournal.recent(c)" in setup, "Full diagnostic TXT/JSON export must include lifecycle history"
assert "lifecycleHistory" in setup and "Cause attribution" in setup
for event in ("diagnostic.accessibility_snapshot", "diagnostic.linux_snapshot",
              "diagnostic.shizuku_snapshot", "diagnostic.helper_snapshot",
              "diagnostic.mcp_snapshot", "diagnostic.tunnel_snapshot"):
    assert event in setup, f"Missing diagnostic state snapshot: {event}"
assert "runtime.key" not in journal and "Prefs.token" not in journal
assert "screen" not in journal.lower() and "notification" not in journal.lower()
assert "getCacheDir" not in journal and "getFilesDir" in journal
print("PASS: bounded app-private journal survives cache clearing and records process, Accessibility, helper, MCP and Tunnel lifecycle")
print("PASS: Android exit reason is queried only where supported; Android 10 is reported as unavailable")
print("PASS: report includes recent history and journal has no credential or screen-content collection")
