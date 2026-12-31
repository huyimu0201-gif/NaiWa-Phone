// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import java.io.IOException;
import java.util.ArrayDeque;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import java.util.regex.Pattern;

/** A single ordered writer per lease. Disconnect and expiry can retire the contact concurrently. */
final class OwnerDrag<S> {
    static final int SEGMENT_MS = 1;
    static final int LIFETIME_MS = 5000;
    static final Pattern ID = Pattern.compile("[A-Za-z0-9_-]{8,64}");
    private final ArrayDeque<String> recent = new ArrayDeque<>();
    private Driver<S> driver;
    private String key;
    private int compactDown; // Zero belongs exclusively to JSON contacts.
    private int x, y;
    private S stroke;
    private Runnable timer;

    interface Driver<S> {
        S send(S previous, int x, int y, int endX, int endY, boolean more, Receipt result)
                throws IOException;
        void arm(Runnable task) throws IOException;
        void disarm(Runnable task);
    }

    static final class Receipt {
        private final CountDownLatch ready = new CountDownLatch(1);
        private boolean completed;

        void finish(boolean success) {
            completed = success;
            ready.countDown();
        }

        boolean await(int duration) throws IOException {
            try {
                if (ready.await(duration + 800L, TimeUnit.MILLISECONDS)) return completed;
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            }
            throw new IOException();
        }
    }

    synchronized void requireIdle() throws IOException {
        if (key != null) throw new IOException();
    }

    private final class Deadline implements Runnable {
        @Override public void run() {
            synchronized (OwnerDrag.this) {
                if (timer == this) release();
            }
        }
    }

    private void clear() {
        driver.disarm(timer);
        driver = null;
        timer = null;
        key = null;
        compactDown = 0;
        stroke = null;
    }

    synchronized void release() {
        if (key == null) return;
        try {
            // Accessibility has no public ACTION_CANCEL. End only our original
            // stroke at its last submitted point, never create a replacement tap.
            if (stroke != null) driver.send(stroke, x, y, x, y, false, null);
        } catch (IOException | RuntimeException unavailable) {
            // The original service or pointer can already be gone.
        } finally { clear(); }
    }

    void step(Driver<S> source, String id, String phase, int startX, int startY, int endX, int endY,
              BooleanSupplier valid) throws IOException {
        step(source, id, phase, startX, startY, endX, endY, 0, valid);
    }

    void step(Driver<S> source, String id, String phase, int startX, int startY, int endX, int endY,
              int downSeq, BooleanSupplier valid) throws IOException {
        boolean down = "down".equals(phase), up = "up".equals(phase);
        Receipt result;
        synchronized (this) {
            if (down) {
                requireIdle();
                if (!ID.matcher(id).matches() || recent.contains(id)
                        || (startX == endX && startY == endY) || !valid.getAsBoolean()) throw new IOException();
                Runnable deadline = new Deadline();
                source.arm(deadline);
                if (recent.size() == 256) recent.removeFirst();
                recent.addLast(id);
                driver = source;
                timer = deadline;
                key = id;
                compactDown = downSeq;
                x = startX;
                y = startY;
            } else {
                // Resolve references while holding the same lock that expires the contact.
                if (downSeq != compactDown) throw new IOException();
                if (downSeq != 0) id = key;
                if (!id.equals(key)) {
                    // Expiry or a platform cancellation may win the race with desktop teardown.
                    if ("cancel".equals(phase) && recent.contains(id)) return;
                    throw new IOException();
                }
                if ("cancel".equals(phase)) {
                    release();
                    return;
                }
                if (driver != source || (!up && !"move".equals(phase)) || !valid.getAsBoolean()) {
                    release();
                    throw new IOException();
                }
                // A stationary, non-terminal continuation generates no Android motion events.
                if (!up && x == startX && y == startY) return;
                endX = startX;
                endY = startY;
            }
            result = new Receipt();
            try {
                stroke = driver.send(stroke, x, y, endX, endY, !up, result);
                x = endX;
                y = endY;
                if (up) clear();
            } catch (IOException | RuntimeException failed) {
                release();
                throw failed;
            }
        }
        // Never wait on the service looper or hold the contact lock across a callback.
        boolean completed;
        try { completed = result.await(SEGMENT_MS); }
        catch (IOException unknown) {
            release();
            throw unknown;
        }
        synchronized (this) {
            if (!up && !id.equals(key)) throw new IOException();
            if (!completed) {
                if (!up) clear(); // Android already cancelled the stroke.
                throw new IOException();
            }
        }
    }
}
