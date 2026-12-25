package app.buddy.assistant;

import android.content.Context;
import android.system.Os;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;

/**
 * Owns the official OpenAI Secure MCP Tunnel runtime inside Buddy's existing Alpine/PRoot.
 * Secrets stay in app-private files and are referenced from YAML; they are never put in argv or logs.
 */
final class OpenAiTunnel {
    static final String TUNNEL_ID = "tunnel_6b1e8f3a94748191bcb64b262e90c0ec";
    static final String CLIENT_VERSION = "0.0.23";

    interface Callback {
        void onResult(boolean ready, String message);
    }

    private static volatile Process process;
    private static volatile String state = "Not configured";
    private static volatile String lastError = "";
    private static final Object LOCK = new Object();
    private static long generation;

    private OpenAiTunnel() {}

    static boolean configured(Context context) {
        File key = keyFile(context);
        return key.isFile() && key.length() > 0;
    }

    static boolean running() {
        Process p = process;
        return p != null && p.isAlive();
    }

    static String state(Context context) {
        if (running()) return state;
        return configured(context.getApplicationContext()) ? (lastError.isEmpty() ? "Stopped" : "Error: " + lastError) : "Runtime API key required";
    }

    /** Save the runtime key only in Buddy's private files; never store it in YAML, argv or logs. */
    static void configure(Context context, String runtimeKey) throws IOException {
        String key = runtimeKey == null ? "" : runtimeKey.trim();
        if (key.isEmpty()) throw new IOException("Runtime API key is empty.");
        if (key.length() > 4096 || key.indexOf('\n') >= 0 || key.indexOf('\r') >= 0) {
            throw new IOException("Runtime API key format is invalid.");
        }
        stop();
        File dir = configDir(context);
        if (!dir.exists() && !dir.mkdirs()) throw new IOException("Cannot create private tunnel configuration directory.");
        writePrivate(keyFile(context), key);
        writePrivate(authFile(context), "Bearer " + Prefs.token(context));
        String yaml =
                "config_version: 1\n" +
                "forward_request_id: mcp\n" +
                "control_plane:\n" +
                "  tunnel_id: \"" + TUNNEL_ID + "\"\n" +
                "  api_key: file:/run/buddy-secrets/runtime.key\n" +
                "log:\n" +
                "  level: warn\n" +
                "  format: json\n" +
                "health:\n" +
                "  listen_addr: \"127.0.0.1:0\"\n" +
                "  url_file: /run/buddy-secrets/health-url\n" +
                "mcp:\n" +
                "  server_urls:\n" +
                "    - channel: main\n" +
                "      url: http://127.0.0.1:" + McpServer.PORT + "/mcp\n" +
                "  extra_headers:\n" +
                "    Authorization: file:/run/buddy-secrets/buddy-mcp-auth\n" +
                "  startup_wait_timeout: 60s\n";
        writePrivate(configFile(context), yaml);
        state = "Configured; tunnel will connect automatically";
        lastError = "";
    }

    static void start(Context context, Callback callback) {
        final Context app = context.getApplicationContext();
        final long ticket;
        synchronized (LOCK) {
            if (running()) {
                boolean ready = "Connected and ready".equals(state);
                if (callback != null) callback.onResult(ready,
                        ready ? "OpenAI Tunnel is already ready." : "OpenAI Tunnel is still starting.");
                return;
            }
            if (!configured(app)) {
                if (callback != null) callback.onResult(false, "Add the OpenAI runtime API key in Buddy Control Center first.");
                return;
            }
            ticket = ++generation;
            state = "Starting";
            lastError = "";
        }
        new Thread(() -> startWorker(app, callback, ticket), "buddy-openai-tunnel-start").start();
    }

    private static void startWorker(Context app, Callback callback, long ticket) {
        Process started = null;
        try {
            if (!current(ticket)) return;
            if (!Linux.installed(app)) throw new IOException("Buddy's built-in Linux environment is not installed.");
            installRuntime(app);
            writePrivate(authFile(app), "Bearer " + Prefs.token(app));
            File oldHealth = healthFile(app);
            if (oldHealth.exists() && !oldHealth.delete()) throw new IOException("Cannot clear the previous tunnel health marker.");
            if (!configFile(app).isFile()) throw new IOException("Tunnel configuration is missing.");

            ProcessBuilder builder = Linux.builderWithBind(app, configDir(app), "/run/buddy-secrets",
                    "/root/usr/local/bin/tunnel-client-runtime",
                    "run",
                    "--config", "/run/buddy-secrets/buddy.yaml");
            started = builder.start();
            synchronized (LOCK) {
                if (ticket != generation) {
                    started.destroy();
                    return;
                }
                process = started;
                state = "Connecting to OpenAI";
            }
            // Drain output without persisting it: runtime diagnostics must never leak credentials.
            Process child = started;
            Thread drain = new Thread(() -> {
                try (InputStream in = child.getInputStream()) {
                    byte[] buffer = new byte[4096];
                    while (in.read(buffer) >= 0) { /* discard */ }
                } catch (IOException ignored) {}
            }, "buddy-openai-tunnel-output");
            drain.setDaemon(true);
            drain.start();

            long deadline = System.currentTimeMillis() + 90_000L;
            while (System.currentTimeMillis() < deadline) {
                if (!started.isAlive()) throw new IOException("Tunnel Client exited during startup (exit " + safeExit(started) + ").");
                if (ready()) {
                    synchronized (LOCK) {
                        if (ticket != generation || process != started) return;
                        state = "Connected and ready";
                        lastError = "";
                    }
                    if (callback != null && current(ticket)) callback.onResult(true, "OpenAI Secure MCP Tunnel is ready.");
                    watchExit(started, ticket);
                    return;
                }
                Thread.sleep(1000L);
            }
            throw new IOException("Tunnel Client did not become ready within 90 seconds. Check the tunnel ID, runtime key and network access.");
        } catch (Throwable error) {
            if (started != null) {
                try { started.destroy(); if (!started.waitFor(2, TimeUnit.SECONDS)) started.destroyForcibly(); }
                catch (Exception ignored) { started.destroyForcibly(); }
            }
            String message = safeMessage(error);
            boolean notify;
            synchronized (LOCK) {
                notify = ticket == generation;
                if (notify) {
                    if (process == started) process = null;
                    state = "Error";
                    lastError = message;
                }
            }
            if (callback != null && notify) callback.onResult(false, message);
        }
    }

