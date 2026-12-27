// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

/** A view-only grant stays view-only even if the selected app fills the entire display. */
final class ProjectionGuard {
    private final boolean fullDisplayRequested;
    private final boolean needsGeometry;
    private boolean visible = true, revoked;
    private int capturedWidth, capturedHeight;

    ProjectionGuard(boolean requested, boolean waitForCaptureCallback) {
        fullDisplayRequested = requested;
        needsGeometry = waitForCaptureCallback;
    }

    synchronized void resize(int width, int height) {
        capturedWidth = width;
        capturedHeight = height;
    }

    synchronized void visibility(boolean current) { visible = current; }
    synchronized void revoke() { revoked = true; }

    synchronized boolean permits(int width, int height) {
        return fullDisplayRequested && !revoked && visible && width > 0 && height > 0
                && (!needsGeometry || (capturedWidth == width && capturedHeight == height));
    }
}
