// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/** Reused by one ordered control reader. Only negative headers select this format. */
final class PointerWire {
    private static final int TAP = 1, SWIPE = 2, DOWN = 3, MOVE = 4, UP = 5, CANCEL = 6;
    private final byte[] supplied = new byte[16];
    String phase, id;
    int downSeq, x, y, x2, y2, ms;
    boolean swipe;

    // Consume the whole frame before returning a refusal. A framing error ends the stream.
    boolean read(DataInputStream input, int header, int seq, byte[] lease) throws IOException {
        if (seq < 2 || header != -seq) throw new IOException();
        int tag = input.readUnsignedByte();
        if (tag < TAP || tag > CANCEL) throw new IOException();
        if (tag >= MOVE) {
            phase = tag == MOVE ? "move" : tag == UP ? "up" : "cancel";
            id = null;
            downSeq = input.readInt();
            x = tag == CANCEL ? 0 : input.readUnsignedShort();
            y = tag == CANCEL ? 0 : input.readUnsignedShort();
            x2 = y2 = 0;
            return downSeq >= 2 && downSeq < seq;
        }
        input.readFully(supplied);
        x = input.readUnsignedShort();
        y = input.readUnsignedShort();
        x2 = tag == TAP ? x : input.readUnsignedShort();
        y2 = tag == TAP ? y : input.readUnsignedShort();
        if (tag == DOWN) {
            phase = "down";
            downSeq = seq;
            int length = input.readUnsignedByte();
            if (length < 8 || length > 64) throw new IOException();
            byte[] name = new byte[length];
            input.readFully(name);
            id = new String(name, StandardCharsets.US_ASCII);
            if (!OwnerDrag.ID.matcher(id).matches()) throw new IOException();
        } else {
            phase = null;
            swipe = tag == SWIPE;
            ms = input.readUnsignedShort();
        }
        return MessageDigest.isEqual(lease, supplied);
    }

    static void reply(DataOutputStream output, int seq, boolean accepted) throws IOException {
        output.writeInt(-seq);
        output.writeByte(accepted ? 1 : 0);
        output.flush();
    }
}
