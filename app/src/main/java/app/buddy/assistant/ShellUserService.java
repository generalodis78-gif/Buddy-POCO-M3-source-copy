package app.buddy.assistant;

import android.os.Binder;
import android.os.IBinder;
import android.os.Parcel;
import android.os.RemoteException;
import android.util.Log;

/**
 * Shizuku UserService entry point. This Binder runs in a separate app_process with shell UID.
 * The Buddy app sends the helper's runtime credentials over Binder after Shizuku connects;
 * credentials are never placed in the service tag or process name.
 */
public final class ShellUserService extends Binder {
    private static final String DESCRIPTOR = "app.buddy.assistant.IShellUserService";
    private static final int TRANSACTION_START = IBinder.FIRST_CALL_TRANSACTION;
    private static final int TRANSACTION_DESTROY = 16777115;
    private static final Object LOCK = new Object();
    private static boolean started;
    private static final String TAG = "BuddyShizuku";

    public ShellUserService() {
        attachInterface(null, DESCRIPTOR);
    }

    @Override
    protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) throws RemoteException {
        if (code == TRANSACTION_START) {
            data.enforceInterface(DESCRIPTOR);
            int port = data.readInt();
            String helperToken = data.readString();
            String mcpToken = data.readString();
            if (port < 1024 || port > 65535 || helperToken == null || helperToken.isEmpty()
                    || mcpToken == null || mcpToken.isEmpty()) {
                if (reply != null) reply.writeException(new IllegalArgumentException("Invalid Buddy helper configuration"));
                return true;
            }
            synchronized (LOCK) {
                if (!started) {
                    started = true;
                    Thread worker = new Thread(() -> {
                        try {
                            Shell.main(new String[]{String.valueOf(port), helperToken, mcpToken});
                        } catch (Throwable t) {
                            Log.e(TAG, "BUDDY_SHIZUKU helper failed while starting local listener", t);
                        } finally {
                            synchronized (LOCK) {
                                started = false;
                            }
                        }
                    }, "Buddy-Shell-Helper");
                    worker.setDaemon(false);
                    worker.start();
                }
            }
            if (reply != null) reply.writeNoException();
            return true;
        }
        if (code == TRANSACTION_DESTROY) {
            Log.i(TAG, "BUDDY_SHIZUKU UserService destroyed");
            System.exit(0);
            return true;
        }
        return super.onTransact(code, data, reply, flags);
    }
}
