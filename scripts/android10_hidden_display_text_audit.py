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
assert "a.optBoolean(\"submit\")" in type_text and 'Background.call(svc, "key\\t" + screenKey() + "\\t66")' in type_text, (
    "Enter must use the authenticated helper only after the read-only diagnostic allowlist passes"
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

scroll = tools.split("private String scroll(JSONObject a)", 1)[1].split("private String swipe(JSONObject a)", 1)[0]
assert "Background.size(svc, screenKey())" in scroll, (
    "Android 10 hidden-display scrolling must use the virtual display's dimensions, not the real phone metrics"
)
assert 'case "size":' in shell and 'return s.w + " " + s.h;' in shell, (
    "The authenticated shell helper must report the actual hidden display dimensions"
)
assert 'call(c, "size\\t" + chat)' in background and "static int[] size(Context c, String chat)" in background, (
    "Background must parse the helper's dimensions for the current chat"
)
screenshot = tools.split("private JSONObject screenshot()", 1)[1].split(
    "private JSONObject screenshotOnce()", 1
)[0]
assert "Build.VERSION.SDK_INT < 30" in screenshot, (
    "API 29 must not call the Android 11 Accessibility screenshot API"
)
assert "Background.physicalFrame(svc)" in screenshot, (
    "API 29 physical-screen reading must use the authorized shell helper"
)
assert "static byte[] physicalFrame(Context c)" in background and '"physical-frame"' in background, (
    "Background must carry physical screenshot bytes over the authenticated helper protocol"
)
assert '"physical-frame".equals(a[0])' in shell and 'new ProcessBuilder("/system/bin/screencap", "-p", image.getAbsolutePath())' in shell, (
    "Shell must capture the physical Android 10 display to a bounded temporary file as shell UID"
)
assert 'waitFor(20, java.util.concurrent.TimeUnit.SECONDS)' in shell and 'image.delete()' in shell, (
    "Physical screenshot capture must be time-bounded and clean up its temporary file"
)
assert 'request(c, "physical-frame", 25_000)' in background, (
    "The authenticated request timeout must exceed the shell screencap deadline"
)
assert 'case "power":' in shell, "The helper must expose the actual power API selected for diagnostics"
assert "Method device = api.getMethod(\"isInteractive\")" in shell, (
    "API 29 must use the device-wide PowerManager.isInteractive() method"
)
assert "legacyInteractive.invoke(power)" in shell and "if (interactive != null)" in shell, (
    "Power checks must fall back safely when per-display methods do not exist"
)
assert "if (Build.VERSION.SDK_INT < 33) return 0;" in shell, (
    "API 29 must not reflect the unavailable display-group metadata"
)
assert "lastMcpSuccess" in shell and "120_000L" in shell, (
    "A transient MCP outage must not terminate the helper after two short probes"
)
print("PASS: Android 10 hidden-display typing and scrolling use the authenticated helper, correct display metrics, Termux-only diagnostics, and allow-listed diagnostic Enter")
