package app.buddy.assistant;

import android.app.ActivityManager;
import android.app.Application;
import android.content.Context;
import android.os.Build;
import android.os.Process;
import android.os.SystemClock;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.List;

/**
 * Small, bounded lifecycle journal kept in app-private files (not the cache).
 * Entries contain only lifecycle labels and process metadata, never user content or credentials.
 */
final class LifecycleJournal {
    private static final Object LOCK = new Object();
    private static final String DIR = "diagnostics";
    private static final String FILE = "lifecycle.jsonl";
    private static final int MAX_BYTES = 96 * 1024;
    private static final int MAX_LINES = 60;
    private static final int MAX_REPORT_CHARS = 16 * 1024;

    private LifecycleJournal() { }

    static void processStarted(Context context) {
        if (context == null) return;
        int pid = Process.myPid();
        android.content.SharedPreferences prefs = context.getSharedPreferences("lifecycle_journal", Context.MODE_PRIVATE);
        int previousPid = prefs.getInt("active_pid", 0);
        long previousStart = prefs.getLong("active_since", 0L);
        if (previousPid > 0 && previousPid != pid) {
            String reason = lastExitReason(context);
            record(context, "process.previous_missing", "previousPid=" + previousPid
                    + "; previousStart=" + previousStart + "; exitReason=" + reason);
        }
        prefs.edit().putInt("active_pid", pid).putLong("active_since", System.currentTimeMillis()).commit();
        record(context, "process.started", "pid=" + pid + "; process=" + processName(context));
    }

    static void record(Context context, String event, String detail) {
        if (context == null || event == null) return;
        synchronized (LOCK) {
            try {
                File dir = new File(context.getFilesDir(), DIR);
                if (!dir.exists() && !dir.mkdirs()) return;
                File file = new File(dir, FILE);
                rotateIfNeeded(file);
                JSONObject item = new JSONObject();
                item.put("time", System.currentTimeMillis());
                item.put("uptime", SystemClock.elapsedRealtime());
                item.put("pid", Process.myPid());
                item.put("process", processName(context));
                item.put("event", safe(event, 80));
                item.put("detail", safe(detail, 240));
                byte[] line = (item.toString() + "\n").getBytes(StandardCharsets.UTF_8);
                try (FileOutputStream out = new FileOutputStream(file, true)) {
                    out.write(line);
                    out.getFD().sync();
                }
            } catch (Throwable ignored) {
                // Diagnostics must never interfere with Accessibility, MCP or recovery.
            }
        }
    }

    static String recent(Context context) {
        if (context == null) return "Lifecycle journal unavailable.";
        synchronized (LOCK) {
            try {
                File dir = new File(context.getFilesDir(), DIR);
                File old = new File(dir, FILE + ".1");
                File current = new File(dir, FILE);
                ArrayDeque<String> lines = new ArrayDeque<>();
                int chars = 0;
                File[] files = {old, current};
                for (File file : files) {
                    if (!file.isFile()) continue;
                    try (BufferedReader in = new BufferedReader(new InputStreamReader(
                            new FileInputStream(file), StandardCharsets.UTF_8))) {
                        for (String line; (line = in.readLine()) != null;) {
                            if (line.isEmpty()) continue;
                            lines.addLast(line);
                            chars += line.length() + 1;
                            while (lines.size() > MAX_LINES || chars > MAX_REPORT_CHARS) {
                                String removed = lines.removeFirst();
                                chars -= removed.length() + 1;
                            }
                        }
                    }
                }
                if (lines.isEmpty()) return "No lifecycle events recorded yet.";
                StringBuilder out = new StringBuilder();
                for (String line : lines) out.append(line).append('\n');
                return out.toString();
            } catch (Throwable ignored) {
                return "Lifecycle journal could not be read.";
            }
        }
    }

    private static void rotateIfNeeded(File file) {
        if (!file.isFile() || file.length() < MAX_BYTES) return;
        File old = new File(file.getParentFile(), FILE + ".1");
        if (old.exists()) old.delete();
        if (!file.renameTo(old)) {
            try (FileOutputStream ignored = new FileOutputStream(file, false)) {
                // Keep the journal bounded even if rename is unavailable.
            } catch (Exception ignored) { }
        }
    }

    private static String processName(Context context) {
        try {
            return Build.VERSION.SDK_INT >= 28 ? Application.getProcessName() : context.getPackageName();
        } catch (Throwable ignored) {
            return context.getPackageName();
        }
    }

    private static String lastExitReason(Context context) {
        if (Build.VERSION.SDK_INT < 30) return "unavailable-api29";
        try {
            ActivityManager manager = context.getSystemService(ActivityManager.class);
            List<android.app.ApplicationExitInfo> exits =
                    manager.getHistoricalProcessExitReasons(context.getPackageName(), 0, 1);
            if (exits == null || exits.isEmpty()) return "not-reported";
            int reason = exits.get(0).getReason();
            switch (reason) {
                case 2: return "exit-self";
                case 3: return "signal";
                case 4: return "low-memory";
                case 5: return "crash";
                case 6: return "native-crash";
                case 7: return "anr";
                case 8: return "initialization-failure";
                case 9: return "permission-change";
                case 10: return "user-requested";
                case 11: return "user-stopped";
                case 12: return "dependency-died";
                case 13: return "other";
                case 14: return "freezer";
                case 15: return "package-state-change";
                case 16: return "package-updated";
                case 17: return "user-stopped";
                case 18: return "background-task";
                default: return "reason-" + reason;
            }
        } catch (Throwable ignored) {
            return "unavailable";
        }
    }

    private static String safe(String value, int max) {
        if (value == null) return "";
        String clean = value.replace('\n', ' ').replace('\r', ' ').replace('\t', ' ');
        return clean.length() > max ? clean.substring(0, max) : clean;
    }
}
