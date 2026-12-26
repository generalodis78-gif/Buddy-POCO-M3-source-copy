package app.buddy.assistant;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Parses the Android 10 "am stack list" output. A stack is selected only when
 * its display and one of its task package names both match the expected values.
 */
public final class DisplayStackParser {
    private static final Pattern STACK = Pattern.compile(
            "(?m)^Stack id=(\\d+)\\b[^\\r\\n]*\\bdisplayId=(\\d+)\\b[^\\r\\n]*");
    private static final Pattern TASK = Pattern.compile(
            "(?m)^\\s*taskId=(\\d+):\\s+([^\\s]+)");

    private DisplayStackParser() {
    }

    /** Returns the unique stack id for packageName on displayId, or -1 if unproven/ambiguous. */
    public static int stackForPackage(String dump, int displayId, String packageName) {
        if (dump == null || dump.isEmpty() || displayId < 0 || packageName == null || packageName.isEmpty()) return -1;
        Matcher stack = STACK.matcher(dump);
        int found = -1;
        while (stack.find()) {
            int id = Integer.parseInt(stack.group(1));
            int display = Integer.parseInt(stack.group(2));
            int end = dump.length();
            Matcher next = STACK.matcher(dump);
            if (next.find(stack.end())) end = next.start();
            if (display != displayId || !hasPackage(dump.substring(stack.end(), end), packageName)) continue;
            if (found != -1) return -1;
            found = id;
        }
        return found;
    }

    /** True only when the exact stack still contains the expected package on the requested display. */
    public static boolean containsStack(String dump, int stackId, int displayId, String packageName) {
        if (dump == null || dump.isEmpty() || stackId < 0 || displayId < 0
                || packageName == null || packageName.isEmpty()) return false;
        Matcher stack = STACK.matcher(dump);
        while (stack.find()) {
            if (Integer.parseInt(stack.group(1)) != stackId
                    || Integer.parseInt(stack.group(2)) != displayId) continue;
            int end = dump.length();
            Matcher next = STACK.matcher(dump);
            if (next.find(stack.end())) end = next.start();
            return hasPackage(dump.substring(stack.end(), end), packageName);
        }
        return false;
    }

    private static boolean hasPackage(String block, String packageName) {
        Matcher task = TASK.matcher(block);
        while (task.find()) {
            String name = task.group(2);
            if (name.equals(packageName) || name.startsWith(packageName + "/")) return true;
        }
        return false;
    }
}
