package app.buddy.assistant;

import android.os.Looper;
import android.os.SystemClock;
import android.os.IBinder;
import java.lang.reflect.Method;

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
        boolean stay = args.length == 4 && "stay".equals(args[3]);
        System.out.println("BUDDY_SHELL_SMOKE args=" + args.length + " stay=" + stay);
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
                    Thread probe = new Thread(() -> powerProbe(), "Buddy-Power-Probe");
                    probe.setDaemon(true);
                    probe.start();
                    System.out.println("BUDDY_SHELL_SMOKE keeping helper alive for 90 seconds");
                    System.out.flush();
                    // Recovery smoke keeps the shell-UID helper alive across Buddy's force-stop.
                    // The test kills this process explicitly; this deadline prevents an orphan.
                    SystemClock.sleep(90_000);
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

    /** Compare the legacy device-wide and display-specific power Binder queries. */
    private static void powerProbe() {
        SystemClock.sleep(2500); // let the host create the hidden display first
        try {
            Class<?> manager = Class.forName("android.os.ServiceManager");
            IBinder binder = (IBinder) manager.getMethod("getService", String.class).invoke(null, "power");
            Class<?> stub = Class.forName("android.os.IPowerManager$Stub");
            Object service = stub.getMethod("asInterface", IBinder.class).invoke(null, binder);
            Method device = service.getClass().getMethod("isInteractive");
            Method display = service.getClass().getMethod("isDisplayInteractive", int.class);
            for (int i = 0; i < 6; i++) {
                Object deviceValue = device.invoke(service);
                Object displayValue = display.invoke(service, 0);
                System.out.println("BUDDY_POWER_PROBE sample=" + i + " isInteractive=" + deviceValue
                        + " isDisplayInteractive(0)=" + displayValue);
                System.out.flush();
                SystemClock.sleep(500);
            }
        } catch (Throwable error) {
            System.err.println("BUDDY_POWER_PROBE failed: " + error);
            error.printStackTrace(System.err);
        }
    }
}
