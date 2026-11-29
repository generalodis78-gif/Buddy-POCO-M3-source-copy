# Buddy Standalone — implementation plan

Target: POCO M3, Android 10 (API 29), arm64-v8a.
Base: `poco-m3-android10`. This work is isolated on `feature/buddy-standalone`; do not modify the baseline branch directly.

## Non-negotiable product requirements

- Buddy is the only user-facing application and owns its Linux environment, MCP endpoint, local processes, tunnels, credentials, diagnostics and controls.
- Termux and any other terminal app are not dependencies. No user-entered shell commands or manual configuration-file edits.
- One Auto Connect flow performs preflight, dependency checks/installations, port checks, service startup, authenticated health checks and persistence of app-owned settings.
- A single service supervisor owns process handles, startup ordering, readiness checks, restart policy, shutdown and cleanup.
- The Control Center exposes Auto Setup, Start All, Stop All, Test Connection and Diagnostics, with truthful per-service states.
- Preserve the existing Android 10/API 29 and arm64 build constraints.

## Findings from the current source

- `Linux.java` already installs a checksum-verified Alpine aarch64 rootfs under Buddy's private files directory and launches it through the APK's bundled proot native libraries.
- `McpServer.java` already implements a loopback MCP endpoint on port 8765 with bearer-token authentication.
- `McpServers.java` proxies configured upstream MCP servers through Buddy.
- `BuddyService.java` currently creates and starts the MCP server itself. Its orderly `onDestroy()` already calls stop methods for RemoteSession, SshServer, CodexRemote and MCP, but startup is still distributed across delayed callbacks and each subsystem owns its own process/retry state.
- `McpServer.start()` creates separate accept and tailnet threads plus a cached worker pool; `stop()` closes listening sockets and shuts down the pool. The supervisor migration must also ensure accepted client sockets are closed and shutdown is idempotent.
- `BuddyService.onServiceConnected()` schedules RemoteSession, SSH and CodexRemote startup independently after four seconds. The Auto Connect coordinator must replace this scattered startup path rather than add another competing one.
- `SshServer.java` launches OpenSSH inside Alpine on port 8767, but its class documentation and key-enrollment UX explicitly require a Termux command. It is not compliant with the standalone requirement as-is.
- `RemoteSession.java` launches a Claude Remote Control session inside Alpine and maintains a process handle/restart loop.
- Some existing code intentionally persists run tokens for up to 24 hours so an agent can outlive a Buddy process restart. That behavior conflicts with a strict "stop all means stop all" policy and must be reconciled before the supervisor is considered complete. Stop All must revoke these tokens and terminate the corresponding run helpers; normal process recreation must not silently resurrect them.
- The current app also has scheduled work and Android-bound services. These must be distinguished from the local MCP/tunnel infrastructure; no independent server daemon may be left running.

## Android lifecycle constraints (must be reflected in implementation and tests)

- Android does not provide an uninstall callback. Buddy cannot run cleanup code after the package has been removed.
- Therefore, all child processes must remain under Buddy's UID/process lifecycle; do not delegate long-lived work to another package, shell app, external daemon, or independently installed service.
- On orderly Stop All / service shutdown, close sockets, stop child processes (including descendants), cancel restart callbacks and remove temporary runtime files.
- On force-stop, crash, process death, upgrade and uninstall, Android's package/UID lifecycle is the final containment boundary. Tests must verify no Buddy-owned process or listening socket survives.
- Do not claim that arbitrary files outside Buddy's sandbox can be removed after uninstall. Keep generated configuration and runtime state in app-private storage; Android removes that sandbox with the package.
- Keep user-authorized persistent settings separate from ephemeral process state. A fresh install must never depend on an old PID, port lease, process, or tunnel.

## Implementation sequence

1. **Auto Connect foundation** — define explicit setup states/results and a serialized coordinator. Preflight Android version/ABI, private storage, bundled proot, Alpine integrity, network/DNS, MCP prerequisites and port availability. No destructive port killing: only terminate a process that can be positively identified as Buddy-owned.
2. **Service supervisor** — register every Buddy-owned process through one lifecycle owner; prevent duplicate starts; drain/close stdin/stdout/stderr; terminate descendants; cancel retry callbacks; expose readiness and failure reasons. Migrate MCP, SSH (if retained), remote session and tunnel processes incrementally.
3. **Standalone SSH decision** — remove Termux command generation and Termux-specific instructions. If SSH is not required for Buddy's own features, keep it disabled by default or remove it. If retained, provide an in-app key import/enrollment flow and bind only to the intended interface.
4. **Tunnel manager** — implement only tunnels required by supported Buddy integrations. Keep credentials in Android app-private protected storage; never expose tokens in Linux command-line arguments or logs.
5. **Control Center** — add a dedicated screen with Auto Setup, Start All, Stop All, Test Connection and Diagnostics, plus real service health indicators.
6. **Clean install verification** — automate JVM/unit and instrumentation checks where possible; run GitHub Actions build and artifact checks; perform device tests on POCO M3 / Android 10 for first install, repeated setup, occupied ports, network loss, Stop All, force-stop, uninstall and reinstall.

## Acceptance tests

- Repeated Auto Setup is idempotent and does not create duplicate processes or overwrite user credentials.
- Port conflicts are reported with the owning process when knowable; Buddy never kills an unrelated app's process.
- MCP health check validates loopback reachability, protocol response and bearer-token rejection for invalid credentials.
- Stop All makes every Buddy-managed service report OFF, closes listening sockets and prevents automatic restart.
- Process death/force-stop does not leave a child process or listener alive.
- Reinstall starts from app-private clean state and can run Auto Setup without stale runtime state.
- CI builds APKs with minSdk 29, targetSdk as configured, and arm64-v8a native libraries; APK signature verification passes.

## Current status

Planning and source audit only. No application behavior has been changed yet. A green APK build alone is not evidence that the standalone acceptance tests pass.
