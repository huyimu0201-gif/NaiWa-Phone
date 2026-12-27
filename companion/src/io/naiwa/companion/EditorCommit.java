// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import io.naiwa.access.TextEdit;

/** Keep the entire editable value observable. Only the receipt can be refreshed. */
abstract class EditorCommit implements TextEdit.Field {
    static final int LIMIT = 4096;
    private static final int WAIT_MS = 80;
    private final String original;
    private final int imeCaret;
    private boolean mayWait;

    static TextEdit plan(String value, int anchor, int cursor, String text, String mode) {
        // Validate UTF-16 boundaries first, including reversed selections and surrogate pairs.
        TextEdit edit = TextEdit.plan(value, anchor, cursor, text, mode);
        int kept = "insert".equals(mode) ? value.length() - Math.abs(cursor - anchor) : 0;
        if (value.length() > LIMIT || kept + text.length() > LIMIT) throw new SecurityException();
        return edit;
    }

    EditorCommit(String original, int imeCaret, boolean worker) {
        this.original = original;
        this.imeCaret = imeCaret;
        mayWait = worker && imeCaret >= 0;
    }

    abstract boolean current();
    abstract String read() throws Exception;
    abstract void awaitChange(int millis) throws Exception;

    @Override public final boolean refreshAndMatch(String expected) {
        try {
            if (!current()) return false;
            String value = read();
            if (!current()) return false;
            if (expected.equals(value) && (imeCaret < 0 || atCaret(imeCaret))) return true;
            // Only an unchanged value or a delayed selection is plausible IME lag.
            if (!mayWait || (!original.equals(value) && !expected.equals(value))) return false;
            mayWait = false;
            awaitChange(WAIT_MS);
            return current() && expected.equals(read()) && atCaret(imeCaret) && current();
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            return false;
        } catch (Exception unavailable) {
            return false;
        }
    }
}
