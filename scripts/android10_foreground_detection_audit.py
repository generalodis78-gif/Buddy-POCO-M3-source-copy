#!/usr/bin/env python3
"""Static contract for API 29 hidden-display foreground detection."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
tools = (root / "Tools.java").read_text(encoding="utf-8")
parser = (root / "DisplayActivityParser.java").read_text(encoding="utf-8")
background = (root / "Background.java").read_text(encoding="utf-8")

front = tools.split("private synchronized String frontPkg()", 1)[1].split(
    "private boolean ownDisplay()", 1
)[0]
assert "Build.VERSION.SDK_INT >= 30" in front
assert "Background.execIfRunning(svc, \"dumpsys activity activities\", 2)" in front
assert "DisplayActivityParser.resumedPackage" in front
assert "Looper.myLooper() == android.os.Looper.getMainLooper()" in front
assert "BACKGROUND_PACKAGE_CACHE_MS" in front
assert "Background.exec(svc" not in front, "Passive foreground detection must not start the helper"

await_app = tools.split("private String awaitBackgroundApp(", 1)[1].split(
    "private String openApp(", 1
)[0]
assert "DisplayActivityParser.resumedPackage(result[1], displayId)" in await_app
assert "section.contains(pkg)" not in await_app
assert "ResumedActivity:" not in await_app

assert "private static final Pattern DISPLAY_HEADER" in parser
assert "private static final Pattern RESUMED_LINE" in parser
assert "private static final Pattern COMPONENT" in parser
assert "nextDisplay.start()" in parser
assert "return found;" in parser

assert "static String[] execIfRunning(Context c, String command, int seconds)" in background
assert "never starts it" in background
print("PASS: API 29 foreground detection is display-scoped, ResumedActivity-line-only, cached, and helper-start-free")
