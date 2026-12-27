// SPDX-License-Identifier: Apache-2.0
package io.naiwa.access;

import java.util.concurrent.Callable;

/** JVM checks for the same read and edit logic used by the shell helper. */
public final class AccessChecks {
    private static void check(boolean condition) {
        if (!condition) throw new AssertionError();
    }

    private static final class Field implements TextEdit.Field {
        String value;
        int start;
        int end;
        int writes;
        int selections;
        int refreshes;
        boolean rejectText;
        boolean rejectCaret;
        boolean ignoreCaret;
        boolean loseFocus;
        boolean loseField;
        boolean truncate;

        Field(String value, int start, int end) {
            this.value = value;
            this.start = start;
            this.end = end;
        }

        TextEdit.Result edit(String text, String mode) {
            return TextEdit.plan(value, start, end, text, mode).apply(this);
        }

        @Override public boolean setText(String target) {
            writes++;
            if (rejectText) return false;
            value = truncate ? target.substring(0, 1) : target;
            start = end = value.length(); // Simulate a native whole-field replacement.
            return true;
        }

        @Override public boolean refreshAndMatch(String target) {
            refreshes++;
            if (loseField && selections > 0) throw new IllegalStateException();
            return !loseFocus && value.equals(target);
        }

        @Override public boolean atCaret(int offset) {
            return start == offset && end == offset;
        }

        @Override public boolean setCaret(int offset) {
            selections++;
            if (rejectCaret) return false;
            if (!ignoreCaret) start = end = offset;
            return true;
        }
    }

    private static void invalid(String value, int start, int end, String text, String mode) {
        Field field = new Field(value, start, end);
        try {
            field.edit(text, mode);
            throw new AssertionError();
        } catch (SecurityException expected) {
            check(field.writes == 0 && field.selections == 0);
        }
    }

    private static void edits() {
        Field field = new Field("甲🌙乙", 3, 3);
        check(field.edit("🙂", "insert") == TextEdit.Result.VERIFIED);
        check(field.value.equals("甲🌙🙂乙") && field.atCaret(5));
        check(field.writes == 1 && field.selections == 1 && field.refreshes == 2);
        check(field.edit("丙", "insert") == TextEdit.Result.VERIFIED);
        check(field.value.equals("甲🌙🙂丙乙") && field.atCaret(6));
        field.start = 5;
        field.end = 1;
        check(field.edit("汉🌈", "insert") == TextEdit.Result.VERIFIED);
        check(field.value.equals("甲汉🌈丙乙") && field.atCaret(4));

        Field empty = new Field("", -1, -1);
        check(empty.edit("你好", "insert") == TextEdit.Result.VERIFIED);
        check(empty.edit("🦊", "insert") == TextEdit.Result.VERIFIED);
        check(empty.value.equals("你好🦊") && empty.atCaret(4));
        check(empty.edit("清晨", "replace") == TextEdit.Result.VERIFIED);
        check(empty.value.equals("清晨") && empty.atCaret(2));
        check(empty.edit("", "clear") == TextEdit.Result.VERIFIED);
        check(empty.value.isEmpty() && empty.selections == 0 && empty.writes == 4);

        invalid("甲🌙乙", 2, 3, "中", "insert");
        invalid("甲🌙乙", 1, 2, "中", "insert");
        invalid("甲", -1, -1, "中", "insert");
        invalid("", -1, 0, "中", "insert");
        invalid("甲", 0, 2, "中", "insert");
        invalid("", 0, 0, "", "insert");
        invalid("", 0, 0, "", "replace");
        invalid("", 0, 0, "中", "clear");
        invalid("", 0, 0, "中", "other");
        invalid("", 0, 0, "\u0000", "insert");
        invalid("", 0, 0, "\ud83d", "insert");
        invalid("", 0, 0, new String(new char[8193]), "insert");

        for (int i = 0; i < 6; i++) {
            Field attempt = new Field("前后", 1, 1);
            attempt.rejectText = i == 0;
            attempt.loseFocus = i == 1;
            attempt.truncate = i == 2;
            attempt.rejectCaret = i == 3;
            attempt.ignoreCaret = i == 4;
            attempt.loseField = i == 5;
            TextEdit.Result status = attempt.edit("中", "insert");
            check(status == (i == 0 ? TextEdit.Result.REJECTED : TextEdit.Result.UNVERIFIED));
            check(attempt.writes == 1 && attempt.selections == (i < 3 ? 0 : 1));
        }
    }

    private static final class Sample extends ObservationSample {
        boolean closed;

        Sample(boolean complete, boolean sensitive, boolean changed) {
            super(1);
            this.complete = complete;
            this.sensitive = sensitive;
            finish(changed ? 2 : 1);
        }

        @Override public void close() {
            check(!closed);
            closed = true;
        }
    }

    private static void read(Sample first, Sample second, boolean retry) throws Exception {
        class Source implements Callable<Sample> {
            int calls;
            @Override public Sample call() {
                if (++calls == 1) return first;
                check(first.closed && calls == 2);
                return second;
            }
        }
        Source source = new Source();
        try (Sample result = ObservationSample.observe(source)) {
            check(result == (retry ? second : first) && !result.closed);
            check(source.calls == (retry ? 2 : 1));
        }
        check(first.closed && second.closed == retry);
    }

    private static void observations() throws Exception {
        read(new Sample(true, false, false), new Sample(true, false, false), false);
        read(new Sample(true, false, true), new Sample(true, false, false), true);
        Sample stillChanging = new Sample(true, false, true);
        read(new Sample(true, false, true), stillChanging, true);
        check(!stillChanging.complete);
        read(new Sample(true, true, true), new Sample(true, false, false), false);
        read(new Sample(false, false, true), new Sample(true, false, false), false);
        Sample covered = new Sample(true, true, false);
        read(new Sample(true, false, true), covered, true);
        check(covered.sensitive);

        int[] calls = {0};
        try {
            ObservationSample.observe(() -> {
                calls[0]++;
                throw new SecurityException();
            });
            throw new AssertionError();
        } catch (SecurityException expected) {
            check(calls[0] == 1);
        }
    }

    public static void main(String[] args) throws Exception {
        edits();
        observations();
        System.out.println("access checks passed");
    }
}
