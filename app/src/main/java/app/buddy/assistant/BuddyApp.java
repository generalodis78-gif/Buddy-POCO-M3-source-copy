package app.buddy.assistant;

import android.app.Application;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;

import java.util.concurrent.atomic.AtomicBoolean;

/** The app's context, for code with no Context at hand (static helpers) that needs a string in the user's language. */
public class BuddyApp extends Application {
    private static Context ctx;
    private final Handler recoveryHandler = new Handler(Looper.getMainLooper());
    private final AtomicBoolean recoveryRunning = new AtomicBoolean(false);
    private volatile boolean watchdogPreviouslyMissing;
    private static final long ACCESS_STARTUP_GRACE_MS = 15_000L;
    private static final long ACCESS_WATCHDOG_MS = 60_000L;

    /**
     * Application.onCreate runs before Android calls AccessibilityService.onServiceConnected.
     * Do not rewrite the enabled-service list during that normal binding window.
     */
    private final Runnable initialAccessibilityRecovery = () -> {
        if (BuddyService.get() != null) {
            android.util.Log.i("BuddyApp", "Accessibility startup recovery skipped: service connected");
            return;
        }
        recoverAccessibility("startup");
    };

    private final Runnable accessibilityWatchdog = new Runnable() {
        @Override
        public void run() {
            // Accessibility is the owner of the MCP runtime. If Android left Buddy enabled but the service
            // instance disappeared, run the bounded recovery checks without rewriting an already-enabled service list. Never revive it after
            // BuddyService.onUnbind() recorded an explicit user disable.
            if (Prefs.accessWanted(BuddyApp.this) && BuddyService.get() == null) {
                if (!watchdogPreviouslyMissing) {
                    LifecycleJournal.record(BuddyApp.this, "accessibility.watchdog_missing",
                            "service instance absent while recovery intent remains enabled");
                }
                watchdogPreviouslyMissing = true;
                recoverAccessibility("watchdog");
            } else {
                watchdogPreviouslyMissing = false;
            }
            recoveryHandler.postDelayed(this, ACCESS_WATCHDOG_MS);
        }
    };

    private void recoverAccessibility(String source) {
        if (!Prefs.accessWanted(this) || BuddyService.get() != null
                || !recoveryRunning.compareAndSet(false, true)) return;
        new Thread(() -> {
            try {
                LifecycleJournal.record(BuddyApp.this, "accessibility.recovery_check_started", source);
                android.util.Log.i("BuddyApp", "Accessibility recovery check started: " + source);
                boolean changed = BuddyService.restoreAccess(BuddyApp.this);
                LifecycleJournal.record(BuddyApp.this, "accessibility.recovery_check_finished",
                        source + "; settingsUpdated=" + changed);
            } catch (Throwable error) {
                LifecycleJournal.record(BuddyApp.this, "accessibility.recovery_check_error",
                        source + "; errorType=" + error.getClass().getSimpleName());
                android.util.Log.e("BuddyApp", "Accessibility " + source + " recovery failed", error);
            } finally {
                recoveryRunning.set(false);
            }
        }, "buddy-access-" + source).start();
    }

    /** Called after BuddyService has published its live instance. */
    static void accessibilityConnected() {
        Context current = ctx;
        if (current instanceof BuddyApp) {
            BuddyApp app = (BuddyApp) current;
            app.watchdogPreviouslyMissing = false;
            app.recoveryHandler.removeCallbacks(app.initialAccessibilityRecovery);
            android.util.Log.i("BuddyApp", "Accessibility startup recovery cancelled: service connected");
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        ctx = this;
        LifecycleJournal.processStarted(this);
        // Application.onCreate precedes AccessibilityService.onServiceConnected. Give Android
        // time to complete its normal bind before any recovery code can remove/re-add the service.
        recoveryHandler.postDelayed(initialAccessibilityRecovery, ACCESS_STARTUP_GRACE_MS);
        // Keep checking while the app process remains alive. This records a bounded recovery diagnostic if Android
        // leaves Buddy enabled but does not restore its binding; it never overrides an explicit user disable.
        recoveryHandler.postDelayed(accessibilityWatchdog, ACCESS_WATCHDOG_MS);
    }

    static Context context() {
        return ctx;
    }

    /** String resource id in the app's language, formatted with args if there are any. */
    static String str(int id, Object... args) {
        return args.length == 0 ? ctx.getString(id) : ctx.getString(id, args);
    }

    /** Plural resource id for the count n, formatted with args (usually n itself). */
    static String plural(int id, int n, Object... args) {
        return ctx.getResources().getQuantityString(id, n, args);
    }
}
