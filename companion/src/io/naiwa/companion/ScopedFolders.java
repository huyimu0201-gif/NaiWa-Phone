// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.content.ContentResolver;
import android.content.ContentUris;
import android.content.ContentValues;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;
import android.provider.MediaStore;
import android.provider.MediaStore.MediaColumns;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import android.webkit.MimeTypeMap;
import io.naiwa.share.FolderProtocol;
import io.naiwa.share.FolderRules;
import io.naiwa.share.LocalSlot;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.BooleanSupplier;

/** Foreground-only SAF grants. No general storage permission or persistent tree grant. */
final class ScopedFolders {
    private static final String AUTHORITY = "com.android.externalstorage.documents";
    private static final String DOWNLOAD = "Download/";
    private static final Uri DOWNLOADS = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
    private static final String OWN = MediaColumns.OWNER_PACKAGE_NAME + "=? AND "
            + MediaColumns.RELATIVE_PATH + "=? AND " + MediaColumns.IS_PENDING + "=";
    private final MirrorService owner;
    private final Map<String, Uri> trees = new LinkedHashMap<>();
    private boolean downloads;
    private volatile long revision;

    ScopedFolders(MirrorService owner) { this.owner = owner; }

    private static void provider(Uri value) throws IOException {
        if (!"content".equals(value.getScheme()) || !AUTHORITY.equals(value.getAuthority())
                || value.getQuery() != null || value.getFragment() != null) throw new IOException();
    }

    static String single(Uri document) throws IOException {
        provider(document);
        List<String> parts = document.getPathSegments();
        if (parts.size() != 2 || !"document".equals(parts.get(0))) throw new IOException();
        String id = DocumentsContract.getDocumentId(document);
        int slash = id.lastIndexOf('/');
        if (slash < 0) throw new IOException();
        FolderRules.treePath(id.substring(0, slash));
        return FolderRules.name(id.substring(slash + 1));
    }

    synchronized void grant(Uri tree, int flags) throws IOException {
        provider(tree);
        int required = Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION;
        if (!owner.usable() || (flags & required) != required || !DocumentsContract.isTreeUri(tree)
                || tree.getPathSegments().size() != 2) throw new IOException();
        String path = FolderRules.treePath(DocumentsContract.getTreeDocumentId(tree));
        if (!trees.containsKey(path) && trees.size() >= 8) throw new IOException();
        trees.put(path, tree);
        revision++;
    }

    synchronized void allowDownloads() throws IOException {
        if (!owner.usable()) throw new IOException();
        downloads = true;
        revision++;
    }

    synchronized void revoke() {
        revision++;
        trees.clear();
        downloads = false;
    }

    synchronized String summary() {
        List<String> items = new ArrayList<>(trees.keySet());
        if (downloads) items.add("/sdcard/Download（仅本应用下载项）");
        return items.isEmpty() ? "尚未共享目录" : "本次共享\n" + String.join("\n", items);
    }

    synchronized FolderProtocol.Directory open(String path, BooleanSupplier connected) throws Exception {
        if (!FolderRules.permitted(path) || !connected.getAsBoolean()) throw new IOException();
        Map<String, FolderProtocol.Entry> children = new LinkedHashMap<>();
        Uri selected = null;
        int depth = 0;
        for (Map.Entry<String, Uri> grant : trees.entrySet()) {
            String granted = grant.getKey();
            if (FolderRules.within(path, granted) && granted.length() > depth) {
                selected = grant.getValue();
                depth = granted.length();
            } else if (granted.startsWith(path + "/")) {
                // Show only the next component of an explicitly chosen subtree.
                String child = granted.substring(path.length() + 1).split("/", 2)[0];
                children.put(child, new FolderProtocol.Entry(child, true, 0));
            }
        }
        boolean media = selected == null && downloads && path.equals(FolderRules.DOWNLOAD);
        if (selected == null && !media && children.isEmpty()) throw new IOException();
        return new Shared(path, selected, media, children, connected);
    }

    private final class Shared implements FolderProtocol.Directory {
        final String path, id;
        final Uri tree;
        final boolean media;
        final Map<String, FolderProtocol.Entry> children;
        final BooleanSupplier connected;
        final long version = revision;
        final ContentResolver resolver = owner.getContentResolver();
        final String[] ownArgs = {owner.getPackageName(), DOWNLOAD};

