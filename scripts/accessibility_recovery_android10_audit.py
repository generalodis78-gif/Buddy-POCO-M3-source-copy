#!/usr/bin/env python3
"""Static contract for bounded Android 10 Accessibility recovery."""
from pathlib import Path

source = Path("app/src/main/java/app/buddy/assistant/BuddyService.java").read_text(encoding="utf-8")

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
assert "Accessibility unbound by Android" in source, "User/service unbind must be logged"
assert "Accessibility service onDestroy" in source, "Service destruction must be logged"
assert "Accessibility recovery not performed:" in source, "Recovery refusal reason must be logged"
assert "String startError = Background.start(c, false);" in source, (
    "Recovery must start the already-authorized Shizuku helper when it is absent"
)
assert "r = Background.execIfRunning(c, cmd, 10);" in source, (
    "Recovery must retry the settings write after the Shizuku helper starts"
)
assert "helperRetryAfter = now + RESTORE_EVERY_MS;" in source, (
    "Helper startup retries must remain rate-limited"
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
assert "ACCESS_WATCHDOG_MS = 60_000L" in Path("app/src/main/java/app/buddy/assistant/BuddyApp.java").read_text(encoding="utf-8"), (
    "Application watchdog must recheck the Accessibility binding periodically"
)
assert "BuddyService.get() == null" in Path("app/src/main/java/app/buddy/assistant/BuddyApp.java").read_text(encoding="utf-8"), (
    "Watchdog must only recover when no live Accessibility instance exists"
)

print("PASS: Android 10 recovery is opt-in, bounded, preserves other services, and records Accessibility lifecycle")
