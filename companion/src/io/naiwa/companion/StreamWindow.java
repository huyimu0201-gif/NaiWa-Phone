// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import java.io.DataOutputStream;
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.concurrent.TimeUnit;

/** A bounded dependency chain. Replacing an encoded delta would invalidate later deltas. */
final class StreamWindow {
    static final int DELTA = 0, KEY = 1, CONFIG = 2, HEARTBEAT = 3;
    static final int MAX = 8 * 1024 * 1024;
    private final ArrayDeque<Unit> pending = new ArrayDeque<>();
    private final ArrayDeque<Unit> config = new ArrayDeque<>();
    private int frames;
    private boolean ended, waiting = true;

    static final class Unit {
        final int kind;
        final long pts;
        final byte[] payload;

        Unit(int type, long timestamp, byte[] data) {
            kind = type; pts = timestamp; payload = data;
        }

        void write(DataOutputStream sink) throws IOException {
            sink.writeByte(kind);
            sink.writeLong(pts);
            sink.writeInt(payload.length);
            sink.write(payload);
            sink.flush();
        }
    }

    private void discard() {
        pending.clear();
        frames = 0;
        waiting = true;
    }

    synchronized void formatChanged() {
        config.clear();
        discard();
    }

    /** True means one new sync frame is needed. */
    synchronized boolean add(int kind, long pts, byte[] payload) throws IOException {
        if (ended || kind < 0 || kind > CONFIG || pts < 0 || payload.length == 0
                || payload.length > MAX) throw new IOException();
        if (kind == CONFIG) {
            for (Unit unit : config) if (Arrays.equals(unit.payload, payload)) return false;
            if (payload.length > 256 * 1024 || config.size() == 4) throw new IOException();
            config.add(new Unit(CONFIG, 0, payload));
            discard();
            return false;
        }
        if (kind == KEY) {
            discard();
            if (config.isEmpty()) return true;
            pending.addAll(config);
            waiting = false;
        } else if (waiting) {
            return false;
        } else if (frames == 2) {
            discard();
            return true;
        }
        pending.add(new Unit(kind, pts, payload));
        frames++;
        notifyAll();
        return false;
    }

    synchronized Unit next() throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
        while (!ended && pending.isEmpty()) {
            long time = deadline - System.nanoTime();
            if (time <= 0) return new Unit(HEARTBEAT, 0, new byte[0]);
            TimeUnit.NANOSECONDS.timedWait(this, time);
        }
        if (ended) return null;
        Unit result = pending.remove();
        if (result.kind != CONFIG) frames--;
        return result;
    }

    synchronized void finish() {
        ended = true;
        config.clear();
        discard();
        notifyAll();
    }
}
