// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.content.ContentUris;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.provider.MediaStore.MediaColumns;
import io.naiwa.share.FolderProtocol;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.security.MessageDigest;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.BooleanSupplier;
import org.json.JSONObject;

/** Separate, mutually exclusive single-file and explicitly scoped directory grants. */
final class Transfers {
    private static final int LIMIT = 32 * 1024 * 1024;
    private static final long TTL = 90_000L;
    private static final String DOWNLOAD = Environment.DIRECTORY_DOWNLOADS + "/NaiWa/";
    private static final Object PUBLISH_LOCK = new Object();
    private final MirrorService owner;
    final ScopedFolders folders;
    private final AtomicBoolean busy = new AtomicBoolean();
    private long expires;
    private boolean receive;
    private Uri selected;

    Transfers(MirrorService service) {
        owner = service;
        folders = new ScopedFolders(service);
    }

    synchronized void arm() {
        selected = null;
        receive = true;
        expires = SystemClock.elapsedRealtime() + TTL;
    }

    synchronized void offer(Uri value) throws IOException {
        ScopedFolders.single(value);
        receive = false;
        selected = value;
        expires = SystemClock.elapsedRealtime() + TTL;
    }

    synchronized void cancel() {
        folders.revoke();
        clearSingle();
    }

    private void clearSingle() {
        selected = null;
        receive = false;
        expires = 0;
    }

    private synchronized Uri consume(boolean incoming) throws IOException {
        if (SystemClock.elapsedRealtime() >= expires || !owner.usable() || incoming != receive
                || (!incoming && selected == null)) throw new IOException();
        Uri source = selected;
        clearSingle();
        return source;
    }

    void directory(DataInputStream in, DataOutputStream out, BooleanSupplier connected) throws Exception {
        if (!busy.compareAndSet(false, true)) {
            Wire.write(out, receipt().put("ok", false).toString());
            return;
        }
        try {
            Wire.write(out, receipt().toString());
            FolderProtocol.serve(path -> folders.open(path, connected), in, out);
        } finally { busy.set(false); }
    }

    void run(JSONObject request, DataInputStream input, DataOutputStream output) throws Exception {
        if (!busy.compareAndSet(false, true)) throw new IOException();
        try {
            if ("get".equals(request.getString("op"))) {
                pull(consume(false), output);
            } else {
                String name = request.getString("name"), hash = request.getString("sha256");
                long bytes = request.getLong("size");
                if (!Wire.portable(name) || !hash.matches("[a-f0-9]{64}") || bytes <= 0
                        || bytes > LIMIT) throw new IOException();
                consume(true);
                push(name, hash, bytes, input, output);
            }
        } finally { busy.set(false); }
    }

    private static JSONObject receipt() throws Exception {
        return new JSONObject().put("v", 1).put("seq", 1).put("ok", true);
    }

    private SharedPreferences journal() {
        return owner.getSharedPreferences("pending-download", Context.MODE_PRIVATE);
    }

    /** Only the exact, still-pending row created by this app is eligible for recovery. */
    void recover() throws IOException {
        synchronized (PUBLISH_LOCK) { recoverLocked(); }
    }

    private int dropPending(Uri target) {
        String filter = MediaColumns.IS_PENDING + "=1 AND " + MediaColumns.OWNER_PACKAGE_NAME
                + "=? AND " + MediaColumns.RELATIVE_PATH + "=?";
        return owner.getContentResolver().delete(target, filter, new String[]{owner.getPackageName(), DOWNLOAD});
    }

    private void recoverLocked() throws IOException {
        long id = journal().getLong("row", -1);
        if (id < 0) return;
        ContentResolver resolver = owner.getContentResolver();
        Uri target = ContentUris.withAppendedId(MediaStore.Downloads.EXTERNAL_CONTENT_URI, id);
        String[] columns = {MediaColumns.IS_PENDING, MediaColumns.OWNER_PACKAGE_NAME, MediaColumns.RELATIVE_PATH};
        try (Cursor record = resolver.query(target, columns, null, null, null)) {
            if (record == null) throw new IOException();
            if (record.moveToFirst() && record.getInt(0) == 1
                    && owner.getPackageName().equals(record.getString(1)) && DOWNLOAD.equals(record.getString(2))) {
                if (dropPending(target) != 1) throw new IOException();
            }
        }
        if (!journal().edit().remove("row").commit()) throw new IOException();
    }

