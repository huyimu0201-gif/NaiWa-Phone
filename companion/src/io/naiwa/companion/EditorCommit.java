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

    // Only for the verified read-back of the original SearchView. Its clear button
    // can move the right edge inward on first input or outward when cleared.
    static boolean resizedSearch(String id, boolean wasEmpty, boolean nowEmpty, int[] before, int[] after) {
        return id.endsWith("/search_src_text") && wasEmpty != nowEmpty
                && before[0] == after[0] && before[1] == after[1] && before[3] == after[3]
                && before[0] < before[2] && after[0] < after[2] && after[1] < after[3]
                && before[2] != after[2] && wasEmpty == (before[2] > after[2])
                && Math.abs((long) before[2] - after[2]) <= 2L * (after[3] - (long) after[1]);
    }

    // Only a fully observed, unchanged field can supply an IME range. Java and Android
    // both count UTF-16 code units. Never query surrounding text through the keyboard.
    static int selectionEnd(String observed, String refreshed, int anchor, int cursor) {
        if (observed == null || observed.isEmpty() || observed.length() > LIMIT
                || !observed.equals(refreshed) || observed.indexOf('\0') >= 0
                || !java.nio.charset.StandardCharsets.UTF_8.newEncoder().canEncode(observed)) {
            throw new SecurityException();
        }
        for (int offset : new int[]{anchor, cursor}) {
            if (offset < 0 || offset > observed.length()
                    || (offset > 0 && offset < observed.length()
                    && Character.isSurrogatePair(observed.charAt(offset - 1), observed.charAt(offset)))) {
                throw new SecurityException();
            }
        }
        return observed.length();
    }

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
