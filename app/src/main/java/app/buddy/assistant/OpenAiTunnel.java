package app.buddy.assistant;

import android.content.Context;
import android.system.Os;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import org.json.JSONObject;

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
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final int MAX_RECOVERY_ATTEMPTS = 8;
    private static final long MAX_RECOVERY_WINDOW_MS = 15 * 60_000L;
    private static final long BASE_RECOVERY_DELAY_MS = 1_000L;
    private static final long MAX_RECOVERY_DELAY_MS = 60_000L;
    private static long generation;
    private static Context appContext;
    private static boolean autoRestartAllowed;
    private static boolean recoveryScheduled;
    private static int recoveryAttempts;
    private static long recoveryStartedAt;
    private static Runnable recoveryTask;

    private OpenAiTunnel() {}

    static boolean configured(Context context) {
        File key = keyFile(context);
        return key.isFile() && key.length() > 0;
    }

    static boolean running() {
        Process p = process;
        return p != null && p.isAlive();
    }

    /** True only after local readiness, external polling, MCP discovery and an accepted response are observed. */
    static boolean verifiedReady() {
        return running() && "Connected and ready".equals(state);
    }

    static String state(Context context) {
        if (running()) return state;
        synchronized (LOCK) {
            if (recoveryScheduled || "Starting".equals(state) || "Recovering Tunnel".equals(state)) {
                return state;
            }
        }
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
        LifecycleJournal.record(app, "tunnel.start_requested", "configured=" + configured(app));
        synchronized (LOCK) {
            appContext = app;
            autoRestartAllowed = true;
            recoveryAttempts = 0;
            recoveryStartedAt = SystemClock.elapsedRealtime();
            cancelRecoveryLocked();
        }
        startInternal(app, callback);
    }

    private static void startInternal(Context app, Callback callback) {
        final long ticket;
        synchronized (LOCK) {
            // A scheduled recovery can race with an explicit Stop. Recheck the
            // user-controlled restart gate inside the same lock as the start transition.
            if (!autoRestartAllowed) {
                if (callback != null) callback.onResult(false, "OpenAI Tunnel start was cancelled.");
                return;
            }
            if (running()) {
                boolean ready = verifiedReady();
                if (callback != null) callback.onResult(ready,
                        ready ? "OpenAI Tunnel is already verified and ready."
                                : "OpenAI Tunnel is running; external MCP delivery is not yet fully verified.");
                return;
            }
            if (!configured(app)) {
                if (callback != null) callback.onResult(false, "Add the OpenAI runtime API key in Buddy Control Center first.");
                return;
            }
            ticket = ++generation;
            state = recoveryAttempts > 0 ? "Recovering Tunnel" : "Starting";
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
                LifecycleJournal.record(app, "tunnel.process_started", "Tunnel Client process started; external delivery not yet verified");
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
                if (localReady()) {
                    synchronized (LOCK) {
                        if (ticket != generation || process != started) return;
                        state = "Local runtime ready; waiting for external MCP verification";
                        lastError = "";
                        LifecycleJournal.record(app, "tunnel.local_ready", "local readiness only; external MCP response delivery not verified");
                    }
                    if (callback != null && current(ticket)) {
                        callback.onResult(false,
                                "Tunnel runtime is locally ready. External MCP connection and response delivery are not yet verified.");
                    }
                    watchExit(started, ticket);
                    watchHealth(started, ticket);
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
            if (notify) scheduleRecovery("Tunnel startup failed: " + message);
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
                LifecycleJournal.record(appContext, "tunnel.process_exit", "exitCode=" + code);
                boolean unexpected = false;
                synchronized (LOCK) {
                    if (ticket == generation && process == child) {
                        process = null;
                        state = "Stopped";
                        lastError = code == 0 ? "Tunnel Client exited unexpectedly."
                                : "Tunnel Client exited (code " + code + ").";
                        unexpected = autoRestartAllowed;
                    }
                }
                if (unexpected) scheduleRecovery(lastError);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }, "buddy-openai-tunnel-watch");
        watcher.setDaemon(true);
        watcher.start();
    }

    private static void scheduleRecovery(String reason) {
        final Context app;
        final long delay;
        synchronized (LOCK) {
            app = appContext;
            if (!autoRestartAllowed || app == null || !configured(app) || running() || recoveryScheduled) return;
            long now = SystemClock.elapsedRealtime();
            if (recoveryStartedAt == 0L) recoveryStartedAt = now;
            if (recoveryAttempts >= MAX_RECOVERY_ATTEMPTS
                    || now - recoveryStartedAt > MAX_RECOVERY_WINDOW_MS) {
                autoRestartAllowed = false;
                state = "Error";
                lastError = "Automatic Tunnel recovery stopped after bounded retries. " + safeReason(reason);
                return;
            }
            delay = Math.min(MAX_RECOVERY_DELAY_MS,
                    BASE_RECOVERY_DELAY_MS << Math.min(recoveryAttempts, 6));
            recoveryAttempts++;
            recoveryScheduled = true;
            LifecycleJournal.record(app, "tunnel.recovery_scheduled", "attempt=" + recoveryAttempts + "; delayMs=" + delay);
            state = "Recovering Tunnel";
            lastError = "Tunnel restart scheduled after an unexpected stop.";
            recoveryTask = () -> {
                synchronized (LOCK) {
                    recoveryScheduled = false;
                    recoveryTask = null;
                    if (!autoRestartAllowed || process != null && process.isAlive()) return;
                }
                startInternal(app, null);
            };
            MAIN.postDelayed(recoveryTask, delay);
        }
    }

    private static String safeReason(String reason) {
        if (reason == null || reason.trim().isEmpty()) return "No additional details.";
        String value = reason.trim();
        return value.length() > 160 ? value.substring(0, 160) : value;
    }

    private static void cancelRecoveryLocked() {
        if (recoveryTask != null) MAIN.removeCallbacks(recoveryTask);
        recoveryTask = null;
        recoveryScheduled = false;
    }

    static void stop() {
        LifecycleJournal.record(appContext, "tunnel.stop_requested", "Tunnel stop requested by runtime or configuration change");
        Process old;
        synchronized (LOCK) {
            autoRestartAllowed = false;
            cancelRecoveryLocked();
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

    /** Local readiness is necessary, but does not prove that OpenAI has polled or received an MCP response. */
    private static boolean localReady() {
        HttpURLConnection connection = null;
        try {
            String endpoint = healthBase() + "/readyz";
            connection = (HttpURLConnection) new URL(endpoint).openConnection();
            connection.setConnectTimeout(1000);
            connection.setReadTimeout(1000);
            connection.setRequestMethod("GET");
            return connection.getResponseCode() == 200;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    /** Poll the Tunnel Client's documented, loopback-only health components without generating MCP traffic. */
    private static void watchHealth(Process child, long ticket) {
        Thread watcher = new Thread(() -> {
            while (current(ticket) && child.isAlive()) {
                String observed = healthState();
                synchronized (LOCK) {
                    if (ticket != generation || process != child) return;
                    if (observed != null) {
                        if (!observed.equals(state)) {
                            LifecycleJournal.record(appContext, "tunnel.health_state_changed", observed);
                        }
                        state = observed;
                        if ("Connected and ready".equals(observed)) {
                            lastError = "";
                            recoveryAttempts = 0;
                            recoveryStartedAt = 0L;
                        }
                    }
                }
                try {
                    Thread.sleep(5000L);
                } catch (InterruptedException stopped) {
                    Thread.currentThread().interrupt();
                    return;
                }
            }
        }, "buddy-openai-tunnel-health");
        watcher.setDaemon(true);
        watcher.start();
    }

    private static String healthState() {
        if (!localReady()) return "Tunnel process running; local runtime is not ready";
        try {
            JSONObject mcp = healthJson("/health/mcp");
            JSONObject control = healthJson("/health/control-plane");
            JSONObject delivery = healthJson("/health/response-delivery");
            if (mcp == null || control == null || delivery == null) {
                return "Local runtime ready; detailed Tunnel health is unavailable";
            }

            String controlStatus = control.optString("status", "");
            String controlState = control.optString("state", "");
            JSONObject controlDetails = control.optJSONObject("details");
            Object lastSuccess = controlDetails == null ? null : controlDetails.opt("last_success");
            boolean pollerActive = "idle".equals(controlState) || "polling".equals(controlState);
            boolean externalPollSucceeded = "ok".equals(controlStatus)
                    && lastSuccess != null && lastSuccess != JSONObject.NULL && pollerActive;
            if (!externalPollSucceeded) {
                if ("stopped".equals(controlState)) {
                    return "OpenAI control-plane poller stopped; Tunnel is not ready";
                }
                if ("backpressured".equals(controlState)) {
                    return "OpenAI control plane is backpressured; waiting for the local queue to drain";
                }
                return "Local runtime ready; waiting for an active OpenAI control-plane poll";
            }

            String mcpStatus = mcp.optString("status", "");
            String mcpState = mcp.optString("state", "");
            JSONObject mcpDetails = mcp.optJSONObject("details");
            String mcpTransport = mcpDetails == null ? "" : mcpDetails.optString("transport", "");
            String mcpEvidence = mcpDetails == null ? "" : mcpDetails.optString("evidence", "");
            JSONObject startupProbe = mcpDetails == null ? null : mcpDetails.optJSONObject("startup_probe");
            boolean httpStartupProbeSucceeded = "http-streamable".equals(mcpTransport)
                    && "unsupported_transport".equals(mcpEvidence)
                    && "unknown".equals(mcpStatus)
                    && "not_observed".equals(mcpState)
                    && startupProbe != null
                    && "succeeded".equals(startupProbe.optString("state", ""));
            boolean sameChildMcpObserved = "ok".equals(mcpStatus)
                    && !mcpState.isEmpty() && !"not_observed".equals(mcpState);
            boolean mcpVerified = sameChildMcpObserved || httpStartupProbeSucceeded;
            if (!mcpVerified) {
                return "OpenAI control plane connected; MCP initialization is not verified";
            }

            String deliveryStatus = delivery.optString("status", "");
            String deliveryState = delivery.optString("state", "");
            JSONObject deliveryDetails = delivery.optJSONObject("details");
            long accepted = deliveryDetails == null ? 0L : deliveryDetails.optLong("accepted", 0L);
            if ("degraded".equals(deliveryStatus) || "failed".equals(deliveryState)) {
                return "MCP initialized; response delivery is degraded";
            }
            if (!"ok".equals(deliveryStatus) || accepted < 1L || !"accepted".equals(deliveryState)) {
                return "OpenAI and MCP connected; waiting for a confirmed response delivery";
            }
            return "Connected and ready";
        } catch (Exception ignored) {
            return "Local runtime ready; detailed Tunnel health could not be read";
        }
    }

    private static JSONObject healthJson(String path) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(healthBase() + path).openConnection();
            connection.setConnectTimeout(1000);
            connection.setReadTimeout(1000);
            connection.setRequestMethod("GET");
            if (connection.getResponseCode() != 200) return null;
            try (InputStream in = connection.getInputStream();
                 java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream()) {
                byte[] buffer = new byte[4096];
                int total = 0, n;
                while ((n = in.read(buffer)) != -1) {
                    total += n;
                    if (total > 64 * 1024) return null;
                    out.write(buffer, 0, n);
                }
                return new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
            }
        } catch (Exception ignored) {
            return null;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static String healthBase() throws IOException {
        File file = healthFile(BuddyApp.context());
        if (!file.isFile() || file.length() > 2048) throw new IOException("Tunnel health URL is unavailable.");
        byte[] bytes;
        try (InputStream in = new java.io.FileInputStream(file)) {
            bytes = new byte[(int) file.length()];
            int offset = 0;
            while (offset < bytes.length) {
                int n = in.read(bytes, offset, bytes.length - offset);
                if (n < 0) throw new IOException("Tunnel health URL is incomplete.");
                offset += n;
            }
        }
        String base = new String(bytes, StandardCharsets.UTF_8).trim();
        if (!base.startsWith("http://127.0.0.1:") && !base.startsWith("http://localhost:")) {
            throw new IOException("Tunnel health URL is not loopback-bound.");
        }
        while (base.endsWith("/")) base = base.substring(0, base.length() - 1);
        return base;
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