    private RandomAccessFile temporary() throws IOException {
        File name = File.createTempFile("transfer-", ".tmp", owner.getCacheDir());
        RandomAccessFile file = new RandomAccessFile(name, "rw");
        if (!name.delete()) {
            file.close();
            throw new IOException();
        }
        return file;
    }

    private void pull(Uri source, DataOutputStream output) throws Exception {
        // Unlink first. The private scratch file disappears even if the process is killed.
        try (RandomAccessFile file = temporary()) {
            byte[] buffer = new byte[32 * 1024];
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            long size = 0;
            try (InputStream in = owner.getContentResolver().openInputStream(source)) {
                int count;
                while ((count = in.read(buffer)) != -1) {
                    size += count;
                    if (count == 0 || size > LIMIT || !owner.usable()) throw new IOException();
                    digest.update(buffer, 0, count);
                    file.write(buffer, 0, count);
                }
            }
            if (size == 0 || !owner.usable()) throw new IOException();
            Wire.write(output, receipt().put("size", size).put("sha256", Wire.hex(digest.digest())).toString());
            file.seek(0);
            int count;
            while ((count = file.read(buffer)) != -1) {
                if (!owner.usable()) throw new IOException();
                output.write(buffer, 0, count);
            }
            output.flush();
        }
    }

    private void push(String name, String hash, long bytes, DataInputStream input,
                      DataOutputStream output) throws Exception {
        recover();
        try (RandomAccessFile scratch = temporary()) {
            Wire.write(output, receipt().put("ready", true).toString());
            byte[] buffer = new byte[32 * 1024];
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            for (long left = bytes; left > 0;) {
                int count = input.read(buffer, 0, (int) Math.min(left, buffer.length));
                if (count <= 0 || !owner.usable()) throw new IOException();
                digest.update(buffer, 0, count);
                scratch.write(buffer, 0, count);
                left -= count;
            }
            if (!hash.equals(Wire.hex(digest.digest())) || !owner.usable()) throw new IOException();
            scratch.seek(0);
            synchronized (PUBLISH_LOCK) {
                if (!owner.usable()) throw new IOException();
                publish(name, hash, bytes, scratch);
            }
        }
        Wire.write(output, receipt().put("sha256", hash).put("saved", true).toString());
    }

    private void publish(String name, String hash, long bytes, RandomAccessFile scratch) throws Exception {
        ContentResolver resolver = owner.getContentResolver();
        ContentValues values = new ContentValues();
        values.put(MediaColumns.DISPLAY_NAME, name);
        values.put(MediaColumns.RELATIVE_PATH, DOWNLOAD);
        values.put(MediaColumns.MIME_TYPE, "application/octet-stream");
        values.put(MediaColumns.IS_PENDING, 1);
        Uri target = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
        if (target == null) throw new IOException();
        boolean published = false;
        try {
            if (!journal().edit().putLong("row", ContentUris.parseId(target)).commit()) throw new IOException();
            byte[] buffer = new byte[32 * 1024];
            try (OutputStream stream = resolver.openOutputStream(target, "w")) {
                for (long left = bytes; left > 0;) {
                    int count = scratch.read(buffer, 0, (int) Math.min(left, buffer.length));
                    if (count <= 0 || !owner.usable()) throw new IOException();
                    stream.write(buffer, 0, count);
                    left -= count;
                }
            }
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            long size = 0;
            try (InputStream verify = resolver.openInputStream(target)) {
                int count;
                while ((count = verify.read(buffer)) != -1) {
                    size += count;
                    if (count == 0 || size > bytes) throw new IOException();
                    digest.update(buffer, 0, count);
                }
            }
            if (size != bytes || !hash.equals(Wire.hex(digest.digest())) || !owner.usable()) {
                throw new IOException();
            }
            values.clear();
            values.put(MediaColumns.IS_PENDING, 0);
            if (resolver.update(target, values, null, null) != 1) throw new IOException();
            published = true;
        } finally {
            if (published || dropPending(target) == 1) {
                journal().edit().remove("row").commit();
            }
        }
    }
}
