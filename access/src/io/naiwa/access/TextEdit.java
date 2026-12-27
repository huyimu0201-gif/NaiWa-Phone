// SPDX-License-Identifier: Apache-2.0
package io.naiwa.access;

/** One whole-value write, with an optional selection correction on the same field. */
public final class TextEdit {
    public interface Field {
        boolean setText(String value);
        boolean refreshAndMatch(String value);
        boolean atCaret(int offset);
        boolean setCaret(int offset);
    }

    public enum Result { REJECTED, UNVERIFIED, VERIFIED }

    private final String target;
    private final int restore;

    private TextEdit(String target, int restore) {
        this.target = target;
        this.restore = restore;
    }

    // Both AccessibilityNodeInfo and Java String use UTF-16 offsets.
    private static boolean boundary(String value, int offset) {
        return offset >= 0 && offset <= value.length()
                && (offset == 0 || offset == value.length()
                || !Character.isSurrogatePair(value.charAt(offset - 1), value.charAt(offset)));
    }

    public static TextEdit plan(String value, int anchor, int cursor, String text, String mode) {
        if (text.length() > 8192 || text.isEmpty() != mode.equals("clear") || text.indexOf('\0') >= 0
                || !java.nio.charset.StandardCharsets.UTF_8.newEncoder().canEncode(text)) {
            throw new SecurityException();
        }
        if (mode.equals("clear") || mode.equals("replace")) return new TextEdit(text, -1);
        if (!mode.equals("insert")) throw new SecurityException();
        int start = Math.min(anchor, cursor);
        int end = Math.max(anchor, cursor);
        if (start == -1 && end == -1 && value.isEmpty()) start = end = 0;
        if (!boundary(value, start) || !boundary(value, end)) throw new SecurityException();
        String target = value.substring(0, start) + text + value.substring(end);
        return new TextEdit(target, end < value.length() ? start + text.length() : -1);
    }

    public Result apply(Field field) {
        if (!field.setText(target)) return Result.REJECTED;
        try {
            if (!field.refreshAndMatch(target)) return Result.UNVERIFIED;
            // Android normally moves the caret to the end after ACTION_SET_TEXT.
            if (restore < 0 || field.atCaret(restore)) return Result.VERIFIED;
            return field.setCaret(restore) && field.refreshAndMatch(target) && field.atCaret(restore)
                    ? Result.VERIFIED : Result.UNVERIFIED;
        } catch (RuntimeException changed) {
            // The text was accepted. Never issue a second write on an uncertain read-back.
            return Result.UNVERIFIED;
        }
    }
}
