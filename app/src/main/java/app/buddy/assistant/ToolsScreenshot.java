package app.buddy.assistant;

import android.accessibilityservice.AccessibilityService;
import android.graphics.Bitmap;
import android.view.Display;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Android 11+ real-screen capture.
 *
 * Kept in a separate class and loaded reflectively by Tools so Android 10 never
 * has to resolve API-30-only callback/result types while loading the phone tools.
 */
final class ToolsScreenshot {
    private ToolsScreenshot() {
    }

    static Bitmap capture(BuddyService svc) throws Exception {
        svc.setBubblePassThrough(true);
        Thread.sleep(150);
        final CountDownLatch done = new CountDownLatch(1);
        final AtomicReference<Bitmap> shot = new AtomicReference<>();
        final AtomicReference<String> error = new AtomicReference<>();
        try {
            svc.takeScreenshot(Display.DEFAULT_DISPLAY, svc.getMainExecutor(), new AccessibilityService.TakeScreenshotCallback() {
                @Override
                public void onSuccess(AccessibilityService.ScreenshotResult r) {
                    try {
                        Bitmap hw = Bitmap.wrapHardwareBuffer(r.getHardwareBuffer(), r.getColorSpace());
                        if (hw != null) shot.set(hw.copy(Bitmap.Config.ARGB_8888, false));
                        r.getHardwareBuffer().close();
                    } catch (Exception e) {
                        error.set(String.valueOf(e.getMessage()));
                    }
                    done.countDown();
                }

                @Override
                public void onFailure(int code) {
                    error.set(code == AccessibilityService.ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT
                            ? "Screenshots are rate-limited; wait a second and retry." : "Screenshot failed (code " + code + ").");
                    done.countDown();
                }
            });
            done.await(5, TimeUnit.SECONDS);
        } finally {
            svc.setBubblePassThrough(false);
        }
        Bitmap full = shot.get();
        if (full == null) throw new IllegalStateException(error.get() != null ? error.get() : "Screenshot timed out.");
        return full;
    }
}
