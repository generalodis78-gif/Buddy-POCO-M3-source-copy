#!/usr/bin/env python3
"""Static safety contract for Buddy Dual Display Control on Android 10."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
tools = (root / "Tools.java").read_text(encoding="utf-8")
background = (root / "Background.java").read_text(encoding="utf-8")
service = (root / "BuddyService.java").read_text(encoding="utf-8")
autopause = (root / "AutoPause.java").read_text(encoding="utf-8")
lite = (root / "Lite.java").read_text(encoding="utf-8")
shell = (root / "Shell.java").read_text(encoding="utf-8")
prefs = (root / "Prefs.java").read_text(encoding="utf-8")
parser = (root / "DisplayStackParser.java").read_text(encoding="utf-8")

# A per-chat explicit route must exist and physical selection must bypass the legacy
# "background enabled => hidden display" automatic route without changing that setting.
assert 'tool("display_control"' in tools
assert 'Prefs.displayMode(svc, screenKey())' in tools
assert '!"physical".equals(selectedMode)' in tools
assert 'if (SCREEN.contains(name) && !userScreen && useBackground)' in tools
assert 'Prefs.setDisplayMode(svc, key, "physical")' in tools
assert 'Prefs.setDisplayMode(svc, key, target)' in tools
assert 'static String displayMode(Context c, String key)' in prefs
assert 'static void setDisplayMode(Context c, String key, String mode)' in prefs
assert "displayHandoffStack" in prefs and "displayHandoffPackage" in prefs
assert "setDisplayHandoff" in background and "clearDisplayHandoff" in background
assert "expectedStackId" in shell and "expectedPackage" in shell
assert "trackPhysicalApp" in background and '"track-physical"' in shell
assert "Background.trackPhysicalApp(svc, screenKey(), best)" in tools
assert '"physical".equals(Prefs.displayMode(this, s.id))' in service
assert 'Background.outsideOnRealScreenWithin(this, 10 * 60_000)' in service
assert '"display_control"' in lite.split("private static final Set<String> CORE", 1)[1].split(";", 1)[0]

# The existing Accessibility route remains the physical implementation:
# default-display windows, Accessibility actions and gestures are not replaced.
assert 'if (d == Display.DEFAULT_DISPLAY) return svc.getWindows();' in tools
assert 'svc.performGlobalAction(action)' in tools
assert 'svc.dispatchGesture(g,' in tools
assert "boolean physicalScreen = SCREEN.contains(name) && !background();" in tools
assert "svc.autoPauser().recentUserTouch(1000)" in tools
assert "boolean recentUserTouch(long windowMs)" in autopause
assert "userTouchAt = SystemClock.uptimeMillis();" in autopause
assert 'AccessibilityNodeInfo.ACTION_SET_TEXT' in tools
assert 'if (background()) {' in tools and 'Background.gesture(svc, screenKey()' in tools

# A task handoff must be verified by package, stack ID and destination display.
assert 'Background.moveToUser(svc, key, packageName)' in tools
assert 'Background.moveToBackground(svc, key)' in tools
assert 'static String moveToUser(Context c, String chat, String packageName)' in background
assert 'static String moveToBackground(BuddyService svc, String chat)' in background
assert 'case "move-to-user":' in shell and 'case "move-to-background":' in shell
assert 'am("display", "move-stack"' in shell
assert 'awaitStack(stackId, 0, packageName)' in shell
assert 'awaitStack(s.movedStackId, s.id, s.movedPackage)' in shell
assert 'DisplayStackParser.stackForPackage' in shell
assert 'DisplayStackParser.containsStack' in shell

# Switching routes must not close the hidden display or turn off the chat's
# existing background-mode preference.
switch = tools.split('private String displayControl(JSONObject a)', 1)[1].split(
    '// ---------------------------------------------------------- background mode', 1
)[0]
assert 'Background.close(' not in switch
assert 'setBackground(' not in switch
assert 'Background.bringToScreen(' not in switch
assert 'Background.bringOutsideToScreen(' not in switch

# The helper protocol version must change so a pre-update helper is restarted.
assert 'static final int VERSION = 16;' in shell
assert 'return -1;' in parser and 'displayId=' in parser
print("PASS: Dual Display Control routing, task handoff, hidden-display preservation and helper protocol contract")
