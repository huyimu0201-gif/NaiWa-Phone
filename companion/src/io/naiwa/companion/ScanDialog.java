// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.ImageFormat;
import android.hardware.Camera;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.WindowManager;
import java.util.function.Consumer;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.ReaderException;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

/** A single in-memory preview frame at a time. No image files, intents or network decoder. */
@SuppressWarnings("deprecation")
final class ScanDialog implements SurfaceHolder.Callback {
    private final Activity activity;
    private final AlertDialog dialog;
    private final SurfaceView view;
    private final Consumer<String> result;
    private Camera camera;

    ScanDialog(Activity activity, Consumer<String> result) {
        this.activity = activity;
        this.result = result;
        view = new SurfaceView(activity);
        view.getHolder().addCallback(this);
        dialog = new AlertDialog.Builder(activity).setTitle("扫电脑上的 Companion 码")
                .setView(view).setNegativeButton("取消", null).create();
        dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        dialog.setOnDismissListener(d -> release());
        dialog.show();
    }

    void close() {
        release();
        dialog.dismiss();
    }

    private void release() {
        Camera old = camera;
        camera = null;
        if (old != null) {
            try { old.stopPreview(); } catch (RuntimeException ignored) {}
            old.release();
        }
    }

    @Override public void surfaceCreated(SurfaceHolder holder) {
        try {
            Camera.CameraInfo info = new Camera.CameraInfo();
            int index = 0;
            for (; index < Camera.getNumberOfCameras(); index++) {
                Camera.getCameraInfo(index, info);
                if (info.facing == Camera.CameraInfo.CAMERA_FACING_BACK) break;
            }
            camera = Camera.open(index);
            Camera.Parameters params = camera.getParameters();
            Camera.Size size = null;
            for (Camera.Size option : params.getSupportedPreviewSizes()) {
                if (option.width > 1920 || option.height > 1080) continue;
                if (size == null || Math.abs(option.width - 1280) < Math.abs(size.width - 1280))
                    size = option;
            }
            if (size == null) throw new IllegalStateException();
            params.setPreviewSize(size.width, size.height);
            params.setPreviewFormat(ImageFormat.NV21);
            if (params.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE))
                params.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            camera.setParameters(params);
            int rotation = activity.getWindowManager().getDefaultDisplay().getRotation() * 90;
            camera.setDisplayOrientation((info.orientation - rotation + 360) % 360);
            camera.setPreviewDisplay(holder);
            camera.startPreview();
            next(size.width, size.height);
        } catch (Exception unavailable) {
            close();
            result.accept(null);
        }
    }

    private void next(int width, int height) {
        if (camera == null) return;
        try {
            camera.setOneShotPreviewCallback((data, source) -> new Thread(() -> {
                String text = null;
                try {
                    PlanarYUVLuminanceSource frame = new PlanarYUVLuminanceSource(
                            data, width, height, 0, 0, width, height, false);
                    text = new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(frame))).getText();
                } catch (ReaderException | RuntimeException missed) { /* Try the next frame. */ }
                String decoded = text;
                activity.runOnUiThread(() -> {
                    if (camera != source) return;
                    if (decoded == null) view.postDelayed(() -> next(width, height), 90);
                    else {
                        close();
                        result.accept(decoded);
                    }
                });
            }, "NaiWa QR").start());
        } catch (RuntimeException unavailable) {
            close();
            result.accept(null);
        }
    }

    @Override public void surfaceChanged(SurfaceHolder holder, int format, int w, int h) {}
    @Override public void surfaceDestroyed(SurfaceHolder holder) { release(); }
}
