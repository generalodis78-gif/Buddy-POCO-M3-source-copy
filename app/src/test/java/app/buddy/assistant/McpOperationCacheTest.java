package app.buddy.assistant;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONObject;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class McpOperationCacheTest {
    private static final String TOKEN = "mcp-cache-instrumentation-test-token";
    private static final String FINGERPRINT = "fingerprint-v1";

    private Context context;
    private SharedPreferences store;

    @Before
    public void setUp() {
        context = RuntimeEnvironment.getApplication();
        McpOperationCache.load(context);
        McpOperationCache.clear();
        McpOperationCache.load(context);
        store = context.getSharedPreferences("mcp_operations", Context.MODE_PRIVATE);
    }

    @After
    public void tearDown() {
        McpOperationCache.clear();
    }

    @Test
    public void beginExpiresAnOldPersistedRunningTombstoneAndAllowsOneExecution() throws Exception {
        String requestId = "expired-running-with-timestamp";
        String key = cacheKey(TOKEN, requestId);
        long oldTimestamp = System.currentTimeMillis() - 25L * 60L * 60L * 1000L;
        seedRunning(key, oldTimestamp, oldTimestamp);

        McpOperationCache.Decision first = McpOperationCache.begin(TOKEN, requestId, FINGERPRINT);

        assertTrue("An orphaned running marker older than 24 hours must expire", first.execute);
        assertEquals(key, first.key);
        JSONObject fresh = new JSONObject(store.getString(key, null));
        assertEquals("running", fresh.getString("state"));
        assertTrue(fresh.getLong("updated_at") > oldTimestamp);

        JSONObject response = new JSONObject().put("result", "executed-once");
        McpOperationCache.complete(first.key, response);
        McpOperationCache.Decision replay = McpOperationCache.begin(TOKEN, requestId, FINGERPRINT);

        assertFalse("The completed operation must not execute again", replay.execute);
        assertNotNull(replay.replay);
        assertEquals("executed-once", replay.replay.getString("result"));
    }

    @Test
    public void beginExpiresARunningRecordWithoutAnyTimestamp() throws Exception {
        String requestId = "expired-running-without-timestamp";
        String key = cacheKey(TOKEN, requestId);
        seedRunning(key, 0L, 0L);

        McpOperationCache.Decision decision = McpOperationCache.begin(TOKEN, requestId, FINGERPRINT);

        assertTrue("A timestamp-less orphan marker must not block the request forever", decision.execute);
        assertEquals(key, decision.key);
    }

    @Test
    public void activeDuplicateIsRejectedAndCompletedResultIsReplayed() throws Exception {
        String requestId = "active-single-flight";
        McpOperationCache.Decision first = McpOperationCache.begin(TOKEN, requestId, FINGERPRINT);
        assertTrue(first.execute);

        McpOperationCache.Decision concurrentDuplicate =
                McpOperationCache.begin(TOKEN, requestId, FINGERPRINT);
        assertFalse(concurrentDuplicate.execute);
        assertEquals(-32002, concurrentDuplicate.errorCode);

        McpOperationCache.complete(first.key, new JSONObject().put("result", "single-execution"));
        McpOperationCache.Decision retry = McpOperationCache.begin(TOKEN, requestId, FINGERPRINT);

        assertFalse(retry.execute);
        assertNotNull(retry.replay);
        assertEquals("single-execution", retry.replay.getString("result"));
        assertNull(retry.key);
    }

    private void seedRunning(String key, long createdAt, long updatedAt) throws Exception {
        JSONObject record = new JSONObject()
                .put("scope", sha256(TOKEN))
                .put("fingerprint", FINGERPRINT)
                .put("state", "running")
                .put("created_at", createdAt)
                .put("updated_at", updatedAt);
        assertTrue(store.edit().putString(key, record.toString()).commit());
    }

    private static String cacheKey(String token, String requestId) throws Exception {
        return sha256(sha256(token) + "\n" + requestId);
    }

    private static String sha256(String value) throws Exception {
        byte[] digest = MessageDigest.getInstance("SHA-256")
                .digest(value.getBytes(StandardCharsets.UTF_8));
        StringBuilder hex = new StringBuilder(digest.length * 2);
        for (byte item : digest) hex.append(String.format("%02x", item & 0xff));
        return hex.toString();
    }
}
