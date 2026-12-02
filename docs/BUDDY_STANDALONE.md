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

1. **Auto Setup foundation** — partially implemented: the Control Center installs and verifies the Alpine rootfs, then starts the supervised runtime. Preflight checks for storage, ABI, DNS, dependencies and all optional integrations remain to be completed.
2. **Service supervisor** — BuddyRuntime owns MCP, remote session, Codex Remote, microphone, on-device model shutdown and the background helper. MCP and microphone client sockets are tracked and closed; Claude/Codex retry callbacks use generation tokens so they cannot restart after Stop All. Further process-descendant and race testing remains required.
3. **Standalone SSH decision** — completed for this branch: removed the Termux-only SSH server, its UI, saved preference and unauthenticated /ssh-key route. Legacy port 8767 is expected to remain closed.
4. **Tunnel manager** — Tailscale MCP binding is present on its own interface; a complete tunnel health/recovery manager and credential lifecycle are still pending.
5. **Control Center** — initial screen added with Auto Setup, Start All, Stop All, Check Connection and Diagnostics. It reports real listener reachability and conflicts; it does not kill foreign processes.
6. **Clean install verification** — GitHub Actions now runs helper tests, a static port/bridge audit, APK metadata/signature checks and an Android 10 emulator smoke test. POCO M3 physical-device testing is still required.

## Acceptance tests

- Repeated Auto Setup is idempotent and does not create duplicate processes or overwrite user credentials.
- Port conflicts are reported with the owning process when knowable; Buddy never kills an unrelated app's process.
- MCP health check validates loopback reachability, protocol response and bearer-token rejection for invalid credentials.
- Stop All makes every Buddy-managed service report OFF, closes listening sockets and prevents automatic restart.
- Process death/force-stop does not leave a child process or listener alive.
- Reinstall starts from app-private clean state and can run Auto Setup without stale runtime state.
- CI builds APKs with minSdk 29, targetSdk as configured, and arm64-v8a native libraries; APK signature verification passes.

## Network listener inventory

| Port | Owner / purpose | Expected lifecycle |
|---:|---|---|
| 8765 | MCP loopback listener and Tailscale listener | Same MCP service/port on two distinct IP addresses; not a duplicate bind |
| 8766 | Microphone bridge | Only while the microphone terminal feature is active |
| 8771 | Background display helper (Android shell UID) | Started only for background mode; authenticated heartbeat to Buddy MCP; explicit shutdown sends quit; watchdog exits after Buddy disappears |
| 8772 | On-device model engine | Only while the local model is running |
| 5138 | Temporary in-app ADB server | Used during helper launch and followed by adb kill-server |
| 8767 | Legacy Termux SSH | Removed; must remain closed |

The background helper is not an app-UID process. Android does not provide an uninstall callback, so the helper now authenticates a heartbeat against this Buddy instance's MCP endpoint and exits after two missed checks (about 10 seconds). The previous behavior that forced global adb_enabled=1 has been removed. A graceful Stop All sends the helper an immediate quit request. Buddy never kills a listener merely because its port is occupied.

## Current status

- Implemented on feature/buddy-standalone: BuddyRuntime lifecycle owner, MCP accepted-client shutdown, explicit run-token revocation, cancellable Claude/Codex retries, microphone and local-model shutdown hooks, background-helper heartbeat/cleanup, removal of the Termux SSH bridge, and the initial Control Center.
- Static CI port/bridge audit passed on an intermediate revision. That audit checks unique declarations for 8765, 8766, 8771 and 8772, verifies the temporary ADB server is killed, and rejects Termux/legacy SSH references.
- An intermediate APK build and Android 10 metadata/signature check passed. Later Control Center and diagnostics changes are awaiting their own build result; that earlier APK is not the latest build and is not being presented as final.
- The emulator job is being adjusted to use an x86_64 Android 10 emulator for Java/UI/MCP smoke testing. The temporary emulator copy omits native libraries only; the production APK remains arm64-v8a. This does not test the native proot/Linux layer or replace a POCO M3 device test.
- A green APK build alone is not evidence that the standalone acceptance tests pass. Do not merge the draft PR or claim POCO hardware validation until those tests are complete.
