package app.buddy.assistant;

import android.accessibilityservice.AccessibilityService;
import android.graphics.Bitmap;
import android.view.Display;

import java.io.File;
import java.io.FileOutputStream;

/**
 * Android 11+ accessibility screenshot API. Kept in a separate class so Android 10
 * never has to resolve API-30-only callback/result types while loading StepLog.
 */
final class StepLogScreenshot {
    private StepLogScreenshot() {
    }

    static void shoot(BuddyService svc, File out) {
        try {
            java.util.concurrent.CountDownLatch done = new java.util.concurrent.CountDownLatch(1);
            svc.takeScreenshot(Display.DEFAULT_DISPLAY, svc.getMainExecutor(), new AccessibilityService.TakeScreenshotCallback() {
                @Override
                public void onSuccess(AccessibilityService.ScreenshotResult r) {
                    try {
                        Bitmap hw = Bitmap.wrapHardwareBuffer(r.getHardwareBuffer(), r.getColorSpace());
                        r.getHardwareBuffer().close();
                        if (hw != null) {
                            float scale = Math.min(1f, (float) StepLog.SHORT_SIDE / Math.min(hw.getWidth(), hw.getHeight()));
                            Bitmap small = Bitmap.createScaledBitmap(hw.copy(Bitmap.Config.ARGB_8888, false),
                                    Math.round(hw.getWidth() * scale), Math.round(hw.getHeight() * scale), true);
                            try (FileOutputStream o = new FileOutputStream(out)) {
                                small.compress(Bitmap.CompressFormat.JPEG, 60, o);
                            }
                        }
                    } catch (Exception ignored) {
                    }
                    done.countDown();
                }

                @Override
                public void onFailure(int code) {
                    done.countDown();
                }
            });
            done.await(3, java.util.concurrent.TimeUnit.SECONDS);
        } catch (Exception ignored) {
        }
    }
}
