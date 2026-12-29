package app.buddy.assistant;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONException;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Short-lived, app-private replay protection for MCP tools/call.
 *
 * The cache stores only a hash of the caller scope and request key. Completed JSON-RPC
 * responses are retained for five minutes and at most 64 KiB each. An interrupted operation
 * remains as an outcome-unknown tombstone for 24 hours so a retry cannot execute it twice.
 */
final class McpOperationCache {
    private static final Object LOCK = new Object();
    private static final long COMPLETED_TTL_MS = 5 * 60_000L;
    private static final long UNKNOWN_TTL_MS = 24 * 60 * 60_000L;
    private static final int MAX_ENTRIES = 32;
    private static final int MAX_RESPONSE_BYTES = 64 * 1024;
    private static final Map<String, Boolean> ACTIVE = new ConcurrentHashMap<>();
    private static SharedPreferences preferences;

    private McpOperationCache() {
    }

    static final class Decision {
        final boolean execute;
        final String key;
        final JSONObject replay;
        final int errorCode;
        final String errorMessage;

        private Decision(boolean execute, String key, JSONObject replay, int errorCode, String errorMessage) {
            this.execute = execute;
            this.key = key;
            this.replay = replay;
            this.errorCode = errorCode;
            this.errorMessage = errorMessage;
        }

        static Decision execute(String key) {
            return new Decision(true, key, null, 0, null);
        }

        static Decision replay(JSONObject response) {
            return new Decision(false, null, response, 0, null);
        }

        static Decision error(int code, String message) {
            return new Decision(false, null, null, code, message);
        }
    }

    static void load(Context context) {
        synchronized (LOCK) {
            preferences = context.getApplicationContext()
                    .getSharedPreferences("mcp_operations", Context.MODE_PRIVATE);
            ACTIVE.clear();
            pruneLocked(preferences);
        }
    }

    static Decision begin(String callerToken, String requestKey, String fingerprint) {
        return begin(callerToken, requestKey, fingerprint, null);
    }

    // legacyFingerprint permits a safe one-version migration from build284's
    // full-params fingerprint when the previous request carried MCP _meta.
    static Decision begin(String callerToken, String requestKey, String fingerprint, String legacyFingerprint) {
        if (callerToken == null || callerToken.isEmpty() || requestKey == null || requestKey.isEmpty()) {
            return Decision.execute(null);
        }
        String scope = sha256(callerToken);
        String key = sha256(scope + "\n" + requestKey);

        // Fast in-memory single-flight gate. A duplicate must not wait for disk I/O or
        // JSON parsing performed by the first request while its durable marker is written.
        if (ACTIVE.putIfAbsent(key, Boolean.TRUE) != null) {
            return Decision.error(-32002,
                    "This operation is already in progress. It was not started again.");
        }

        synchronized (LOCK) {
            SharedPreferences store = preferences;
            if (store == null) {
                ACTIVE.remove(key);
                return Decision.error(-32004, "The operation replay cache is unavailable; the action was not started.");
            }

            String raw = store.getString(key, null);
            if (raw != null) {
                try {
                    JSONObject previous = new JSONObject(raw);
                    long updatedAt = previous.optLong("updated_at", previous.optLong("created_at", 0L));
                    String previousState = previous.optString("state", "");
                    long ttl = "running".equals(previousState) ? UNKNOWN_TTL_MS : COMPLETED_TTL_MS;
                    // ACTIVE.putIfAbsent above is the in-process single-flight gate. If this
                    // invocation reached the persisted record, no execution with this key is active
                    // in this process; a running marker can therefore only be left by an older process.
                    // Expire it after the same 24-hour unknown-outcome window as pruneLocked().
                    if (updatedAt <= 0L || System.currentTimeMillis() - updatedAt > ttl) {
                        store.edit().remove(key).commit();
                    } else {
                        String previousFingerprint = previous.optString("fingerprint", "");
                        if (!fingerprint.equals(previousFingerprint)
                                && (legacyFingerprint == null || !legacyFingerprint.equals(previousFingerprint))) {
                            ACTIVE.remove(key);
                            return Decision.error(-32600,
                                    "This request identifier was already used for a different operation.");
                        }
                        String state = previous.optString("state", "");
                        if ("completed".equals(state)) {
                            String response = previous.optString("response", null);
                            ACTIVE.remove(key);
                            if (response != null) {
                                try {
                                    return Decision.replay(new JSONObject(response));
                                } catch (JSONException malformed) {
                                    return Decision.error(-32001,
                                            "The operation already completed, but its cached result is unavailable. It will not be repeated.");
                                }
                            }
                            return Decision.error(-32001,
                                    "The operation already completed, but its cached result is unavailable. It will not be repeated.");
                        }
                        if ("completed_unreplayable".equals(state)) {
                            ACTIVE.remove(key);
                            return Decision.error(-32001,
                                    "The operation already completed, but its result exceeded the replay-cache limit. It will not be repeated.");
                        }
                        if ("running".equals(state)) {
                            ACTIVE.remove(key);
                            return Decision.error(-32003,
                                    "The previous execution was interrupted or its outcome is unknown. It was not repeated.");
                        }
                    }
                } catch (JSONException malformedRecord) {
                    store.edit().remove(key).commit();
                }
            }

            pruneLocked(store);
            if (store.getAll().size() >= MAX_ENTRIES) {
                ACTIVE.remove(key);
                return Decision.error(-32004,
                        "The operation replay cache is full; the action was not started. Retry after older results expire.");
            }
            long now = System.currentTimeMillis();
            JSONObject record = new JSONObject();
            try {
                record.put("scope", scope)
                        .put("fingerprint", fingerprint)
                        .put("state", "running")
                        .put("created_at", now)
                        .put("updated_at", now);
            } catch (JSONException impossible) {
                ACTIVE.remove(key);
                return Decision.error(-32004, "Could not record the operation safely; the action was not started.");
            }
            if (!store.edit().putString(key, record.toString()).commit()) {
                ACTIVE.remove(key);
                return Decision.error(-32004, "Could not persist the operation safely; the action was not started.");
            }
            return Decision.execute(key);
        }
    }

