// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

/** One visible start action. Never persist the choice or accept an orphaned result. */
final class CaptureRequest {
    enum Mode { NONE, VIEW, CONTROL }

    private Mode mode = Mode.NONE;
    private boolean notifications;

    boolean pending() { return mode != Mode.NONE; }
    boolean awaitingNotifications() { return notifications; }
    Mode projection() { return notifications ? Mode.NONE : mode; }

    void begin(boolean control, boolean askNotifications) {
        if (pending()) throw new IllegalStateException();
        mode = control ? Mode.CONTROL : Mode.VIEW;
        notifications = askNotifications;
    }

    boolean allowNotifications(boolean granted) {
        if (!notifications || !granted) {
            cancel();
            return false;
        }
        notifications = false;
        return true;
    }

    Mode finish(boolean granted) {
        Mode confirmed = granted ? projection() : Mode.NONE;
        cancel();
        return confirmed;
    }

    void cancel() {
        mode = Mode.NONE;
        notifications = false;
    }
}
