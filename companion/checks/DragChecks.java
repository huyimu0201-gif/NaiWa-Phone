// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

/** Exercise the same contact lifecycle as the Android service without a phone. */
public final class DragChecks {
    private static void check(boolean condition) {
        if (!condition) throw new AssertionError();
    }

    private interface Attempt { void run() throws Exception; }

    private static void denied(Attempt attempt) throws Exception {
        try { attempt.run(); throw new AssertionError(); }
        catch (IOException expected) { /* refused */ }
    }

    private static final String FIRST = "first-pointer", NEXT = "next-pointer";

    private static final class Touch implements OwnerDrag.Driver<Integer> {
        final List<String> path = new ArrayList<>();
        Runnable timeout;
        boolean refuse, cancel;
        CountDownLatch submitted;
        OwnerDrag.Receipt pending;

        @Override public void arm(Runnable task) { check(timeout == null); timeout = task; }
        @Override public void disarm(Runnable task) { check(timeout == task); timeout = null; }

        @Override public Integer send(Integer previous, int x, int y, int endX, int endY,
                                     boolean more, OwnerDrag.Receipt result) throws IOException {
            if (refuse && result != null) throw new IOException();
            path.add((previous == null ? "start" : previous) + " " + x + "," + y
                    + "->" + endX + "," + endY + (more ? "+" : "."));
            if (result != null) {
                if (submitted == null) result.finish(!cancel);
                else {
                    pending = result;
                    submitted.countDown();
                }
            }
            return path.size();
        }
    }

    private static void disconnectDuringDispatch() throws Exception {
        OwnerDrag<Integer> drag = new OwnerDrag<>();
        Touch driver = new Touch();
        driver.submitted = new CountDownLatch(1);
        FutureTask<Void> dispatch = new FutureTask<>(() -> {
            denied(() -> drag.step(driver, FIRST, "down", 1, 2, 7, 8, () -> true));
            return null;
        });
        new Thread(dispatch).start();
        check(driver.submitted.await(2, TimeUnit.SECONDS));
        drag.release();
        driver.pending.finish(true);
        dispatch.get(2, TimeUnit.SECONDS);
        drag.requireIdle();
        check(driver.path.equals(Arrays.asList("start 1,2->7,8+", "1 7,8->7,8.")));

        denied(() -> drag.step(driver, NEXT, "down", 1, 2, 3, 4, () -> true));
        drag.requireIdle();
        driver.pending.finish(true);
        check(driver.timeout == null && driver.path.size() == 4);
        denied(() -> drag.step(driver, NEXT, "up", 1, 2, 0, 0, () -> true));
    }

    private static final String LEASE = "000102030405060708090a0b0c0d0e0f";
    private static final String TAP = "fffffffe01" + LEASE + "0123abcd000a";
    private static final String SWIPE = "fffffffd02" + LEASE + "12340002ffff00041388";
    private static final String DOWN_PREFIX = "fffffffc03" + LEASE + "0001000200030004";
    private static final String DOWN = DOWN_PREFIX + "086162636465666768";
    private static final String MOVE = "fffffffb040000000400050006";
    private static final String UP = "fffffffa050000000400070008";
    private static final String CANCEL = "fffffff90600000004";

