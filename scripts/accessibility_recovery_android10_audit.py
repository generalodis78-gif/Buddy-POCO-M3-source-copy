#!/usr/bin/env python3
"""Static contract for bounded Android 10 Accessibility recovery."""
from pathlib import Path

source = Path("app/src/main/java/app/buddy/assistant/BuddyService.java").read_text(encoding="utf-8")
shell_source = Path("app/src/main/java/app/buddy/assistant/Shell.java").read_text(encoding="utf-8")
app_source = Path("app/src/main/java/app/buddy/assistant/BuddyApp.java").read_text(encoding="utf-8")

assert "if (android.os.Build.VERSION.SDK_INT < 30)" in source, "Android 10 fallback must be explicit"
fallback = source.split("private static boolean stoppedFromOutside(Context c)", 1)[1].split(
    "private static int lastEnd(Context c)", 1
)[0]
assert "return Prefs.accessWanted(c);" in fallback, "API 29 recovery must require the persisted user-enabled marker"
assert "int why = lastEnd(c);" in fallback, "Android 11+ must retain ApplicationExitInfo reason checks"
assert "if (!Prefs.accessWanted(c))" in source, "Recovery must stop after an orderly user disable"
assert "if (!Background.setUp(c))" in source, "Recovery must require the user's Background-mode setup"
assert "RESTORE_EVERY_MS = 3 * 60_000L" in source, "Recovery must remain rate-limited"
assert 'list + ":" + me' in source, "Recovery must preserve other enabled Accessibility services"
assert "Accessibility connected; sdk=" in source, "Connection lifecycle must be logged"
assert "Accessibility interrupted by Android" in source, "Interrupt lifecycle must be logged"
assert "Accessibility unbound; preserving recovery intent" in source, "Unexpected unbind must preserve recovery intent and be logged"
assert "Accessibility disabled in Settings; clearing recovery intent" in source, "Explicit user disable must clear recovery intent and be logged"
assert "Accessibility service onDestroy" in source, "Service destruction must be logged"
assert "Accessibility recovery not performed:" in source, "Recovery refusal reason must be logged"
assert "String startError = Background.start(c, false);" in source, (
    "Recovery must start the already-authorized Shizuku helper when it is absent"
)
assert "r = Background.execIfRunning(c, cmd, 10);" in source, (
    "Recovery must retry the settings write after the Shizuku helper starts"
)
assert "HELPER_RETRY_AFTER_FAILURE_MS = 30_000L" in source, (
    "Failed helper startup must use a short bounded retry interval"
)
assert "if (recovered)" in source and "terminalResult ? RESTORE_EVERY_MS : HELPER_RETRY_AFTER_FAILURE_MS" in source, (
    "Successful recovery clears the retry deadline; terminal helper results retain the old three-minute limit; other failures use short backoff"
)
assert "if (last <= now && now - last < RESTORE_EVERY_MS)" in source, (
    "Successful Accessibility settings writes must retain the persistent three-minute rate limit"
)

enabled_but_unbound = source.split(
    "if (n != null && n.flattenToString().equals(me))", 1
)[1].split("Prefs.setAccessRestoredAt(c, now)", 1)[0]
assert "restoreThroughHelper(c.getApplicationContext())" in enabled_but_unbound, (
    "An enabled-but-unbound service must use the authorized helper recovery path"
)
helper = source.split("private static void restoreThroughHelper(Context c)", 1)[1].split(
    "static boolean accessRestoring()", 1
)[0]
assert "oldifs=$IFS; IFS=:; set -- $l; IFS=$oldifs" in helper, (
    "Recovery must parse the existing service list without discarding other entries"
)
assert "sleep 1" in helper and "enabled_accessibility_services" in helper, (
    "Recovery must remove and re-add Buddy to request a fresh Android Accessibility binding"
)
assert "Prefs.setAccessWanted(c, true)" in helper, (
    "Successful recovery must restore the durable user-enabled marker after onUnbind"
)
assert "ACCESS_STARTUP_GRACE_MS = 15_000L" in app_source, (
    "Initial recovery must wait for Android's normal Accessibility binding window"
)
assert "postDelayed(initialAccessibilityRecovery, ACCESS_STARTUP_GRACE_MS)" in app_source, (
    "Application startup must defer recovery instead of racing onServiceConnected"
)
on_create = app_source.split("public void onCreate()", 1)[1].split("static Context context()", 1)[0]
assert "BuddyService.restoreAccess(this)" not in on_create, (
    "Application.onCreate must not rewrite the enabled-service list before Accessibility binds"
)
assert "recoveryHandler.removeCallbacks(app.initialAccessibilityRecovery)" in app_source, (
    "A successful Accessibility bind must cancel the pending startup recovery"
)
assert "BuddyApp.accessibilityConnected();" in source, (
    "BuddyService must notify the application after publishing its live Accessibility instance"
)
unbind = source.split("public boolean onUnbind(Intent intent)", 1)[1].split("private static final String SECURE", 1)[0]
assert "buddyEnabledInSettings()" in unbind, (
    "An unexpected unbind must be distinguished from an explicit Settings disable"
)
assert "helperRestoring.get()" in unbind and "Boolean.TRUE.equals(enabled)" in unbind, (
    "Recovery intent must survive a transient unbind or a controlled helper rebind"
)
assert "Settings.Secure.ACCESSIBILITY_ENABLED" in source, (
    "An explicit global Accessibility disable must still clear recovery intent"
)
assert "Prefs.setAccessWanted(this, false)" in unbind, (
    "An explicit user disable must still clear the recovery marker"
)
assert "ACCESS_WATCHDOG_MS = 60_000L" in app_source, (
    "Application watchdog must recheck the Accessibility binding periodically"
)
assert "BuddyService.get() == null" in app_source, (
    "Watchdog must only recover when no live Accessibility instance exists"
)

main = shell_source.split("public static void main(String[] a)", 1)[1].split("private static boolean buddyMcpAlive", 1)[0]
assert "awaitBuddyMcp" not in main, "Helper startup must not wait for MCP before opening port 8771"
assert "token.isEmpty()" in main and "mcpToken.isEmpty()" in main, (
    "Helper and MCP owner tokens must both be present before opening the listener"
)
assert 'new ServerSocket(port, 16, InetAddress.getByName("127.0.0.1"))' in main, (
    "The helper listener must remain bound to loopback only"
)
assert "buddyMcpAlive(mcpToken)" in shell_source and "120_000L" in shell_source, (
    "The helper must retain authenticated MCP ownership checks and the 120-second orphan limit"
)
assert "MessageDigest.isEqual" in shell_source, (
    "Every helper request must retain constant-time helper-token authentication"
)

print("PASS: Android 10 cold recovery starts the authenticated loopback helper before MCP, uses short failure backoff, preserves the three-minute successful-write limit and keeps the 120-second owner watchdog")
