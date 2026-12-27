// SPDX-License-Identifier: Apache-2.0
package io.naiwa.share;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.text.Normalizer;
import java.util.Locale;

/** Same lexical boundary in the ADB helper and the Android app. No alias normalization. */
public final class FolderRules {
    private FolderRules() {}
    public static final String BASE = "/sdcard/";
    public static final String DOWNLOAD = BASE + "Download";
    public static final int MAX_ENTRIES = 4096;
    public static final long MAX_BYTES = 256L * 1024 * 1024;

    public static boolean portable(String value) {
        if (value == null || value.isEmpty() || value.startsWith(".") || value.endsWith(".")
                || value.getBytes(StandardCharsets.UTF_8).length > 180
                || !Normalizer.isNormalized(value, Normalizer.Form.NFKC)
                || Character.isWhitespace(value.charAt(0))
                || Character.isWhitespace(value.charAt(value.length() - 1))) return false;
        String stem = value.split("\\.", 2)[0].trim().toLowerCase(Locale.ROOT);
        if (stem.matches("con|prn|aux|nul|com[1-9]|lpt[1-9]")) return false;
        for (int i = 0; i < value.length();) {
            int code = value.codePointAt(i), category = Character.getType(code);
            if ("\\/:*?\"<>|".indexOf(code) >= 0 || category == Character.CONTROL
                    || category == Character.FORMAT || category == Character.SURROGATE
                    || category == Character.PRIVATE_USE || category == Character.UNASSIGNED
                    || category == Character.LINE_SEPARATOR || category == Character.PARAGRAPH_SEPARATOR) {
                return false;
            }
            i += Character.charCount(code);
        }
        return true;
    }

    public static boolean permitted(String path) {
        if (!path.startsWith(BASE) || path.getBytes(StandardCharsets.UTF_8).length > 1024) return false;
        String[] parts = path.substring(BASE.length()).split("/", -1);
        if (parts.length > 17 || !parts[0].matches("Download|Pictures|DCIM|Documents")) return false;
        for (String part : parts) {
            if (!portable(part) || "android".equalsIgnoreCase(part)) return false;
        }
        return true;
    }

    public static String name(String value) throws IOException {
        if (!portable(value)) throw new IOException();
        return value;
    }

    public static String numbered(String original, int index) throws IOException {
        if (index == 0) return name(original);
        int dot = original.lastIndexOf('.');
        String stem = dot < 0 ? original : original.substring(0, dot);
        String suffix = " (" + index + ")";
        if (dot > 0 && (suffix + original.substring(dot)).getBytes(StandardCharsets.UTF_8).length < 180) {
            suffix += original.substring(dot);
        } else {
            stem = original;
        }
        while ((stem + suffix).getBytes(StandardCharsets.UTF_8).length > 180) {
            stem = stem.substring(0, stem.offsetByCodePoints(stem.length(), -1));
        }
        return name(stem.trim() + suffix);
    }

    /** Does not accept a cloud URI, another user, or a document outside a selected subtree. */
    public static String treePath(String documentId) throws IOException {
        if (!documentId.startsWith("primary:")) throw new IOException();
        String path = BASE + documentId.substring("primary:".length());
        if (!permitted(path)) throw new IOException();
        return path;
    }

    public static String documentId(String path) throws IOException {
        if (!permitted(path)) throw new IOException();
        return "primary:" + path.substring(BASE.length());
    }

    public static boolean within(String folder, String grant) {
        return permitted(folder) && permitted(grant)
                && (folder.equals(grant) || folder.startsWith(grant + "/"));
    }
}
