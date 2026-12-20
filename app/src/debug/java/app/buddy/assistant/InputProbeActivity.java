package app.buddy.assistant;

import android.app.Activity;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.os.Bundle;
import android.util.Log;
import android.view.View;

/**
 * CI-only input target. Kept in src/debug so it is never packaged in release APKs.
 * It acknowledges actual MotionEvent and Back callbacks instead of assuming that
 * InputManager injection returning means an application processed the event.
 */
public final class InputProbeActivity extends Activity {
    private static final String TAG = "BuddyInputProbe";
    private ProbeView probe;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        probe = new ProbeView();
        setContentView(probe);
        probe.requestFocus();
        Log.i(TAG, "READY display=" + getWindowManager().getDefaultDisplay().getDisplayId());
    }

    @Override
    public void onBackPressed() {
        probe.backCount++;
        probe.invalidate();
        Log.i(TAG, probe.eventSummary());
    }

    private final class ProbeView extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private float downX, downY;
        private int tapCount, swipeCount, backCount;

        ProbeView() {
            super(InputProbeActivity.this);
            setFocusable(true);
            setFocusableInTouchMode(true);
            setClickable(true);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            paint.setTextSize(28f);
            paint.setColor(0xff202020);
            canvas.drawText("Buddy CI input probe", 24f, 64f, paint);
            canvas.drawText(eventSummary(), 24f, 112f, paint);
        }

        @Override
        public boolean onTouchEvent(android.view.MotionEvent event) {
            switch (event.getActionMasked()) {
                case android.view.MotionEvent.ACTION_DOWN:
                    downX = event.getX();
                    downY = event.getY();
                    return true;
                case android.view.MotionEvent.ACTION_UP:
                    float dx = event.getX() - downX;
                    float dy = event.getY() - downY;
                    if (Math.hypot(dx, dy) >= 50f) swipeCount++;
                    else tapCount++;
                    invalidate();
                    Log.i(TAG, eventSummary());
                    return true;
                case android.view.MotionEvent.ACTION_CANCEL:
                    Log.i(TAG, "CANCEL");
                    return true;
                default:
                    return true;
            }
        }

        String eventSummary() {
            return "EVENT tap=" + tapCount + " swipe=" + swipeCount + " back=" + backCount;
        }
    }
}
