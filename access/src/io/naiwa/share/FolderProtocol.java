// SPDX-License-Identifier: Apache-2.0
package io.naiwa.share;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashSet;
import java.util.List;

/** One NWF1 operation on an explicitly opened private channel. No implicit filesystem path. */
public final class FolderProtocol {
    private static final int LIST = 1, PUSH = 2, PULL = 3;
    private static final int CHUNK = 65536;
    private FolderProtocol() {}

    public static final class DirectoryFull extends IOException {}

    public interface Mount { Directory open(String path) throws Exception; }

    public interface Directory extends AutoCloseable {
        void check() throws Exception;
        List<Entry> entries() throws Exception;
        Source source(String name) throws Exception;
        Slot scratch() throws Exception;
        Slot create(String name) throws Exception;
    }

    /** Scratch is anonymous. A new output must never replace a pre-existing document. */
    public interface Slot extends AutoCloseable {
        OutputStream output() throws Exception;
        InputStream input() throws Exception;
        String publish() throws Exception;
    }

    public static final class Entry {
        public final String name;
        public final boolean directory;
        public final long size;
        public Entry(String name, boolean directory, long size) throws IOException {
            this.name = FolderRules.name(name);
            this.directory = directory;
            if (size < 0 || size >= (1L << 53) || (directory && size != 0)) throw new IOException();
            this.size = size;
        }
    }

    public static final class Source implements AutoCloseable {
        final InputStream data;
        final long size;
        public Source(InputStream data, long size) throws IOException {
            if (data == null) throw new IOException();
            this.data = data;
            this.size = size;
        }
        @Override public void close() throws IOException { data.close(); }
    }

    private static String read(DataInputStream in, int max) throws IOException {
        int n = in.readUnsignedShort();
        if (n == 0 || n > max) throw new IOException();
        byte[] bytes = new byte[n];
        in.readFully(bytes);
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
    }

    private static void writeName(DataOutputStream out, String name) throws IOException {
        byte[] bytes = FolderRules.name(name).getBytes(StandardCharsets.UTF_8);
        out.writeShort(bytes.length);
        out.write(bytes);
    }

    private static byte[] copy(Directory folder, InputStream source, OutputStream destination,
                               long length, boolean eof) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        byte[] buffer = new byte[CHUNK];
        while (length > 0) {
            folder.check();
            int used = source.read(buffer, 0, (int) Math.min(length, buffer.length));
            if (used <= 0) throw new IOException();
            digest.update(buffer, 0, used);
            if (destination != null) destination.write(buffer, 0, used);
            length -= used;
        }
        if (eof && source.read() != -1) throw new IOException();
        folder.check();
        return digest.digest();
    }

    private static boolean size(DataOutputStream out, long length) throws IOException {
        if (length > 0 && length <= FolderRules.MAX_BYTES) return true;
        out.writeByte(2);
        out.flush();
        return false;
    }

    public static void serve(Mount mount, DataInputStream in, DataOutputStream out) throws Exception {
        boolean replied = false;
        try {
            if (in.readInt() != 0x4e574631) throw new IOException();
            int op = in.readUnsignedByte();
            String path = read(in, 1024);
            if (!FolderRules.permitted(path)) throw new IOException();
            try (Directory folder = mount.open(path)) {
                folder.check();
                if (op == LIST) {
                    List<Entry> entries = folder.entries();
                    if (entries.size() > FolderRules.MAX_ENTRIES) throw new DirectoryFull();
                    HashSet<String> names = new HashSet<>();
                    for (Entry entry : entries) {
                        if (!names.add(entry.name) || (entry.directory
                                && !FolderRules.permitted(path + "/" + entry.name))) throw new IOException();
                    }
                    folder.check();
                    replied = true;
                    out.writeByte(1);
                    out.writeShort(entries.size());
                    for (Entry entry : entries) {
                        writeName(out, entry.name);
                        out.writeByte(entry.directory ? 1 : 0);
                        out.writeLong(entry.size);
                    }
                } else if (op == PULL) {
                    String name = FolderRules.name(read(in, 180));
                    try (Source source = folder.source(name)) {
                        replied = true;
                        if (!size(out, source.size)) return;
                        out.writeByte(1);
                        out.writeLong(source.size);
                        out.write(copy(folder, source.data, out, source.size, true));
                    }
                } else if (op == PUSH) {
                    String name = FolderRules.name(read(in, 180));
                    long length = in.readLong();
                    if (!size(out, length)) return;
                    try (Slot scratch = folder.scratch()) {
                        replied = true;
                        out.writeByte(1);
                        out.flush();
                        byte[] digest;
                        try (OutputStream temp = scratch.output()) {
                            digest = copy(folder, in, temp, length, false);
                        }
                        byte[] commit = new byte[32];
                        in.readFully(commit);
                        if (!MessageDigest.isEqual(commit, digest)) throw new IOException();
                        folder.check();
                        try (Slot target = folder.create(name)) {
                            try (InputStream source = scratch.input(); OutputStream dest = target.output()) {
                                if (!MessageDigest.isEqual(copy(folder, source, dest, length, true), digest)) {
                                    throw new IOException();
                                }
                            }
                            try (InputStream verify = target.input()) {
                                if (!MessageDigest.isEqual(copy(folder, verify, null, length, true), digest)) {
                                    throw new IOException();
                                }
                            }
                            folder.check();
                            String actual = target.publish();
                            out.writeByte(1);
                            writeName(out, actual);
                            out.write(digest);
                        }
                    }
                } else throw new IOException();
                out.flush();
            }
        } catch (Exception failure) {
            // No peer-controlled text or internal path is echoed. After a partial response,
            // disconnect instead of sending a second receipt or permitting a retry.
            if (replied) throw failure;
            out.writeByte(failure instanceof DirectoryFull ? 3 : 0);
            out.flush();
        }
    }
}
