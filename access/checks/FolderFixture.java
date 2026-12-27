// SPDX-License-Identifier: Apache-2.0
package io.naiwa.share;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** JVM-only fake storage under the production Android NWF1 framing and validation code. */
public final class FolderFixture {
    private final Map<String, Map<String, byte[]>> folders = new HashMap<>();

    private static void check(boolean value) {
        if (!value) throw new AssertionError();
    }

    private static void boundaries() throws Exception {
        for (String bad : new String[]{"", "/sdcard/", "/sdcard/DCIM/.", "/sdcard/Download//x",
                "/sdcard/Android/data", "/sdcard/DCIM/ANDROID/data", "/sdcard/DownloadLink",
                "/sdcard/Download/../Pictures", "/sdcard/Download/secret\\folder",
                "/sdcard/Documents/\uff0e\uff0e", "/sdcard/Download/a\u202eb", "/proc/self",
                "/sdcard/DCIM/COM1.txt", "/sdcard/DCIM/x:stream"}) check(!FolderRules.permitted(bad));
        check(FolderRules.within("/sdcard/Pictures/相册", "/sdcard/Pictures"));
        check(!FolderRules.within("/sdcard/Pictures/相册2", "/sdcard/Pictures/相册"));
        check(!FolderRules.within("/sdcard/Download/../../Android/data", "/sdcard/Download"));
        check(FolderRules.treePath("primary:Documents/测试").equals("/sdcard/Documents/测试"));
        check(FolderRules.documentId("/sdcard/Download/手稿").equals("primary:Download/手稿"));
        for (String bad : new String[]{"raw:Download/Doc", "home:Documents", "primary:Android/data",
                "primary:Download/../Android/obb", "primary:/Documents", "primary:Download/"}) {
            try {
                FolderRules.treePath(bad);
                throw new AssertionError();
            } catch (IOException expected) {}
        }
        check(FolderRules.numbered("笔记.txt", 12).equals("笔记 (12).txt"));
    }

    private FolderProtocol.Directory open(String path) throws Exception {
        check(FolderRules.permitted(path));
        if (path.endsWith("/denied")) throw new IOException();
        Map<String, byte[]> storage = folders.computeIfAbsent(path, p -> new HashMap<>());
        return new FolderProtocol.Directory() {
            @Override public void check() {}
            @Override public void close() {}
            @Override public List<FolderProtocol.Entry> entries() throws Exception {
                if (path.endsWith("/too-many")) throw new FolderProtocol.DirectoryFull();
                List<FolderProtocol.Entry> rows = new ArrayList<>();
                rows.add(new FolderProtocol.Entry("示例", true, 0));
                for (Map.Entry<String, byte[]> item : storage.entrySet()) {
                    rows.add(new FolderProtocol.Entry(item.getKey(), false, item.getValue().length));
                }
                return rows;
            }
            @Override public FolderProtocol.Source source(String name) throws Exception {
                if (name.equals("large")) {
                    return new FolderProtocol.Source(new ByteArrayInputStream(new byte[0]),
                            FolderRules.MAX_BYTES + 1);
                }
                byte[] value = storage.get(name);
                if (value == null) throw new IOException();
                return new FolderProtocol.Source(new ByteArrayInputStream(value), value.length);
            }
            @Override public FolderProtocol.Slot scratch() { return slot(null); }
            @Override public FolderProtocol.Slot create(String name) { return slot(name); }
            private FolderProtocol.Slot slot(String desired) {
                return new FolderProtocol.Slot() {
                    final ByteArrayOutputStream content = new ByteArrayOutputStream();
                    @Override public OutputStream output() { return content; }
                    @Override public InputStream input() {
                        byte[] data = content.toByteArray();
                        if ("bad-readback".equals(desired)) data[0] ^= 1;
                        return new ByteArrayInputStream(data);
                    }
                    @Override public String publish() throws Exception {
                        FolderFixture.check(desired != null);
                        String name = desired;
                        for (int i = 1; storage.containsKey(name); i++) name = FolderRules.numbered(desired, i);
                        storage.put(name, content.toByteArray());
                        return name;
                    }
                    @Override public void close() {}
                };
            }
        };
    }

    public void serve(Socket client) throws Exception {
        client.setSoTimeout(5000);
        try {
            FolderProtocol.serve(this::open,
                    new DataInputStream(client.getInputStream()), new DataOutputStream(client.getOutputStream()));
        } catch (IOException expected) {
            // Interrupted transfers deliberately close without a second response.
        }
    }

    public static void main(String[] args) throws Exception {
        boundaries();
        FolderFixture fixture = new FolderFixture();
        try (ServerSocket listener = new ServerSocket()) {
            listener.bind(new InetSocketAddress("127.0.0.1", 0));
            listener.setSoTimeout(15000);
            System.out.println(listener.getLocalPort());
            System.out.flush();
            for (int n = Integer.parseInt(args[0]); n > 0; n--) {
                try (Socket client = listener.accept()) { fixture.serve(client); }
            }
        }
    }
}
