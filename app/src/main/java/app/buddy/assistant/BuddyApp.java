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
    private static final long ACCESS_WATCHDOG_MS = 60_000L;

    private final Runnable accessibilityWatchdog = new Runnable() {
        @Override
        public void run() {
            // Accessibility is the owner of the MCP runtime. If Android left Buddy enabled but the service
            // instance disappeared, run the bounded recovery checks without rewriting an already-enabled service list. Never revive it after
            // BuddyService.onUnbind() recorded an explicit user disable.
            if (Prefs.accessWanted(BuddyApp.this) && BuddyService.get() == null
                    && recoveryRunning.compareAndSet(false, true)) {
                new Thread(() -> {
                    try {
                        BuddyService.restoreAccess(BuddyApp.this);
                    } catch (Throwable error) {
                        android.util.Log.e("BuddyApp", "Accessibility watchdog recovery failed", error);
                    } finally {
                        recoveryRunning.set(false);
                    }
                }, "buddy-access-watchdog").start();
            }
            recoveryHandler.postDelayed(this, ACCESS_WATCHDOG_MS);
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        ctx = this;
        // Buddy starts (opened, or woken by the phone after a restart or an update): its accessibility service, if
        // Android dropped it and Buddy may put it back.
        BuddyService.restoreAccess(this);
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
