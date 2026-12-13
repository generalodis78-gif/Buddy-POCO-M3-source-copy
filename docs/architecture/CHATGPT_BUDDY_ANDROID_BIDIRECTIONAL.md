# ChatGPT ↔ Buddy ↔ Android: implementation plan

Status: implementation baseline recorded; transport integration not yet enabled.

## Immutable source baseline

- Repository: `generalodis78-gif/Buddy-POCO-M3-source-copy`
- Working branch: `feature/chatgpt-buddy-bidirectional`
- Base branch: `fix/restore-control-center-243`
- Base commit: `98971c3f779bd1e23c2cf2456a590270f809dc54`
- Buddy version at base: `2.4.3`, versionCode `267`
- Android applicationId: `app.buddy.assistant`
- Android minimum SDK: `29` (Android 10)

The source branch is an isolated working branch. Do not move or rewrite the base branch.

## Non-regression boundary

The following existing subsystems are out of scope and must not be changed as part of tunnel/MCP transport work:

- ADB and its dedicated server configuration (including `ANDROID_ADB_SERVER_PORT=5138`)
- Shizuku, `rish`, shell UID 2000 helper and USB/ADB setup
- Accessibility service and screen interaction implementation
- Existing UI, menus, tabs, BUDDY AUTO CONNECT and Buddy Control Center
- Existing MCP tool semantics and approval/safety behavior

No refactor or replacement of these components is permitted. Add transport integration at the boundary around the existing MCP endpoint. If a change appears to require touching a protected subsystem, stop and isolate the dependency before proceeding.

## Required end-to-end data flow

1. ChatGPT sends an MCP JSON-RPC request to the externally reachable Buddy MCP endpoint.
2. The tunnel transport forwards the request to the Android-side Buddy MCP endpoint without rewriting its method, parameters, request ID, authorization or response.
3. Buddy's existing MCP server dispatches the request to the existing tool handler.
4. Android actions execute through the existing Buddy runtime and Accessibility/ADB/Shizuku facilities without changing their implementations.
5. Buddy returns the original MCP result or JSON-RPC error through the same tunnel connection.
6. Connection failures, timeouts, authentication failures and device/runtime availability are surfaced as explicit transport errors; they must not be reported as successful tool execution.
7. Device status/health is exposed separately from command execution and must distinguish transport reachable, MCP authenticated, runtime available and device action completed.

## Historical tunnel configuration supplied in the project discussion

- Tunnel Client version: `0.0.19`
- Tunnel ID: `tunnel_6b02e7e420948191a1829df4a5373d20`
- Profile name: `buddy-myai.yaml`
- Termux profile path: `~/.config/tunnel-client-buddy/buddy-myai.yaml`
- Historical local MCP URL: `http://127.0.0.1:8766/mcp`
- Historical health URL/port: `http://127.0.0.1:39073`
- Android package observed in device diagnostics: `app.buddy.assistant`

Treat these as historical configuration values, not proof that the current branch listens on those ports or that the old tunnel profile is compatible with the current app.

## Verified current source behavior at the selected base

- `McpServer` is an existing Streamable HTTP/JSON MCP server.
- It listens locally on `127.0.0.1:8765` and serves `POST /mcp`.
- It requires Bearer-token authentication.
- A separate Tailscale listener can expose the same MCP server on the phone's tailnet address when enabled and paired.
- The repository already contains `mcp-bridge`, a Node.js stdio-to-HTTP MCP bridge that forwards requests to Buddy's local or Tailscale MCP endpoint.
- The current app MCP endpoint (`8765`) and historical tunnel endpoint (`8766`) differ. Do not change the app port or silently redirect one to the other until the Tunnel Client 0.0.19 profile/protocol has been inspected.

## Transport ownership and conflict prevention

There must be exactly one active owner of the tunnel connection:

- Either the existing Termux Tunnel Client 0.0.19 using the supplied profile, or
- a future in-app/native tunnel transport, only if explicitly implemented and verified.

Do not start both. First inspect the actual profile schema, executable invocation, listener/forwarding direction and health-check behavior. Determine whether the tunnel forwards to port 8765 or requires a compatibility listener on 8766. Preserve the existing MCP listener and authentication boundary.

## Acceptance checks before producing an installable APK

1. Android 10 build succeeds with `minSdk 29`, package `app.buddy.assistant`.
2. Existing ADB/Shizuku/USB code and configuration are unchanged in the diff.
3. Existing MCP local health and authenticated `tools/list` / `tools/call` behavior still work.
4. Through the tunnel, ChatGPT can initialize, list tools, call a harmless read-only tool and receive the matching result.
5. A tool error and a disconnected tunnel are returned as errors, not false successes.
6. Reconnection after tunnel interruption works without restarting or reconfiguring ADB/Shizuku.
7. Device status is distinguishable from tunnel status.
8. No UI, menu, tab or Control Center changes.
9. CI APK metadata and signatures are verified; physical POCO M3 testing remains a separate required gate.

## Immediate next technical gate

Inspect and validate the actual `buddy-myai.yaml` profile and Tunnel Client 0.0.19 behavior against the current app MCP endpoint. The exact tunnel schema and forwarding semantics are not present in the repository source reviewed so far. Until verified, do not add a guessed native tunnel implementation or alter the existing MCP/ADB ports.
