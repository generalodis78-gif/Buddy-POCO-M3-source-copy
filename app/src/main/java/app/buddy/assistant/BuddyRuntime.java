package app.buddy.assistant;

import android.os.Handler;

/**
 * Owns the lifecycle of Buddy's built-in network and remote-session services.
 *
 * The runtime is one-shot: a stopped instance is never restarted. Android creates a new
 * BuddyService/runtime when accessibility is connected again.
 */
final class BuddyRuntime {
    private final BuddyService service;
    private final Handler main;
    private McpServer mcp;
    private boolean started;
    private boolean stopped;

    private final Runnable startRemoteSession;
    private final Runnable startCodexRemote;
    private final Runnable startOpenAiTunnel;

    BuddyRuntime(BuddyService service, Handler main) {
        this.service = service;
        this.main = main;
        this.startRemoteSession = () -> RemoteSession.ensure(this.service);
        this.startCodexRemote = () -> CodexRemote.ensure(this.service);
        this.startOpenAiTunnel = () -> {
            if (OpenAiTunnel.configured(this.service)) OpenAiTunnel.start(this.service, null);
        };
    }

    /** Start MCP immediately and defer heavier Linux services until Buddy has initialized. */
    synchronized void start() {
        if (started || stopped) return;
        started = true;
        LifecycleJournal.record(service, "runtime.start", "Buddy network runtime starting");

        mcp = new McpServer(Prefs.token(service), service);
        mcp.start();
        LifecycleJournal.record(service, "mcp.start_requested", "local MCP listener startup requested");

        main.postDelayed(startRemoteSession, 4000);
        main.postDelayed(startCodexRemote, 4000);
        // Start the configured OpenAI Secure MCP Tunnel only after Buddy's local MCP listener has had time to bind.
        main.postDelayed(startOpenAiTunnel, 6000);
    }

    boolean mcpLocalListening() {
        return mcp != null && mcp.localListening();
    }

    boolean mcpTailnetListening() {
        return mcp != null && mcp.tailnetListening();
    }

    String mcpLocalError() {
        return mcp == null ? "" : mcp.localError();
    }

    String mcpTailnetError() {
        return mcp == null ? "" : mcp.tailnetError();
    }

    /** Explicit Stop All: stop every managed service and revoke every per-run credential. */
    void stop() {
        stop(true, true);
    }

    /**
     * Accessibility was unexpectedly destroyed while the user's Background mode was enabled.
     * Stop this runtime's MCP-bound services, but preserve per-run credentials and leave the
     * independent shell helper alive during its bounded MCP-owner grace period. A newly bound
     * BuddyService loads the retained credentials before starting its new MCP runtime.
     */
    void stopForAccessibilityRestart() {
        stop(false, false);
    }

    /**
     * Idempotent shutdown. Delayed starts are cancelled before child services are stopped.
     * Credential revocation is deliberately independent of helper shutdown: a transient
     * Accessibility restart must not invalidate a helper that is still inside its grace period.
     */
    private synchronized void stop(boolean stopBackgroundHelper, boolean revokeRuns) {
        if (stopped) return;
        stopped = true;
        LifecycleJournal.record(service, "runtime.stop", "stopBackgroundHelper=" + stopBackgroundHelper + "; revokeRuns=" + revokeRuns);

        main.removeCallbacks(startRemoteSession);
        main.removeCallbacks(startCodexRemote);
        main.removeCallbacks(startOpenAiTunnel);

        OpenAiTunnel.stop();
        if (stopBackgroundHelper) Background.stopHelper(service);
        MicServer.stop();
        OnPhone.stopLater();
        RemoteSession.stop();
        CodexRemote.stop();
        if (revokeRuns) McpServer.revokeAllRuns();

        if (mcp != null) {
            LifecycleJournal.record(service, "mcp.stop", "local MCP listener stop requested");
            mcp.stop();
            mcp = null;
        }
    }
}