        Shared(String path, Uri tree, boolean media, Map<String, FolderProtocol.Entry> children,
               BooleanSupplier connected) throws Exception {
            this.path = path;
            this.tree = tree;
            this.media = media;
            this.children = children;
            this.connected = connected;
            id = FolderRules.documentId(path);
        }

        @Override public void check() throws IOException {
            if (version != revision || !owner.usable() || !connected.getAsBoolean()) throw new IOException();
        }

        private String childName(Uri document) throws IOException {
            provider(document);
            if (!DocumentsContract.getTreeDocumentId(tree).equals(DocumentsContract.getTreeDocumentId(document))) {
                throw new IOException();
            }
            String doc = DocumentsContract.getDocumentId(document);
            if (!doc.startsWith(id + "/")) throw new IOException();
            return FolderRules.name(doc.substring(id.length() + 1));
        }

        private Map<String, Uri> scan(Map<String, FolderProtocol.Entry> rows) throws Exception {
            check();
            Map<String, Uri> sources = new LinkedHashMap<>();
            if (tree == null && !media) return sources;
            String[] columns = media
                    ? new String[]{MediaColumns._ID, MediaColumns.DISPLAY_NAME, MediaColumns.SIZE}
                    : new String[]{Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME,
                            Document.COLUMN_SIZE, Document.COLUMN_MIME_TYPE, Document.COLUMN_FLAGS};
            Uri listing = media ? DOWNLOADS : DocumentsContract.buildChildDocumentsUriUsingTree(tree, id);
            try (Cursor cursor = resolver.query(listing, columns, media ? OWN + "0" : null,
                    media ? ownArgs : null, null)) {
                if (cursor == null) throw new IOException();
                while (cursor.moveToNext()) {
                    if ((cursor.getPosition() & 127) == 0) check();
                    String name = cursor.getString(1);
                    if (!FolderRules.portable(name)) continue;
                    boolean directory = !media && Document.MIME_TYPE_DIR.equals(cursor.getString(3));
                    Uri child;
                    if (media) {
                        child = ContentUris.withAppendedId(DOWNLOADS, cursor.getLong(0));
                    } else {
                        String actualId = cursor.getString(0);
                        if (!(id + "/" + name).equals(actualId)
                                || (cursor.getInt(4) & Document.FLAG_VIRTUAL_DOCUMENT) != 0) continue;
                        child = DocumentsContract.buildDocumentUriUsingTree(tree, actualId);
                        if (!name.equals(childName(child))) throw new IOException();
                    }
                    if (directory && !FolderRules.permitted(path + "/" + name)) continue;
                    long size = directory || cursor.isNull(2) ? 0 : cursor.getLong(2);
                    if (rows.put(name, new FolderProtocol.Entry(name, directory, size)) != null) {
                        throw new IOException();
                    }
                    if (rows.size() > FolderRules.MAX_ENTRIES) throw new FolderProtocol.DirectoryFull();
                    if (!directory) sources.put(name, child);
                }
            }
            check();
            return sources;
        }

        @Override public List<FolderProtocol.Entry> entries() throws Exception {
            Map<String, FolderProtocol.Entry> rows = new LinkedHashMap<>();
            if (tree == null) rows.putAll(children);
            scan(rows);
            return new ArrayList<>(rows.values());
        }

        @Override public FolderProtocol.Source source(String name) throws Exception {
            Uri document = scan(new LinkedHashMap<>()).get(FolderRules.name(name));
            if (document == null) throw new IOException();
            ParcelFileDescriptor file = resolver.openFileDescriptor(document, "r");
            if (file == null) throw new IOException();
            try {
                StructStat info = regular(file);
                check();
                return new FolderProtocol.Source(new ParcelFileDescriptor.AutoCloseInputStream(file), info.st_size);
            } catch (Exception failure) {
                file.close();
                throw failure;
            }
        }

        @Override public FolderProtocol.Slot scratch() throws Exception {
            if (tree == null && !media) throw new IOException();
            check();
            return LocalSlot.scratch(owner.getCacheDir().getAbsolutePath());
        }

        private String downloadName(Uri target, boolean pending) throws IOException {
            try (Cursor row = resolver.query(target, new String[]{MediaColumns.DISPLAY_NAME},
                    OWN + (pending ? "1" : "0"), ownArgs, null)) {
                if (row == null || !row.moveToFirst()) throw new IOException();
                return FolderRules.name(row.getString(0));
            }
        }

