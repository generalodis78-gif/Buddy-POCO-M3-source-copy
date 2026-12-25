#!/usr/bin/env python3
"""Static contract for Android 10 hidden-display read_screen screenshot fallback."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
tools = (root / "Tools.java").read_text(encoding="utf-8")
mcp = (root / "McpServer.java").read_text(encoding="utf-8")

assert 'case "read_screen": return readScreenResult();' in tools, (
    "read_screen must use the Android 10-aware result path"
)
fallback = tools.split("private JSONObject readScreenResult()", 1)[1].split(
    "private String readScreen()", 1
)[0]
assert "background() && Build.VERSION.SDK_INT < 30" in fallback, (
    "The fallback must be limited to Android 10 hidden/background displays"
)
assert "JSONObject captured = screenshot();" in fallback, (
    "The fallback must reuse the existing screenshot implementation"
)
assert "lastNodes.clear();" in fallback and "lastNodesDisplay = display();" in fallback, (
    "The screenshot fallback must invalidate stale Accessibility element IDs"
)
assert 'captured.optJSONArray("content")' in fallback and 'content.put(imageContent.get(i))' in fallback, (
    "The read_screen result must preserve the screenshot image content"
)
assert "element IDs are unavailable" in fallback and "Use image coordinates" in fallback, (
    "The response must clearly explain coordinate-only interaction"
)
windows = tools.split("private List<AccessibilityWindowInfo> windows()", 1)[1].split(
    "private JSONObject readScreenResult()", 1
)[0]
assert "if (Build.VERSION.SDK_INT < 30) return new ArrayList<>();" in windows, (
    "Do not call getWindowsOnAllDisplays on Android 10"
)
screenshot = tools.split("private JSONObject screenshot()", 1)[1].split(
    "private JSONObject screenshotOnce()", 1
)[0]
assert "Background.frame(svc, screenKey(), 0, 92)" in screenshot, (
    "Hidden-display screenshots must continue using the existing authenticated helper path"
)
assert "getWindowsOnAllDisplays" in tools and "API 30" in tools, (
    "Keep the platform boundary explicit"
)
assert "On Android 10 hidden background displays" in tools, (
    "The read_screen tool description must teach the model about the fallback"
)

print("PASS: Android 10 hidden-display read_screen returns the existing screenshot fallback without API-30 linkage")
