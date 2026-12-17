#!/usr/bin/env python3
"""Static contract for Android 10 hidden-display text input via Buddy's existing helper."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
tools = (root / "Tools.java").read_text(encoding="utf-8")
background = (root / "Background.java").read_text(encoding="utf-8")
shell = (root / "Shell.java").read_text(encoding="utf-8")

type_text = tools.split("private String typeText(JSONObject a)", 1)[1].split(
    "private boolean inWeb", 1
)[0]
assert "Build.VERSION.SDK_INT < 30" in type_text, "Fallback must be limited to Android 10 and earlier"
assert "background()" in type_text, "Fallback must only operate on a hidden background display"
assert 'Background.call(svc, "text\\t" + screenKey()' in type_text, (
    "Fallback must use the authenticated helper protocol for the current chat display"
)
assert "a.optBoolean(\"submit\")" in type_text and "Enter is not automated" in type_text, (
    "Do not bypass the normal submit/send safeguards when no Accessibility field is available"
)
assert "getWindowsOnAllDisplays()" in tools and "if (Build.VERSION.SDK_INT < 30) return new ArrayList<>()" in tools, (
    "Keep the Android 10 Accessibility API limitation explicit"
)
assert 'case "text":' in shell and "KeyCharacterMap.load(KeyCharacterMap.VIRTUAL_KEYBOARD).getEvents" in shell, (
    "The shell helper must inject text as virtual keyboard events"
)
assert "static String call(Context c, String command)" in background, (
    "Text input must use the existing token-authenticated local helper channel"
)
assert "new ServerSocket(port, 16, InetAddress.getByName(\"127.0.0.1\"))" in shell, (
    "The helper must remain loopback-only"
)
assert '"com.termux".equals(lastBackgroundApp)' in type_text, (
    "Fallback must be restricted to the explicitly launched Termux app"
)
assert "safeTermuxDiagnostic(text)" in type_text and "private static boolean safeTermuxDiagnostic" in tools, (
    "Fallback must reject arbitrary commands and accept only read-only diagnostics"
)
assert "Termux" not in background and "Termux" not in shell, (
    "Do not add a runtime dependency on Termux to Buddy's helper"
)
print("PASS: Android 10 hidden-display typing uses the authenticated helper, is restricted to Termux read-only diagnostics, and does not automate Enter")