        @Override public FolderProtocol.Slot create(String name) throws Exception {
            if (tree == null && !media) throw new IOException();
            Map<String, FolderProtocol.Entry> before = new LinkedHashMap<>();
            scan(before);
            if (before.size() >= FolderRules.MAX_ENTRIES) throw new FolderProtocol.DirectoryFull();
            String candidate = FolderRules.name(name);
            for (int next = 1; before.containsKey(candidate); next++) {
                candidate = FolderRules.numbered(name, next);
            }
            check();
            Uri target;
            if (media) {
                ContentValues values = new ContentValues();
                values.put(MediaColumns.DISPLAY_NAME, candidate);
                values.put(MediaColumns.RELATIVE_PATH, DOWNLOAD);
                values.put(MediaColumns.MIME_TYPE, mime(candidate));
                values.put(MediaColumns.IS_PENDING, 1);
                target = resolver.insert(DOWNLOADS, values);
            } else {
                target = DocumentsContract.createDocument(resolver,
                        DocumentsContract.buildDocumentUriUsingTree(tree, id), mime(candidate), candidate);
            }
            if (target == null) throw new IOException();
            ParcelFileDescriptor fd = null;
            try {
                String actual = media ? downloadName(target, true) : childName(target);
                if (before.containsKey(actual)) throw new IOException();
                // Never use "w" or "rwt": only a new, empty, regular file may receive bytes.
                fd = resolver.openFileDescriptor(target, "rw");
                if (fd == null) throw new IOException();
                if (regular(fd).st_size != 0) throw new IOException();
                return new DocumentSlot(target, actual, fd);
            } catch (Exception failure) {
                if (fd != null) fd.close();
                if (media) resolver.delete(target, OWN + "1", ownArgs);
                throw failure;
            }
        }

        @Override public void close() {}

        private final class DocumentSlot implements FolderProtocol.Slot {
            private final Uri document;
            private final String name;
            private final ParcelFileDescriptor fd;
            private boolean published;

            DocumentSlot(Uri document, String name, ParcelFileDescriptor fd) {
                this.document = document;
                this.name = name;
                this.fd = fd;
            }

            private boolean same() throws Exception {
                try (ParcelFileDescriptor current = resolver.openFileDescriptor(document, "r")) {
                    if (current == null) return false;
                    StructStat left = regular(fd), right = regular(current);
                    return left.st_dev == right.st_dev && left.st_ino == right.st_ino;
                }
            }

            @Override public OutputStream output() throws Exception {
                check();
                if (regular(fd).st_size != 0) throw new IOException();
                return new ParcelFileDescriptor.AutoCloseOutputStream(fd.dup());
            }

            @Override public InputStream input() throws Exception {
                Os.fsync(fd.getFileDescriptor());
                Os.lseek(fd.getFileDescriptor(), 0, OsConstants.SEEK_SET);
                return new ParcelFileDescriptor.AutoCloseInputStream(fd.dup());
            }

            @Override public String publish() throws Exception {
                if (!same()) throw new IOException();
                check();
                if (media) {
                    ContentValues values = new ContentValues();
                    values.put(MediaColumns.IS_PENDING, 0);
                    if (resolver.update(document, values, OWN + "1", ownArgs) != 1) throw new IOException();
                }
                published = true;
                // MediaStore may resolve a race with another app by renaming on publication.
                return media ? downloadName(document, false) : name;
            }

            @Override public void close() throws Exception {
                try {
                    if (!published && same()) {
                        if (media) resolver.delete(document, OWN + "1", ownArgs);
                        else DocumentsContract.deleteDocument(resolver, document);
                    }
                } finally { fd.close(); }
            }
        }
    }

    private static StructStat regular(ParcelFileDescriptor file) throws Exception {
        StructStat info = Os.fstat(file.getFileDescriptor());
        if (!OsConstants.S_ISREG(info.st_mode) || info.st_nlink != 1) throw new IOException();
        return info;
    }

    private static String mime(String value) {
        int dot = value.lastIndexOf('.');
        String ext = dot < 0 ? "" : value.substring(dot + 1).toLowerCase(Locale.ROOT);
        String type = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
        return type == null ? "application/octet-stream" : type;
    }
}
