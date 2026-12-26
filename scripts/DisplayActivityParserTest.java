import app.buddy.assistant.DisplayActivityParser;

public final class DisplayActivityParserTest {
    private static void expect(String label, String expected, String actual) {
        if (expected == null ? actual != null : !expected.equals(actual)) {
            throw new AssertionError(label + ": expected " + expected + ", got " + actual);
        }
        System.out.println("PASS: " + label);
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 2 && "--stdin".equals(args[0])) {
            int displayId = Integer.parseInt(args[1]);
            String dump = new String(System.in.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
            String pkg = DisplayActivityParser.resumedPackage(dump, displayId);
            System.out.print(pkg == null ? "UNKNOWN" : pkg);
            return;
        }
        String twoDisplays =
                "Display #0 (activities from top to bottom):\n" +
                "  ResumedActivity: ActivityRecord{11 u0 com.android.launcher/.Launcher t1}\n" +
                "Display #2 (activities from top to bottom):\n" +
                "  ResumedActivity: ActivityRecord{22 u0 com.termux/.app.TermuxActivity t2}\n";
        expect("exact requested display", "com.termux",
                DisplayActivityParser.resumedPackage(twoDisplays, 2));
        expect("does not confuse physical display", "com.android.launcher",
                DisplayActivityParser.resumedPackage(twoDisplays, 0));
        expect("missing display returns unknown", null,
                DisplayActivityParser.resumedPackage(twoDisplays, 7));

        String misleading =
                "Display #2:\n" +
                "  mFocusedApp=ActivityRecord{1 u0 com.termux/.app.TermuxActivity t3}\n" +
                "  ResumedActivity: ActivityRecord{2 u0 com.android.settings/.Settings t4}\n";
        expect("package elsewhere in section is not treated as resumed", "com.android.settings",
                DisplayActivityParser.resumedPackage(misleading, 2));

        String noResumed = "Display #2:\n  mFocusedApp=ActivityRecord{1 u0 com.termux/.Main t1}\n";
        expect("missing ResumedActivity is unknown", null,
                DisplayActivityParser.resumedPackage(noResumed, 2));
        expect("null dump is unknown", null, DisplayActivityParser.resumedPackage(null, 2));
        expect("negative display is unknown", null, DisplayActivityParser.resumedPackage(twoDisplays, -1));

        String similarPackage =
                "Display #3:\n  ResumedActivity: ActivityRecord{3 u0 com.termux.extra/.Main t5}\n";
        expect("package name is extracted exactly", "com.termux.extra",
                DisplayActivityParser.resumedPackage(similarPackage, 3));

        String malformed =
                "Display #4:\n  ResumedActivity: ActivityRecord{broken activity data}\n";
        expect("malformed resumed line is unknown", null,
                DisplayActivityParser.resumedPackage(malformed, 4));
    }
}
