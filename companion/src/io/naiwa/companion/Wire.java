// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import io.naiwa.share.FolderRules;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;

/** No Android dependency, so the exact boundary checks can run on a host JVM. */
final class Wire {
    private static final SecureRandom RNG = new SecureRandom();
    private static final char[] DIGITS = "0123456789abcdef".toCharArray();
    private Wire() {}

    static String hex(byte[] data) {
        StringBuilder result = new StringBuilder(2 * data.length);
        for (byte item : data) result.append(DIGITS[(item & 255) >> 4]).append(DIGITS[item & 15]);
        return result.toString();
    }

    static String token() {
        byte[] bytes = new byte[16];
        RNG.nextBytes(bytes);
        return hex(bytes);
    }

    static byte[] bounded(InputStream input, int max) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        byte[] buffer = new byte[16 * 1024];
        int count;
        while ((count = input.read(buffer)) != -1) {
            if (count <= 0 || output.size() + count > max) throw new IOException();
            output.write(buffer, 0, count);
        }
        if (output.size() == 0) throw new IOException();
        return output.toByteArray();
    }

    static String read(DataInputStream input) throws IOException {
        int length = input.readInt();
        if (length <= 0 || length > 65536) throw new IOException();
        byte[] bytes = new byte[length];
        input.readFully(bytes);
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
    }

    static void write(DataOutputStream output, String message) throws IOException {
        byte[] bytes = message.getBytes(StandardCharsets.UTF_8);
        if (bytes.length == 0 || bytes.length > 2 * 1024 * 1024) throw new IOException();
        output.writeInt(bytes.length);
        output.write(bytes);
        output.flush();
    }

    static boolean portable(String value) {
        return FolderRules.portable(value);
    }
}
