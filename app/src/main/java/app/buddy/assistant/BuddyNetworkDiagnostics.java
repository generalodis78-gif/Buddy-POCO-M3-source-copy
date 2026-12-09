package app.buddy.assistant;

import android.content.Context;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.ArrayList;
import java.util.List;

/**
 * Read-only diagnostics for Buddy's local listeners.
 * A successful TCP connection proves reachability only; it does not identify the process
 * or prove an end-to-end ChatGPT session.
 */
final class BuddyNetworkDiagnostics {
    enum State { ACTIVE, STOPPED }

    static final class PortStatus {
        final int label;
        final int port;
        final State state;
        final String detail;

        PortStatus(int label, int port, State state, String detail) {
            this.label = label;
            this.port = port;
            this.state = state;
            this.detail = detail;
        }
    }

    private BuddyNetworkDiagnostics() {}

    static List<PortStatus> inspect(Context context) {
        int[][] ports = {
                {R.string.control_port_mcp, McpServer.PORT},
                {R.string.control_port_microphone, MicServer.PORT},
                {R.string.control_port_background, Background.PORT},
                {R.string.control_port_model, OnPhone.PORT}
        };
        List<PortStatus> result = new ArrayList<>();
        for (int[] item : ports) {
            boolean reachable = false;
            try (Socket socket = new Socket()) {
                socket.connect(new InetSocketAddress("127.0.0.1", item[1]), 700);
                reachable = socket.isConnected();
            } catch (IOException ignored) {
                // A closed or unavailable listener is a diagnostic result, not an app failure.
            }
            result.add(new PortStatus(item[0], item[1],
                    reachable ? State.ACTIVE : State.STOPPED,
                    context.getString(reachable
                            ? R.string.control_port_reachable
                            : R.string.control_port_unreachable)));
        }
        return result;
    }
}
