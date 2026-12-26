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
assert "awaitBackgroundApp(packageName, 12_000L)" in tools, (
    "Background app launch must wait for the target package to become active"
)
assert "Thread.sleep(1500)" in tools, (
    "The legacy physical open-app route must remain untouched in this task"
)
assert "Background.foreground(display)" in tools, (
    "Background app verification must use the foreground package on the target display"
)

print("PASS: unreadable background results are explicitly unverified")
print("PASS: changed and unchanged background screen states are distinguished")
print("PASS: physical-screen route and its existing launch behavior are preserved")