    private static byte[] unhex(String hex) {
        byte[] result = new byte[hex.length() / 2];
        for (int i = 0; i < result.length; i++) {
            result[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return result;
    }

    private static DataInputStream input(String hex) {
        return new DataInputStream(new ByteArrayInputStream(unhex(hex)));
    }

    private static boolean read(PointerWire frame, DataInputStream stream, int seq) throws Exception {
        return frame.read(stream, stream.readInt(), seq, unhex(LEASE));
    }

    private static void compactFrames() throws Exception {
        PointerWire frame = new PointerWire();
        DataInputStream stream = input(TAP + SWIPE + DOWN + MOVE + UP + CANCEL + "000000027b7d");
        check(read(frame, stream, 2) && frame.phase == null && !frame.swipe
                && frame.x == 0x123 && frame.y == 0xabcd && frame.ms == 10);
        check(read(frame, stream, 3) && frame.phase == null && frame.swipe
                && frame.x == 0x1234 && frame.y == 2 && frame.x2 == 65535 && frame.y2 == 4 && frame.ms == 5000);
        check(read(frame, stream, 4) && "down".equals(frame.phase) && frame.downSeq == 4
                && "abcdefgh".equals(frame.id) && frame.x == 1 && frame.y == 2 && frame.x2 == 3 && frame.y2 == 4);
        check(read(frame, stream, 5) && "move".equals(frame.phase) && frame.downSeq == 4
                && frame.id == null && frame.x == 5 && frame.y == 6);
        check(read(frame, stream, 6) && "up".equals(frame.phase) && frame.downSeq == 4
                && frame.x == 7 && frame.y == 8);
        check(read(frame, stream, 7) && "cancel".equals(frame.phase) && frame.downSeq == 4);
        check("{}".equals(Wire.read(stream, stream.readInt())) && stream.available() == 0);
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        DataOutputStream output = new DataOutputStream(bytes);
        PointerWire.reply(output, 2, true);
        PointerWire.reply(output, 3, false);
        check(Wire.hex(bytes.toByteArray()).equals("fffffffe01fffffffd00"));

        stream = input(TAP.replace(LEASE, "ff" + LEASE.substring(2)) + SWIPE);
        check(!read(frame, stream, 2) && read(frame, stream, 3) && stream.available() == 0);
        String longest = String.join("", Collections.nCopies(64, "5a"));
        stream = input(DOWN_PREFIX + "40" + longest + "000000027b7d" + UP);
        check(read(frame, stream, 4) && frame.id.length() == 64 && frame.id.charAt(63) == 'Z');
        check("{}".equals(Wire.read(stream)) && read(frame, stream, 6) && frame.downSeq == 4);
        check(!read(frame, input(MOVE.replace("00000004", "00000000")), 5));
        check(!read(frame, input(MOVE.replace("00000004", "00000005")), 5));
        denied(() -> read(frame, input(TAP), 3));
        denied(() -> read(frame, input("ffffffff" + TAP.substring(8)), 1));
        denied(() -> read(frame, input("8000000001" + TAP.substring(10)), Integer.MIN_VALUE));
        denied(() -> read(frame, input("fffffffe07"), 2));
        denied(() -> read(frame, input(DOWN.replace("086162", "076162")), 4));
        denied(() -> read(frame, input(DOWN.replace("086162", "416162")), 4));
        denied(() -> read(frame, input(DOWN.replace("086162", "08ff62")), 4));
        int seq = 2;
        for (String encoded : Arrays.asList(TAP, SWIPE, DOWN, MOVE, UP, CANCEL)) {
            final int expected = seq++;
            for (int end = 0; end < encoded.length(); end += 2) {
                DataInputStream partial = input(encoded.substring(0, end));
                denied(() -> read(frame, partial, expected));
            }
        }
    }

    private static void compactContact() throws Exception {
        OwnerDrag<Integer> drag = new OwnerDrag<>();
        Touch driver = new Touch();
        String key = "abcdefgh";
        drag.step(driver, key, "down", 1, 2, 3, 4, 4, () -> true);
        Runnable deadline = driver.timeout;
        denied(() -> drag.step(driver, key, "move", 5, 6, 0, 0, () -> true));
        denied(() -> drag.step(driver, key, "cancel", 0, 0, 0, 0, () -> true));
        denied(() -> drag.step(driver, null, "up", 5, 6, 0, 0, 3, () -> true));
        drag.step(driver, null, "move", 5, 6, 0, 0, 4, () -> true);
        deadline.run();
        denied(() -> drag.step(driver, null, "move", 7, 8, 0, 0, 4, () -> true));
        drag.step(driver, FIRST, "down", 1, 2, 3, 4, () -> true);
        denied(() -> drag.step(driver, null, "cancel", 0, 0, 0, 0, 4, () -> true));
        drag.step(driver, FIRST, "up", 7, 8, 0, 0, () -> true);
        drag.step(driver, NEXT, "down", 1, 2, 3, 4, 12, () -> true);
        denied(() -> drag.step(driver, null, "move", 7, 8, 0, 0, 4, () -> true));
        drag.step(driver, null, "cancel", 0, 0, 0, 0, 12, () -> true);
        drag.requireIdle();
        check(driver.path.equals(Arrays.asList("start 1,2->3,4+", "1 3,4->5,6+", "2 5,6->5,6.",
                "start 1,2->3,4+", "4 3,4->7,8.", "start 1,2->3,4+", "6 3,4->3,4.")));
        driver.cancel = true;
        denied(() -> drag.step(driver, "cancelled", "down", 1, 2, 3, 4, 16, () -> true));
        denied(() -> drag.step(driver, null, "move", 5, 6, 0, 0, 16, () -> true));
        driver.cancel = false;
        drag.step(driver, "accepted", "down", 1, 2, 3, 4, 18, () -> true);
        drag.step(driver, null, "up", 5, 6, 0, 0, 18, () -> true);
        denied(() -> drag.step(driver, null, "up", 5, 6, 0, 0, 18, () -> true));
        drag.requireIdle();
        check(driver.path.size() == 10 && driver.path.get(9).equals("9 3,4->5,6."));
    }

    public static void main(String[] args) throws Exception {
        OwnerDrag<Integer> drag = new OwnerDrag<>();
        Touch driver = new Touch();
        denied(() -> drag.step(driver, "!", "down", 1, 2, 3, 4, () -> true));
        denied(() -> drag.step(driver, FIRST, "move", 5, 6, 0, 0, () -> true));
        denied(() -> drag.step(driver, FIRST, "down", 1, 2, 1, 2, () -> true));
        denied(() -> drag.step(driver, FIRST, "down", 1, 2, 3, 4, () -> false));
        check(driver.path.isEmpty());
        drag.step(driver, FIRST, "down", 1, 2, 3, 4, () -> true);
        Runnable old = driver.timeout;
        denied(drag::requireIdle);
        denied(() -> drag.step(driver, NEXT, "cancel", 5, 6, 0, 0, () -> true));
        denied(() -> drag.step(driver, NEXT, "down", 5, 6, 7, 8, () -> true));
        drag.step(driver, FIRST, "move", 3, 4, 0, 0, () -> true);
        drag.step(driver, FIRST, "move", 5, 6, 0, 0, () -> true);
        drag.step(driver, FIRST, "up", 1, 2, 0, 0, () -> true);
        denied(() -> drag.step(driver, FIRST, "up", 1, 2, 0, 0, () -> true));
        denied(() -> drag.step(driver, FIRST, "down", 1, 2, 3, 4, () -> true));
        check(driver.timeout == null && driver.path.equals(Arrays.asList(
                "start 1,2->3,4+", "1 3,4->5,6+", "2 5,6->1,2.")));
        drag.requireIdle();

        drag.step(driver, NEXT, "down", 1, 2, 5, 6, () -> true);
        old.run();
        drag.step(driver, FIRST, "cancel", 0, 0, 0, 0, () -> true);
        denied(drag::requireIdle);
        drag.step(driver, NEXT, "cancel", 500, 600, 0, 0, () -> true);
        check(driver.path.get(4).equals("4 5,6->5,6."));
        drag.step(driver, "deadline", "down", 1, 2, 7, 9, () -> true);
        driver.timeout.run();
        drag.step(driver, "deadline", "cancel", 0, 0, 0, 0, () -> true);
        check(driver.path.get(6).equals("6 7,9->7,9."));
        denied(() -> drag.step(driver, "deadline", "move", 5, 6, 0, 0, () -> true));

        driver.cancel = true;
        denied(() -> drag.step(driver, "cancelled", "down", 1, 2, 3, 4, () -> true));
        drag.requireIdle();
        check(driver.timeout == null && driver.path.size() == 8);
        driver.cancel = false;
        drag.step(driver, "rejected", "down", 1, 2, 7, 8, () -> true);
        driver.refuse = true;
        denied(() -> drag.step(driver, "rejected", "move", 9, 10, 0, 0, () -> true));
        check(driver.path.get(9).equals("9 7,8->7,8."));
        driver.refuse = false;
        drag.step(driver, "revoked1", "down", 1, 2, 7, 8, () -> true);
        denied(() -> drag.step(driver, "revoked1", "move", 9, 10, 0, 0, () -> false));
        drag.requireIdle();
        drag.step(driver, "detached", "down", 1, 2, 7, 8, () -> true);
        denied(() -> drag.step(new Touch(), "detached", "move", 9, 10, 0, 0, () -> true));
        drag.requireIdle();
        drag.step(driver, "end-test", "down", 1, 2, 7, 8, () -> true);
        drag.release();
        drag.release();
        check(driver.path.size() == 16 && driver.timeout == null);
        disconnectDuringDispatch();
        compactFrames();
        compactContact();
        System.out.println("Owner drag boundaries verified");
    }
}
