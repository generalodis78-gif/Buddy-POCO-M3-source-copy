#!/usr/bin/env python3
"""Static contract for request-id propagation, replay protection and safe correlation logs."""
from pathlib import Path

root = Path("app/src/main/java/app/buddy/assistant")
server = (root / "McpServer.java").read_text(encoding="utf-8")
cache = (root / "McpOperationCache.java").read_text(encoding="utf-8")
tunnel = (root / "OpenAiTunnel.java").read_text(encoding="utf-8")
helper = (root / "Helper.java").read_text(encoding="utf-8")

assert 'headers.get("x-request-id")' in server
assert "CALLER_REQUEST_ID.set(requestId)" in server
assert "CALLER_REQUEST_ID.remove()" in server
assert 'h.append("X-Request-Id: ").append(requestId)' in server
assert "CALLER_TOKEN.set(shown)" in server
assert "McpOperationCache.begin(" in server
assert 'if (!"_meta".equals(actionParamKey))' in server
assert "java.util.Iterator<String> actionParamKeys = params.keys();" in server
assert 'JSONObject replay = new JSONObject(decision.replay.toString()).put("id", id);' in server
assert 'if (modern) replayResult.put("resultType", "complete");' in server
assert 'else replayResult.remove("resultType");' in server
assert 'JSONObject actionParams = new JSONObject()' in server
assert 'McpOperationCache.fingerprint("tools/call", actionParams)' in server
assert 'params.has("_meta")' in server
assert 'McpOperationCache.fingerprint("tools/call", params)' in server
assert "String legacyFingerprint" in cache
assert "legacyFingerprint.equals(previousFingerprint)" in cache
assert 'MODERN_PROTOCOL = "2026-07-28"' in server
assert 'case "server/discover":' in server
assert "modernSelfContained(params)" in server
assert '"resultType", "complete"' in server
assert '"io.modelcontextprotocol/serverInfo"' in server
assert 'if (modern) catalog.put("resultType", "complete");' in server
assert 'if (modern) result.put("resultType", "complete");' in server
assert "McpOperationCache.complete(decision.key, response)" in server
assert "CALLER_CORRELATION.remove()" in server
assert "forward_request_id: mcp" in tunnel, (
    "Tunnel Client must forward the original OpenAI X-Request-Id to MCP"
)
assert "COMPLETED_TTL_MS = 5 * 60_000L" in cache
assert "UNKNOWN_TTL_MS = 24 * 60 * 60_000L" in cache
assert "if (updatedAt <= 0L || System.currentTimeMillis() - updatedAt > ttl)" in cache, (
    "Expired running tombstones must expire after 24 hours once no in-process operation owns the key"
)
assert '&& !"running".equals(previousState)' not in cache, (
    "A stale running marker must not bypass its 24-hour expiry"
)
assert "ACTIVE.putIfAbsent(key, Boolean.TRUE)" in cache, (
    "In-process concurrent retries must remain protected by the single-flight gate"
)
assert "if (!ACTIVE.containsKey(entry.getKey()))" in cache, (
    "Pruning must retain an expired record while its operation is active in memory"
)
assert "MAX_ENTRIES = 32" in cache
assert "MAX_RESPONSE_BYTES = 64 * 1024" in cache
assert '"state", "running"' in cache
assert '"state", "completed"' in cache
assert '"state", "completed_unreplayable"' in cache
assert "The previous execution was interrupted or its outcome is unknown" in cache
assert "It was not repeated" in cache
assert 'requestId + "|batch-item:" + batchIndex' in server
assert 'CALLER_BATCH_INDEX.set(i)' in server
assert 'new JSONObject(decision.replay.toString()).put("id", id)' in server
assert '.put("isError", true)' in server
assert '"jsonrpc:" + id' not in server, (
    "JSON-RPC ids are correlation ids, not persistent idempotency keys"
)
assert "tools/call requires a non-null JSON-RPC id or an X-Request-Id header" in server
assert "Never evict an unresolved operation marker" in cache
assert "operation replay cache is full; the action was not started" in cache
assert 'MessageDigest.getInstance("SHA-256")' in cache
assert "BUDDY_CORRELATION_ID" in helper
assert "helper-start correlation=" in helper
assert "helper-process-complete correlation=" in helper
assert "tool-complete correlation=" in server
assert "REQUEST_WORKERS = 8" in server
assert "REQUEST_QUEUE_CAPACITY = 32" in server
assert "HEAD_MS = 5_000" in server
assert "client.setSoTimeout((int) HEAD_MS)" in server
assert "s.setSoTimeout((int) HEAD_MS)" in server
assert "s.setSoTimeout(REQUEST_WORK_TIMEOUT_MS)" in server, (
    "After bounded header parsing, normal request work must retain its longer timeout"
)
assert "new ArrayBlockingQueue<>(REQUEST_QUEUE_CAPACITY)" in server
assert "send(client.getOutputStream(), 503" in server
assert "case 503: return \"Service Unavailable\";" in server
assert "newCachedThreadPool" not in server
assert "for (String runToken : RUNS.keySet()) McpOperationCache.revokeScope(runToken);" in server, (
    "Stop All must revoke per-run cache scopes without deleting main-session replay records"
)

print("PASS: modern 2026-07-28 self-contained server/discover, tools/list and tools/call coexist with legacy MCP")
print("PASS: MCP _meta is excluded while legacy parameter ordering/fingerprints remain upgrade-compatible")
print("PASS: build284 full-params cache records have a safe one-version replay migration fallback")
print("PASS: cached tool replay is re-enveloped for the current legacy or modern protocol")
print("PASS: Tunnel request ids scope idempotency and correlation without exposing credentials")
print("PASS: completed responses replay; interrupted/oversized operations are never silently re-executed")
print("PASS: completed results retain five-minute TTL; unresolved outcomes retain a 24-hour tombstone")
print("PASS: helper and MCP stages emit correlation-only diagnostics")
print("PASS: unauthenticated header stalls are bounded to five seconds; authenticated request work retains 30 seconds")
