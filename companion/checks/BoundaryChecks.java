// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import io.naiwa.access.TextEdit;
import java.io.BufferedOutputStream;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetAddress;
import java.util.Arrays;

/** Host JVM checks of consent, production framing, path validation, and frame backpressure. */
public final class BoundaryChecks {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError();
    }

    private interface PairingAttempt { void run() throws PairingChecks.Issue; }

    private static void denied(String hint, PairingAttempt attempt) {
        try { attempt.run(); throw new AssertionError(); }
        catch (PairingChecks.Issue issue) { check(hint.equals(issue.getMessage())); }
    }

    private static void pairing() throws Exception {
        denied(PairingChecks.MISSING, () -> PairingChecks.savedClient(null));
        denied(PairingChecks.INVALID, () -> PairingChecks.savedClient("*"));
        denied(PairingChecks.INVALID, () -> PairingChecks.parseClient(new byte[16_385]));
        denied(PairingChecks.INVALID, () -> PairingChecks.parseClient(new byte[]{1, 2, 3}));
        denied(PairingChecks.NETWORK, () -> PairingChecks.transport(false, false, false));
        denied(PairingChecks.VPN, () -> PairingChecks.transport(true, true, false));
        denied(PairingChecks.VPN, () -> PairingChecks.transport(true, false, true));
        PairingChecks.transport(false, true, false);
        PairingChecks.transport(false, false, true);
        InetAddress v6 = InetAddress.getByName("fd00::1");
        InetAddress loopback = InetAddress.getByName("127.0.0.1");
        InetAddress external = InetAddress.getByName("192.0.2.1");
        denied(PairingChecks.IPV4, () -> PairingChecks.address(Arrays.asList(v6, loopback, external)));
        for (String ip : new String[]{"10.0.0.1", "172.18.0.1", "192.168.1.1"}) {
            InetAddress local = InetAddress.getByName(ip);
            check(PairingChecks.address(Arrays.asList(v6, external, local)).equals(local));
        }
    }

    private static final class Receipt extends EditorCommit {
        int writes, reads, waits;
        String first = "旧", second = "旧中";
        boolean active = true, changed, interrupted, lateCaret, detached, rejected;

        Receipt(boolean worker) { super("旧", 2, worker); }
        @Override public boolean setText(String target) {
            check(++writes == 1 && "旧中".equals(target));
            return !rejected;
        }
        @Override boolean current() { return active; }
        @Override String read() throws IOException {
            check(++reads <= 2);
            if (detached) throw new IOException();
            return reads == 1 ? first : second;
        }
        @Override void awaitChange(int millis) throws InterruptedException {
            check(++waits == 1 && millis > 0 && millis <= 80);
            if (changed) active = false;
            if (interrupted) throw new InterruptedException();
        }
        @Override public boolean atCaret(int offset) {
            check(offset == 2);
            return !lateCaret || reads > 1;
        }
        @Override public boolean setCaret(int offset) { throw new AssertionError(); }
    }

    private static void editorReceipts() {
        String search = "android:id/search_src_text";
        int[] wide = {40, 75, 270, 140}, narrow = {40, 75, 140, 140};
        check(EditorCommit.resizedSearch(search, true, false, wide, narrow));
        check(EditorCommit.resizedSearch(search, false, true, narrow, wide));
        check(!EditorCommit.resizedSearch("android:id/other", true, false, wide, narrow));
        check(!EditorCommit.resizedSearch(search, true, true, wide, narrow));
        check(!EditorCommit.resizedSearch(search, false, false, wide, narrow));
        check(!EditorCommit.resizedSearch(search, false, true, wide, narrow));
        check(!EditorCommit.resizedSearch(search, true, false, narrow, wide));
        for (int[] changed : new int[][]{
                wide, {41, 75, 140, 140}, {40, 76, 140, 140}, {40, 75, 140, 141},
                {40, 75, 139, 140}, {40, 75, 40, 140}}) {
            check(!EditorCommit.resizedSearch(search, true, false, wide, changed));
        }
        String near = "汉".repeat(4094), full = near + "🙂";
        check(full.length() == EditorCommit.LIMIT);
        check(EditorCommit.selectionEnd("奶蛙🙂", "奶蛙🙂", 4, 4) == 4);
        check(EditorCommit.selectionEnd(full, full, 4096, 0) == 4096);
        for (Runnable invalid : new Runnable[]{
                () -> EditorCommit.selectionEnd("", "", 0, 0),
                () -> EditorCommit.selectionEnd("甲", "乙", 1, 1),
                () -> EditorCommit.selectionEnd("甲", "甲", -1, -1),
                () -> EditorCommit.selectionEnd("甲", "甲", 0, 2),
                () -> EditorCommit.selectionEnd("🙂", "🙂", 1, 2),
                () -> EditorCommit.selectionEnd("\ud800", "\ud800", 0, 1),
                () -> EditorCommit.selectionEnd(full + "字", full + "字", 0, 0)}) {
            try { invalid.run(); throw new AssertionError(); }
            catch (SecurityException expected) {}
        }
        EditorCommit.plan(near, 4094, 4094, "🙂", "insert");
        EditorCommit.plan(full, 4096, 4094, "中文", "insert");
        EditorCommit.plan(full, 0, 0, full, "replace");
        EditorCommit.plan(full, 0, 0, "", "clear");
        for (Runnable invalid : new Runnable[]{
                () -> EditorCommit.plan(full, 4096, 4096, " ", "insert"),
                () -> EditorCommit.plan(near + "字", 4095, 4095, "🙂", "insert"),
                () -> EditorCommit.plan(full, 4095, 4096, "字", "insert"),
                () -> EditorCommit.plan("", 0, 0, full + "字", "replace")}) {
            try { invalid.run(); throw new AssertionError(); }
            catch (SecurityException expected) {}
        }
        TextEdit insert = EditorCommit.plan("旧", 1, 1, "中", "insert");
        Receipt immediate = new Receipt(true);
        immediate.first = "旧中";
        check(insert.apply(immediate) == TextEdit.Result.VERIFIED && immediate.waits == 0);
        Receipt late = new Receipt(true);
        check(insert.apply(late) == TextEdit.Result.VERIFIED && late.waits == 1 && late.reads == 2);
        Receipt selection = new Receipt(true);
        selection.first = "旧中";
        selection.lateCaret = true;
        check(insert.apply(selection) == TextEdit.Result.VERIFIED && selection.waits == 1);
        Receipt expired = new Receipt(true);
        expired.changed = true;
        check(insert.apply(expired) == TextEdit.Result.UNVERIFIED && expired.reads == 1);
        Receipt different = new Receipt(true);
        different.first = "其他";
        check(insert.apply(different) == TextEdit.Result.UNVERIFIED && different.waits == 0);
        Receipt unavailable = new Receipt(true);
        unavailable.detached = true;
        check(insert.apply(unavailable) == TextEdit.Result.UNVERIFIED && unavailable.waits == 0);
        Receipt slow = new Receipt(true);
        slow.second = "旧";
        check(insert.apply(slow) == TextEdit.Result.UNVERIFIED && slow.reads == 2);
        Receipt main = new Receipt(false);
        check(insert.apply(main) == TextEdit.Result.UNVERIFIED && main.waits == 0);
        Receipt rejected = new Receipt(true);
        rejected.rejected = true;
        check(insert.apply(rejected) == TextEdit.Result.REJECTED && rejected.reads == 0);
        Receipt interrupted = new Receipt(true);
        interrupted.interrupted = true;
        check(insert.apply(interrupted) == TextEdit.Result.UNVERIFIED && Thread.interrupted());
    }

    private static void capturePrompts() {
        for (boolean control : new boolean[]{false, true}) {
            CaptureRequest.Mode mode = control ? CaptureRequest.Mode.CONTROL : CaptureRequest.Mode.VIEW;
            CaptureRequest request = new CaptureRequest();
            request.begin(control, false);
            check(request.projection() == mode);
            check(request.finish(true) == mode);
            check(!request.pending() && request.finish(true) == CaptureRequest.Mode.NONE);

            request.begin(control, true);
            check(request.awaitingNotifications() && request.projection() == CaptureRequest.Mode.NONE);
            check(request.allowNotifications(true));
            check(!request.awaitingNotifications() && request.projection() == mode);
            check(request.finish(true) == mode);

            request.begin(control, true);
            check(!request.allowNotifications(false) && !request.pending());
            check(request.finish(true) == CaptureRequest.Mode.NONE);
            request.begin(control, true);
            check(request.finish(true) == CaptureRequest.Mode.NONE); // Out of order.
            request.begin(control, false);
            check(request.finish(false) == CaptureRequest.Mode.NONE && !request.pending());

            request.begin(control, true);
            request.cancel(); // Destroyed during first dialog.
            check(!request.allowNotifications(true));
            request.begin(control, true);
            check(request.allowNotifications(true));
            request.cancel(); // Destroyed during system capture prompt.
            check(request.finish(true) == CaptureRequest.Mode.NONE);
            CaptureRequest recreated = new CaptureRequest();
            check(!recreated.allowNotifications(true));
            check(recreated.finish(true) == CaptureRequest.Mode.NONE);
        }
    }

    public static void main(String[] args) throws Exception {
        pairing();
        capturePrompts();
        editorReceipts();
        ProjectionGuard singleApp = new ProjectionGuard(false, true);
        singleApp.resize(1080, 2400);
        check(!singleApp.permits(1080, 2400)); // Matching dimensions cannot confer input.
        ProjectionGuard full = new ProjectionGuard(true, true);
        check(!full.permits(1080, 2400));
        full.resize(1080, 2400);
        check(full.permits(1080, 2400));
        check(!full.permits(2400, 1080));
        full.resize(2400, 1080);
        check(full.permits(2400, 1080));
        full.visibility(false);
        check(!full.permits(2400, 1080));
        full.revoke();
        full.visibility(true);
        check(!full.permits(2400, 1080));
        check(new ProjectionGuard(true, false).permits(1080, 2400));
        for (String bad : new String[]{"", ".hidden", "a/needle", "x\\y", "a:b", "aux.txt",
                "com2", "nul .txt", "file.", "name\n", "\u200ef", "a\uff0f.pdf", "lPt1.json"}) {
            check(!Wire.portable(bad));
        }
        check(Wire.portable("清单 📦.pdf"));
        check(Wire.token().matches("[0-9a-f]{32}"));
        ByteArrayOutputStream data = new ByteArrayOutputStream();
        String message = "{\"text\":\"汉字🙂\"}";
        Wire.write(new DataOutputStream(data), message);
        check(message.equals(Wire.read(new DataInputStream(new ByteArrayInputStream(data.toByteArray())))));
        for (int size : new int[]{16379, 16380, 16381, 32768, 65536}) {
            char[] chars = new char[size];
            Arrays.fill(chars, 'x');
            String large = new String(chars);
            ByteArrayOutputStream sink = new ByteArrayOutputStream() {
                @Override public void write(byte[] part, int offset, int length) {
                    if (size() == 0) check(length == Math.min(size + 4, Wire.CONTROL_BUFFER));
                    super.write(part, offset, length);
                }
            };
            DataOutputStream buffered = new DataOutputStream(new BufferedOutputStream(sink, Wire.CONTROL_BUFFER));
            Wire.write(buffered, large);
            Wire.write(buffered, message);
            DataInputStream replies = new DataInputStream(new ByteArrayInputStream(sink.toByteArray()));
            check(large.equals(Wire.read(replies)) && message.equals(Wire.read(replies)) && replies.available() == 0);
        }
        for (byte[] invalid : new byte[][]{{0, 0, 0, 0}, {-1, -1, -1, -1}, {0, 1, 0, 1},
                {0, 0, 0, 1, -1}, {0, 0, 0, 2, 65}}) {
            try {
                Wire.read(new DataInputStream(new ByteArrayInputStream(invalid)));
                throw new AssertionError();
            } catch (IOException expected) {}
        }
        StreamWindow queue = new StreamWindow();
        byte[] one = {1};
        check(queue.add(StreamWindow.KEY, 0, one)); // CSD unavailable.
        check(!queue.add(StreamWindow.CONFIG, 0, one));
        check(!queue.add(StreamWindow.DELTA, 1, one));
        check(!queue.add(StreamWindow.KEY, 2, one));
        check(!queue.add(StreamWindow.DELTA, 3, one));
        check(queue.add(StreamWindow.DELTA, 4, one)); // Discard the entire stale chain.
        check(!queue.add(StreamWindow.DELTA, 5, one));
        check(!queue.add(StreamWindow.KEY, 6, one));
        check(queue.next().kind == StreamWindow.CONFIG);
        StreamWindow.Unit frame = queue.next();
        check(frame.kind == StreamWindow.KEY && frame.pts == 6);
        data.reset();
        frame.write(new DataOutputStream(data));
        DataInputStream reader = new DataInputStream(new ByteArrayInputStream(data.toByteArray()));
        check(reader.readByte() == 1 && reader.readLong() == 6 && reader.readInt() == 1 && reader.readByte() == 1);
        queue.formatChanged();
        check(!queue.add(StreamWindow.CONFIG, 0, one));
        check(!queue.add(StreamWindow.CONFIG, 0, one)); // Duplicate codec format event.
        check(!queue.add(StreamWindow.CONFIG, 0, new byte[]{2})); // Split parameter sets.
        check(!queue.add(StreamWindow.KEY, 7, one));
        check(queue.next().kind == StreamWindow.CONFIG);
        check(queue.next().kind == StreamWindow.CONFIG);
        check(queue.next().kind == StreamWindow.KEY);
        queue.finish();
        check(queue.next() == null);
        System.out.println("Wire and stream boundaries verified");
    }
}
