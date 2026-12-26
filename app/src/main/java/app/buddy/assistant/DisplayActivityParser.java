package app.buddy.assistant;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Extracts the resumed package for one display from ActivityManager's activity dump.
 * It deliberately reads only the ResumedActivity line inside the requested Display section.
 */
public final class DisplayActivityParser {
    private static final Pattern DISPLAY_HEADER =
            Pattern.compile("(?m)^\\s*Display\\s+#(\\d+)\\b[^\\r\\n]*");
    private static final Pattern RESUMED_LINE =
            Pattern.compile("(?m)^\\s*ResumedActivity:\\s*([^\\r\\n]*)");
    private static final Pattern COMPONENT =
            Pattern.compile("\\b([A-Za-z0-9_][A-Za-z0-9_.]*)/([A-Za-z0-9_.$]+)");

    private DisplayActivityParser() {
    }

    /** Returns the package resumed on displayId, or null when it cannot be proven. */
    public static String resumedPackage(String dump, int displayId) {
        if (dump == null || dump.isEmpty() || displayId < 0) return null;

        Matcher display = DISPLAY_HEADER.matcher(dump);
        while (display.find()) {
            if (Integer.parseInt(display.group(1)) != displayId) continue;

            int sectionStart = display.end();
            int sectionEnd = dump.length();
            Matcher nextDisplay = DISPLAY_HEADER.matcher(dump);
            if (nextDisplay.find(sectionStart)) sectionEnd = nextDisplay.start();
            String section = dump.substring(sectionStart, sectionEnd);

            Matcher resumed = RESUMED_LINE.matcher(section);
            String found = null;
            while (resumed.find()) {
                Matcher component = COMPONENT.matcher(resumed.group(1));
                if (component.find()) found = component.group(1);
            }
            return found;
        }
        return null;
    }
}
