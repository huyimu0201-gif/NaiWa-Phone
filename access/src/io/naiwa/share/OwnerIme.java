// SPDX-License-Identifier: Apache-2.0
package io.naiwa.share;

import java.nio.charset.StandardCharsets;

/** Local Binder contract for the active keyboard. No text in replies. */
public final class OwnerIme {
    private OwnerIme() {}

    public static final String AUTHORITY = "io.naiwa.companion.usb";
    public static final int READY = 2;
    public static final int SENT = 3;
    public static final int DENIED = 4;
    public static final int UNAVAILABLE = 5;
    public static final int UNKNOWN = 6;

    public static boolean valid(String pkg, String text) {
        return pkg.length() <= 255 && pkg.matches("[a-zA-Z0-9_]+(\\.[a-zA-Z0-9_]+)+")
                && text.length() <= 8192 && text.indexOf('\0') < 0
                && StandardCharsets.UTF_8.newEncoder().canEncode(text);
    }
}