    private static boolean current(long ticket) {
        synchronized (LOCK) {
            return ticket == generation;
        }
    }

    private static void watchExit(Process child, long ticket) {
        Thread watcher = new Thread(() -> {
            try {
                int code = child.waitFor();
                synchronized (LOCK) {
                    if (ticket == generation && process == child) {
                        process = null;
                        state = "Stopped";
                        lastError = code == 0 ? "" : "Tunnel Client exited (code " + code + ").";
                    }
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }, "buddy-openai-tunnel-watch");
        watcher.setDaemon(true);
        watcher.start();
    }

    static void stop() {
        Process old;
        synchronized (LOCK) {
            generation++;
            old = process;
            process = null;
            state = "Stopped";
            lastError = "";
        }
        if (old != null) {
            old.destroy();
            try { if (!old.waitFor(3, TimeUnit.SECONDS)) old.destroyForcibly(); }
            catch (InterruptedException e) { Thread.currentThread().interrupt(); old.destroyForcibly(); }
        }
    }

    private static boolean ready() {
        HttpURLConnection connection = null;
        try {
            File healthFile = healthFile(BuddyApp.context());
            if (!healthFile.isFile() || healthFile.length() > 2048) return false;
            byte[] bytes;
            try (InputStream in = new java.io.FileInputStream(healthFile)) {
                bytes = new byte[(int) healthFile.length()];
                int offset = 0;
                while (offset < bytes.length) {
                    int n = in.read(bytes, offset, bytes.length - offset);
                    if (n < 0) break;
                    offset += n;
                }
                if (offset != bytes.length) return false;
            }
            String base = new String(bytes, StandardCharsets.UTF_8).trim();
            if (!base.startsWith("http://127.0.0.1:") && !base.startsWith("http://localhost:")) return false;
            String endpoint = (base.endsWith("/") ? base : base + "/") + "readyz";
            connection = (HttpURLConnection) new URL(endpoint).openConnection();
            connection.setConnectTimeout(700);
            connection.setReadTimeout(700);
            connection.setRequestMethod("GET");
            return connection.getResponseCode() == 200;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static void installRuntime(Context context) throws IOException {
        File target = runtimeFile(context);
        if (target.isFile() && target.length() > 1_000_000L) return;
        File parent = target.getParentFile();
        if (!parent.exists() && !parent.mkdirs()) throw new IOException("Cannot create tunnel runtime directory.");
        try (InputStream in = context.getAssets().open("tunnel-client-runtime-linux-arm64");
             FileOutputStream out = new FileOutputStream(target)) {
            byte[] buffer = new byte[64 * 1024];
            int n;
            while ((n = in.read(buffer)) != -1) out.write(buffer, 0, n);
            out.getFD().sync();
        }
        chmodPrivate(target, 0700);
    }

    private static File healthFile(Context c) { return new File(configDir(c), "health-url"); }
    private static File configDir(Context c) {
        return new File(c.getFilesDir(), "openai-tunnel");
    }

    private static File keyFile(Context c) { return new File(configDir(c), "runtime.key"); }
    private static File authFile(Context c) { return new File(configDir(c), "buddy-mcp-auth"); }
    private static File configFile(Context c) { return new File(configDir(c), "buddy.yaml"); }
    private static File runtimeFile(Context c) { return new File(Linux.root(c), "root/usr/local/bin/tunnel-client-runtime"); }

    private static void writePrivate(File file, String value) throws IOException {
        File parent = file.getParentFile();
        if (!parent.exists() && !parent.mkdirs()) throw new IOException("Cannot create private tunnel directory.");
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(value.getBytes(StandardCharsets.UTF_8));
            out.flush();
            out.getFD().sync();
        }
        chmodPrivate(file, 0600);
    }

    private static void chmodPrivate(File file, int mode) throws IOException {
        try {
            Os.chmod(file.getAbsolutePath(), mode);
        } catch (Exception error) {
            throw new IOException("Could not set private tunnel file permissions.", error);
        }
    }

    private static int safeExit(Process p) {
        try { return p.exitValue(); } catch (IllegalThreadStateException ignored) { return -1; }
    }

    private static String safeMessage(Throwable error) {
        String message = error.getMessage();
        if (message == null || message.trim().isEmpty()) return error.getClass().getSimpleName();
        // Never surface process output or values supplied as credentials in UI diagnostics.
        return message.length() > 240 ? message.substring(0, 240) : message;
    }
}
