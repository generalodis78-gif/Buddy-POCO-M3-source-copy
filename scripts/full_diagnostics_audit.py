#!/usr/bin/env python3
"""Static contract for the read-only Buddy full diagnostics and Download export."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
setup = (root / "SetupActivity.java").read_text(encoding="utf-8")
network = (root / "BuddyNetworkDiagnostics.java").read_text(encoding="utf-8")
build = (root / "BuildInfo.java").read_text(encoding="utf-8")
setup_source = (root / "SetupActivity.java").read_text(encoding="utf-8")

assert 'VERSION = "2.4.25"' in build
assert "VERSION_CODE = 290" in build
assert "private void showControlDiagnostics()" in setup
assert 'addControlButton(actions, R.string.control_diagnostics, false, this::showControlDiagnostics)' in setup
for required in (
    "Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES",
    "BuddyService.get()",
    "Linux.installed(app)",
    'Linux.exec(app, "uname -a; id", 12)',
    "ShizukuBridge.available()",
    "ShizukuBridge.hasPermission()",
    "ShizukuBridge.serverUid()",
    "Background.alive(app)",
    "McpServer",
    "probeMcpHealth(app)",
    "OpenAiTunnel.configured(app)",
    "OpenAiTunnel.running()",
    "BuddyNetworkDiagnostics.inspect(app)",
    "getRunningAppProcesses()",
    "MediaStore.Downloads.EXTERNAL_CONTENT_URI",
    'Environment.DIRECTORY_DOWNLOADS + "/Buddy"',
    "application/json",
    "buddy-diagnostics-v1",
    "Source areas to inspect",
    "Confirmed failures:",
    "Запуск приложения и возврат через Recents",
    "Ввод текста и получение результата во внешнем приложении",
):
    assert required in setup, f"Full diagnostics is missing: {required}"

assert "destroyForcibly" not in setup, "Diagnostics must never kill a process"
assert "service.startAll()" not in setup[setup.index("private void showControlDiagnostics()"):
                                           setup.index("private static void addDiagnostic(")], (
    "Diagnostics must remain read-only"
)
assert "OpenAiTunnel.stop()" not in setup[setup.index("private void showControlDiagnostics()"):
                                         setup.index("private static void addDiagnostic(")], (
    "Diagnostics must not stop services"
)
assert "Prefs.token(app)" in setup and 'append("  \\"token' not in setup, (
    "MCP token may be used for health auth but must not be serialized into the report"
)
assert "LifecycleJournal.recent(c)" in setup_source, "Full diagnostic TXT must include persistent lifecycle history"
assert '"lifecycleHistory"' in setup_source, "Full diagnostic JSON must include persistent lifecycle history"
assert "Cause attribution" in setup_source, "Report must distinguish unknown process-exit causes on API 29"
assert "portOpen" in network and "CONFLICT" in network, (
    "Port diagnostics must detect occupied ports without terminating their owner"
)
print("PASS: Buddy 2.4.25 full diagnostics probes, evidence/source attribution, read-only contract and Download TXT/JSON export")
