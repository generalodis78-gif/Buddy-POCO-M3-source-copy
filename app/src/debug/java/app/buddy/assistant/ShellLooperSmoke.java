package app.buddy.assistant;

import android.os.Looper;
import android.os.SystemClock;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;

/**
 * CI-only probe for the Shizuku UserService Looper topology.
 * The app_process main thread owns a prepared process main Looper; Shell.main()
 * must then create and use a separate Looper on its worker thread.
 * This class lives in src/debug and is not included in release APKs.
 */
public final class ShellLooperSmoke {
    private ShellLooperSmoke() {
    }

    public static void main(String[] args) {
        String mode = args.length == 4 ? args[3] : "";
        boolean stay = "stay".equals(mode) || "stay-long".equals(mode);
        long stayMs = "stay-long".equals(mode) ? 180_000L : 90_000L;
        System.out.println("BUDDY_SHELL_SMOKE args=" + args.length + " stay=" + stay
                + " stayMs=" + stayMs);
        System.out.flush();
        if (args.length != 3 && !stay) {
            System.err.println("FAIL: expected port, helper token, MCP token and optional stay");
            System.exit(2);
            return;
        }

        final int port;
        try {
            port = Integer.parseInt(args[0]);
            Looper.prepareMainLooper();
        } catch (Throwable error) {
            error.printStackTrace(System.err);
            System.exit(2);
            return;
        }

        Thread helper = new Thread(() -> {
            try {
                Shell.main(new String[]{args[0], args[1], args[2]});
            } catch (Throwable error) {
                System.err.println("FAIL: Shell.main did not start under an existing process main Looper");
                error.printStackTrace(System.err);
                System.exit(3);
            }
        }, "Buddy-Shell-Looper-Smoke");
        helper.start();

        // Keep the process main thread alive while Shell.main() starts on its worker.
        // The readiness probe below is deliberately on this thread: once the listener
        // is ready, the normal smoke test can exit or keep the helper alive for recovery.
        long deadline = SystemClock.elapsedRealtime() + 30_000;
        while (SystemClock.elapsedRealtime() < deadline) {
            try (Socket socket = new Socket()) {
                socket.connect(new InetSocketAddress("127.0.0.1", port), 300);
                System.out.println("PASS: Shell opened port " + port
                        + " while the process main Looper was already prepared");
                System.out.flush();
                if (stay) {
                    System.out.println("BUDDY_SHELL_SMOKE keeping helper alive for " + stayMs + " ms");
                    System.out.flush();
                    // Test-only upper bound; production Shell.main() still enforces the 120-second owner limit.
                    SystemClock.sleep(stayMs);
                }
                System.exit(0);
                return;
            } catch (IOException retry) {
                try {
                    Thread.sleep(100);
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    System.err.println("FAIL: interrupted while waiting for helper listener");
                    System.exit(4);
                    return;
                }
            }
        }

        System.err.println("FAIL: Shell did not open port " + port
                + " under an existing process main Looper");
        System.exit(1);
    }
}
