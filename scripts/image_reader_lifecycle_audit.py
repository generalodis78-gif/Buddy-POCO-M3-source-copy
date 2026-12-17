#!/usr/bin/env python3
"""Static contract checks for Buddy's background ImageReader frame ownership."""
from pathlib import Path
import re

source = Path("app/src/main/java/app/buddy/assistant/Shell.java").read_text(encoding="utf-8")

assert re.search(r"Bitmap\s+latest\s*;", source), "Screen must retain a copied Bitmap, not an open Image"
assert not re.search(r"Image\s+latest\s*;", source), "An acquired Image must never be retained between callbacks"
assert "r.acquireLatestImage()" in source, "The helper must continue using acquireLatestImage"

callback_start = source.index("public void onImageAvailable(ImageReader r)")
callback_end = source.index("}, frames);", callback_start)
callback = source[callback_start:callback_end]
assert "frame = copyFrame(img, s.w, s.h);" in callback
assert re.search(r"finally\s*\{[\s\S]*?img\.close\(\)", callback), (
    "Every acquired Image must be closed in finally, including error paths"
)
assert "s.latest = frame;" in callback and "recycle(s.latest);" in callback, (
    "Replacing the latest frame must release the previous Bitmap"
)
assert "if (s.reader != r)" in callback, "Late callbacks after display teardown must discard their frame"

copy_frame = source[source.index("private static Bitmap copyFrame"):source.index("/** A stable snapshot", source.index("private static Bitmap copyFrame"))]
assert "image.getPlanes()" in copy_frame and "copyPixelsFromBuffer" in copy_frame
assert "recycle(padded);" in copy_frame, "Padded intermediate bitmap must be released after cropping/failure"

frame_start = source.index("private static byte[] frame(")
frame_end = source.index("/** Copy one Image", frame_start)
frame = source[frame_start:frame_end]
assert "source.copy(Bitmap.Config.ARGB_8888, false)" in frame, (
    "JPEG encoding must use a stable snapshot, not a mutable shared Bitmap"
)
assert re.search(r"finally\s*\{\s*recycle\(b\);\s*\}", frame), (
    "The per-request snapshot must be recycled after JPEG encoding"
)

close_start = source.index("private static void close(String chat)")
close_end = source.index("private static void releaseIdle()", close_start)
close = source[close_start:close_end]
assert "reader = s.reader;" in close and "s.reader = null;" in close, (
    "Teardown must reject callbacks before releasing the ImageReader"
)
assert "recycle(s.latest);" in close and "recycle(s.still);" in close, (
    "Closing a display must release both retained Bitmaps"
)

print("PASS: ImageReader images are closed promptly; copied frame bitmaps have bounded ownership")