    static void complete(String key, JSONObject response) {
        if (key == null) return;
        synchronized (LOCK) {
            SharedPreferences store = preferences;
            if (store == null) {
                ACTIVE.remove(key);
                return;
            }
            String raw = store.getString(key, null);
            if (raw == null) {
                ACTIVE.remove(key);
                return;
            }
            try {
                JSONObject record = new JSONObject(raw);
                String encoded = response.toString();
                record.put("updated_at", System.currentTimeMillis());
                if (encoded.getBytes(StandardCharsets.UTF_8).length <= MAX_RESPONSE_BYTES) {
                    record.put("state", "completed").put("response", encoded);
                } else {
                    record.put("state", "completed_unreplayable").remove("response");
                }
                // If this commit fails, the durable "running" marker remains and future retries
                // are rejected as uncertain instead of re-executing the Android action.
                store.edit().putString(key, record.toString()).commit();
            } catch (JSONException ignored) {
                // Keep the durable running marker; this is safer than permitting a duplicate action.
            } finally {
                ACTIVE.remove(key);
                pruneLocked(store);
            }
        }
    }

    static void revokeScope(String callerToken) {
        if (callerToken == null || callerToken.isEmpty()) return;
        String scope = sha256(callerToken);
        synchronized (LOCK) {
            SharedPreferences store = preferences;
            if (store == null) return;
            SharedPreferences.Editor editor = store.edit();
            boolean changed = false;
            for (Map.Entry<String, ?> entry : store.getAll().entrySet()) {
                if (!(entry.getValue() instanceof String)) continue;
                try {
                    JSONObject record = new JSONObject((String) entry.getValue());
                    if (scope.equals(record.optString("scope", ""))) {
                        editor.remove(entry.getKey());
                        ACTIVE.remove(entry.getKey());
                        changed = true;
                    }
                } catch (JSONException malformed) {
                    editor.remove(entry.getKey());
                    changed = true;
                }
            }
            if (changed) editor.commit();
        }
    }

    static void clear() {
        synchronized (LOCK) {
            ACTIVE.clear();
            if (preferences != null) preferences.edit().clear().commit();
        }
    }

    private static void pruneLocked(SharedPreferences store) {
        long now = System.currentTimeMillis();
        ArrayList<CacheEntry> retained = new ArrayList<>();
        SharedPreferences.Editor editor = store.edit();
        boolean changed = false;
        for (Map.Entry<String, ?> entry : store.getAll().entrySet()) {
            if (!(entry.getValue() instanceof String)) {
                editor.remove(entry.getKey());
                changed = true;
                continue;
            }
            try {
                JSONObject record = new JSONObject((String) entry.getValue());
                long updatedAt = record.optLong("updated_at", record.optLong("created_at", 0L));
                boolean running = "running".equals(record.optString("state", ""));
                long ttl = running ? UNKNOWN_TTL_MS : COMPLETED_TTL_MS;
                if (updatedAt <= 0L || now - updatedAt > ttl) {
                    if (!ACTIVE.containsKey(entry.getKey())) {
                        editor.remove(entry.getKey());
                        changed = true;
                    }
                } else {
                    retained.add(new CacheEntry(entry.getKey(), updatedAt, running));
                }
            } catch (JSONException malformed) {
                editor.remove(entry.getKey());
                changed = true;
            }
        }
        if (retained.size() > MAX_ENTRIES) {
            retained.sort((left, right) -> {
                if (left.running != right.running) return left.running ? 1 : -1;
                return Long.compare(left.updatedAt, right.updatedAt);
            });
            int remove = retained.size() - MAX_ENTRIES;
            for (CacheEntry entry : retained) {
                if (remove <= 0) break;
                // Never evict an unresolved operation marker merely to make room for a new action.
                if (entry.running || ACTIVE.containsKey(entry.key)) continue;
                editor.remove(entry.key);
                changed = true;
                remove--;
            }
        }
        if (changed) editor.commit();
    }

    static String hash(String value) {
        return sha256(value == null ? "" : value);
    }

    static String fingerprint(String method, JSONObject params) {
        return sha256(method + "\n" + (params == null ? "{}" : params.toString()));
    }

    private static String sha256(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(digest.length * 2);
            for (byte item : digest) hex.append(String.format(java.util.Locale.US, "%02x", item & 0xff));
            return hex.toString();
        } catch (Exception impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }

    private static final class CacheEntry {
        final String key;
        final long updatedAt;
        final boolean running;

        CacheEntry(String key, long updatedAt, boolean running) {
            this.key = key;
            this.updatedAt = updatedAt;
            this.running = running;
        }
    }
}
