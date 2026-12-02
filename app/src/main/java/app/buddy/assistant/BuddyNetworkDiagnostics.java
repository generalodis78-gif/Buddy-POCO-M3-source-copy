package app.buddy.assistant;

import android.content.Context;

import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.ArrayList;
import java.util.List;

/** Read-only inventory of Buddy's listeners. It never kills a process that may belong to another app. */
final class BuddyNetworkDiagnostics {
    enum State { ACTIVE, STOPPED, OFF, ERROR, CONFLICT }

    static final class PortStatus {
        final int label;
        final int port;
        final State state;
        final String detail;

        PortStatus(int label, int port, State state, String detail) {
            this.label = label;
            this.port = port;
            this.state = state;
            this.detail = detail == null ? "" : detail;
        }
    }

    private BuddyNetworkDiagnostics() { }

    private static InetAddress loopback() {
        try { return InetAddress.getByName("127.0.0.1"); }
        catch (IOException ignored) { return InetAddress.getLoopbackAddress(); }
    }

    static List<PortStatus> inspect(Context c) {
        List<PortStatus> out = new ArrayList<>();
        BuddyService service = BuddyService.get();

        boolean mcp = service != null && service.mcpLocalListening();
        out.add(check(c, R.string.control_port_mcp, 8765, mcp, service != null,
                service == null ? "" : service.mcpLocalError(), loopback()));

        InetAddress tailnet = Tailnet.address(c);
        if (tailnet == null) {
            out.add(new PortStatus(R.string.control_port_tailnet, 8765, State.OFF,
                    c.getString(R.string.control_tailnet_unavailable)));
        } else {
            boolean listening = service != null && service.mcpTailnetListening();
            out.add(check(c, R.string.control_port_tailnet, 8765, listening, true,
                    service == null ? "" : service.mcpTailnetError(), tailnet));
        }

        out.add(check(c, R.string.control_port_microphone, 8766, MicServer.listening(), false,
                MicServer.diagnostic(), loopback()));

        boolean backgroundPaired = Prefs.backgroundPaired(c);
        boolean backgroundAlive = backgroundPaired && mcp && Background.alive(c);
        out.add(check(c, R.string.control_port_background, 8771, backgroundAlive, backgroundPaired,
                "", loopback()));

        out.add(check(c, R.string.control_port_model, 8772, OnPhone.listening(), false,
                "", loopback()));

        out.add(check(c, R.string.control_port_adb, 5138, false, false,
                "", loopback()));
        out.add(check(c, R.string.control_port_legacy_ssh, 8767, false, false,
                "", loopback()));
        return out;
    }

    private static PortStatus check(Context c, int label, int port, boolean owned, boolean expected,
                                    String error, InetAddress address) {
        boolean occupied = portOpen(address, port);
        if (owned && occupied) return new PortStatus(label, port, State.ACTIVE, "");
        if (owned) return new PortStatus(label, port, State.ERROR,
                c.getString(R.string.control_port_unreachable));
        if (occupied) return new PortStatus(label, port, State.CONFLICT,
                c.getString(R.string.control_port_foreign));
        if (error != null && !error.trim().isEmpty())
            return new PortStatus(label, port, State.ERROR, error);
        return new PortStatus(label, port, expected ? State.STOPPED : State.OFF, "");
    }

    private static boolean portOpen(InetAddress address, int port) {
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(address, port), 180);
            return true;
        } catch (IOException ignored) {
            return false;
        }
    }
}
