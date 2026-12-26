import app.buddy.assistant.DisplayStackParser;

public final class DisplayStackParserTest {
    public static void main(String[] args) {
        String dump = "Stack id=1 bounds=[0,0][1080,1920] displayId=0\n"
                + " taskId=10: com.android.launcher/.Launcher\n"
                + "Stack id=42 bounds=[0,0][480,800] displayId=7\n"
                + " taskId=81: com.android.settings/.Settings\n"
                + " taskId=82: com.android.settings/.SubSettings\n"
                + "Stack id=43 bounds=[0,0][480,800] displayId=8\n"
                + " taskId=91: com.example.other/.Main\n";
        check(DisplayStackParser.stackForPackage(dump, 7, "com.android.settings") == 42,
                "finds the exact package stack on the hidden display");
        check(DisplayStackParser.stackForPackage(dump, 0, "com.android.launcher") == 1,
                "finds the physical display stack");
        check(DisplayStackParser.stackForPackage(dump, 8, "com.android.settings") == -1,
                "does not match a package on another display");
        check(DisplayStackParser.stackForPackage(dump, 7, "com.example.other") == -1,
                "does not match another package");
        check(DisplayStackParser.containsStack(dump, 42, 7, "com.android.settings"),
                "verifies the same stack and package on the hidden display");
        check(!DisplayStackParser.containsStack(dump, 42, 0, "com.android.settings"),
                "rejects a stack on the wrong display");
        check(DisplayStackParser.stackForPackage(dump + "Stack id=44 bounds=[0,0][1,1] displayId=7\n"
                + " taskId=92: com.android.settings/.Settings\n", 7, "com.android.settings") == -1,
                "rejects ambiguous duplicate stacks");
        String finalStack = "Stack id=77 bounds=[0,0][480,800] displayId=9\\n"
                + " taskId=101: com.example.final/.Main";
        check(DisplayStackParser.stackForPackage(finalStack, 9, "com.example.final") == 77,
                "reads the final stack through end of dump without trailing newline");
        check(DisplayStackParser.containsStack(finalStack, 77, 9, "com.example.final"),
                "verifies the final stack through end of dump");
        check(DisplayStackParser.stackForPackage(null, 7, "com.android.settings") == -1,
                "rejects missing dump data");
        System.out.println("PASS: Android 10 display stack parser");
    }

    private static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }
}
