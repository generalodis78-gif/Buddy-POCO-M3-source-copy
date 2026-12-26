package app.buddy.assistant;

import android.content.ComponentName;
import android.content.Context;
import android.content.ServiceConnection;
import android.content.pm.PackageManager;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.os.RemoteException;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import rikka.shizuku.Shizuku;

/**
 * Owns the Shizuku lifecycle for Background mode. The helper is started as a UserService,
 * never through Wireless debugging or a shell command line.
 */
final class ShizukuBridge {
    private static final int REQUEST_CODE = 1701;
    private static final String DESCRIPTOR = "app.buddy.assistant.IShellUserService";
    private static final Shizuku.UserServiceArgs ARGS = new Shizuku.UserServiceArgs(
            new ComponentName("app.buddy.assistant", ShellUserService.class.getName()))
            .daemon(false).processNameSuffix("buddy").version(4).tag("buddy-shell-v4");

    private static volatile ServiceConnection connection;
    private static final AtomicBoolean binding = new AtomicBoolean(false);
    private static volatile String lastError = "";
    private static volatile boolean listenersRegistered;

    interface Callback {
        void onResult(String error);
    }

    private ShizukuBridge() {}

    static synchronized void register() {
        if (listenersRegistered) return;
        listenersRegistered = true;
        Shizuku.addBinderReceivedListenerSticky(() -> lastError = "");
        Shizuku.addBinderDeadListener(() -> {
            lastError = "Shizuku connection was lost. Start Shizuku again from the USB-connected ADB host.";
            binding.set(false);
            connection = null;
        });
        Shizuku.addRequestPermissionResultListener((requestCode, result) -> {
            if (requestCode == REQUEST_CODE) {
                lastError = result == PackageManager.PERMISSION_GRANTED
                        ? ""
                        : "Buddy's Shizuku permission was denied. Grant it in Shizuku and try again.";
            }
        });
    }

    static boolean available() {
        try {
            return Shizuku.pingBinder();
        } catch (Throwable ignored) {
            return false;
        }
    }

    static boolean hasPermission() {
        if (!available()) return false;
        try {
            return Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED;
        } catch (Throwable ignored) {
            return false;
        }
    }

    static int serverUid() {
        if (!available()) return -1;
        try {
            return Shizuku.getUid();
        } catch (Throwable ignored) {
            return -1;
        }
    }

    static void requestPermission() {
        register();
        if (!available()) {
            lastError = "Shizuku is not running. Start it through USB ADB from an ADB host first.";
            return;
        }
        try {
            Shizuku.requestPermission(REQUEST_CODE);
        } catch (Throwable t) {
            lastError = String.valueOf(t.getMessage());
        }
    }

    static String lastError() {
        return lastError;
    }

    static void start(Context context, Callback callback) {
        register();
        if (!available()) {
            callback.onResult("Shizuku is not running. Connect the phone to an ADB host by USB/OTG and start Shizuku with ADB.");
            return;
        }
        if (!hasPermission()) {
            callback.onResult("Buddy has not been granted Shizuku permission yet. Tap Allow in Shizuku, then tap Start helper.");
            return;
        }
        int uid = serverUid();
        if (uid != 2000 && uid != 0) {
            callback.onResult("Unsupported Shizuku identity (UID " + uid + "). Start Shizuku in ADB mode; Buddy needs shell UID 2000.");
            return;
        }
        if (!binding.compareAndSet(false, true)) {
            callback.onResult("Buddy's Shizuku helper is already starting. Wait a few seconds and check again.");
            return;
        }
        // A previous helper may have exited after its MCP owner disappeared. Remove its stale
        // UserService before binding a fresh one; otherwise its old Binder connection can linger.
        ServiceConnection previous = connection;
        if (previous != null) {
            try {
                Shizuku.unbindUserService(ARGS, previous, true);
            } catch (Throwable ignored) {
            }
            connection = null;
        }

        final Context app = context.getApplicationContext();
        ServiceConnection conn = new ServiceConnection() {
            @Override public void onServiceConnected(ComponentName name, IBinder binder) {
                try {
                    Parcel data = Parcel.obtain();
                    Parcel reply = Parcel.obtain();
                    try {
                        data.writeInterfaceToken(DESCRIPTOR);
                        data.writeInt(Background.PORT);
                        data.writeString(Prefs.backgroundToken(app));
                        data.writeString(Prefs.token(app));
                        if (!binder.transact(IBinder.FIRST_CALL_TRANSACTION, data, reply, 0)) {
                            throw new RemoteException("Shizuku UserService rejected the start transaction");
                        }
                        reply.readException();
                    } finally {
                        reply.recycle();
                        data.recycle();
                    }
                    new Thread(() -> {
                        String error = "The helper did not open its local listener on port " + Background.PORT
                                + " within 40 seconds.";
                        // Shell waits up to 35 seconds for the MCP listener after Accessibility reconnects.
                        // Do not report a false Shizuku startup failure before that bounded wait can finish.
                        for (int i = 0; i < 80; i++) {
                            if (Background.alive(app)) {
                                Prefs.setBackgroundPaired(app, true);
                                lastError = "";
                                binding.set(false);
                                callback.onResult(null);
                                return;
                            }
                            try { Thread.sleep(500); } catch (InterruptedException e) {
                                Thread.currentThread().interrupt();
                                break;
                            }
                        }
                        lastError = error;
                        binding.set(false);
                        callback.onResult(error);
                    }, "Buddy-Shizuku-health").start();
                } catch (Throwable t) {
                    binding.set(false);
                    lastError = String.valueOf(t.getMessage());
                    callback.onResult(lastError);
                }
            }

            @Override public void onServiceDisconnected(ComponentName name) {
                binding.set(false);
                connection = null;
                lastError = "Buddy's Shizuku UserService disconnected.";
            }
        };
        connection = conn;
        try {
            Shizuku.bindUserService(ARGS, conn);
        } catch (Throwable t) {
            binding.set(false);
            connection = null;
            lastError = String.valueOf(t.getMessage());
            callback.onResult(lastError);
        }
    }

    static void stop(Context context) {
        ServiceConnection conn = connection;
        if (conn == null) return;
        try {
            Shizuku.unbindUserService(ARGS, conn, true);
        } catch (Throwable t) {
            lastError = String.valueOf(t.getMessage());
        } finally {
            connection = null;
            binding.set(false);
        }
    }

    static boolean isStarting() {
        return binding.get();
    }
}
