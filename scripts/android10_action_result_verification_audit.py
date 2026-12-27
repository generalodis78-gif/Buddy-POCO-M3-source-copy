#!/usr/bin/env python3
"""Verify Android action results without changing the physical-screen route."""
from pathlib import Path

tools = Path("app/src/main/java/app/buddy/assistant/Tools.java").read_text(encoding="utf-8")
start = tools.index("private String afterAction(String before, long waitMs)")
end = tools.index("private String press(String button)", start)
method = tools[start:end]

assert "if (background()) {" in method
assert "RESULT UNVERIFIED" in method
assert "SCREEN CHANGED" in method
assert "Do not assume it succeeded" in method
assert "if (before == null || !before.equals(after)) return \"\";" in method, (
    "The existing physical-screen result behavior must remain unchanged"
)
open_app = tools.split("private String openApp(", 1)[1].split(
    "private long installedVersion(", 1
)[0]
assert "awaitBackgroundApp(best, targetDisplay, 12000)" in open_app
assert "Launch was requested but not verified" in open_app
await_app = tools.split("private String awaitBackgroundApp(", 1)[1].split(
    "private String openApp(", 1
)[0]
assert "DisplayActivityParser.resumedPackage(result[1], displayId)" in await_app
assert 'Background.execIfRunning(svc, "dumpsys activity activities", 3)' in await_app
assert "svc.startActivity(launch);" in open_app and "Thread.sleep(1500);" in open_app, (
    "The legacy physical open-app route must remain untouched in this task"
)

print("PASS: unreadable background results are explicitly unverified")
print("PASS: changed and unchanged background screen states are distinguished")
print("PASS: physical-screen route and its existing launch behavior are preserved")
