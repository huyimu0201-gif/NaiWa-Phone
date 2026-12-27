// SPDX-License-Identifier: Apache-2.0
package io.naiwa.access;

import java.util.concurrent.Callable;

/** A read may be repeated once only if an event invalidated an otherwise complete tree. */
abstract class ObservationSample implements AutoCloseable {
    final long revision;
    boolean complete = true;
    boolean sensitive;
    private boolean interrupted;

    ObservationSample(long revision) {
        this.revision = revision;
    }

    final void finish(long currentRevision) {
        if (currentRevision != revision) {
            interrupted = complete && !sensitive;
            complete = false;
        }
    }

    final boolean retryable() {
        return interrupted;
    }

    static <T extends ObservationSample> T observe(Callable<T> capture) throws Exception {
        T first = capture.call();
        if (!first.retryable()) return first;
        first.close();
        return capture.call();
    }

    @Override public abstract void close();
}
