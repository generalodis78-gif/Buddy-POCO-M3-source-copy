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

    BuddyRuntime(BuddyService service, Handler main) {
        this.service = service;
        this.main = main;
        this.startRemoteSession = () -> RemoteSession.ensure(this.service);
        this.startCodexRemote = () -> CodexRemote.ensure(this.service);
    }

    /** Start MCP immediately and defer heavier Linux services until Buddy has initialized. */
    synchronized void start() {
        if (started || stopped) return;
        started = true;

        mcp = new McpServer(Prefs.token(service), service);
        mcp.start();

        main.postDelayed(startRemoteSession, 4000);
        main.postDelayed(startCodexRemote, 4000);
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

    /** Idempotent orderly shutdown. Delayed starts are cancelled before child services are stopped. */
    synchronized void stop() {
        if (stopped) return;
        stopped = true;

        main.removeCallbacks(startRemoteSession);
        main.removeCallbacks(startCodexRemote);

        Background.stopHelper(service);
        MicServer.stop();
        OnPhone.stopLater();
        RemoteSession.stop();
        CodexRemote.stop();
        McpServer.revokeAllRuns();

        if (mcp != null) {
            mcp.stop();
            mcp = null;
        }
    }
}
