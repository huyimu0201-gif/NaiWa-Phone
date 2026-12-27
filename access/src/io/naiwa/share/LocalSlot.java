// SPDX-License-Identifier: Apache-2.0
package io.naiwa.share;

import android.os.ParcelFileDescriptor;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import java.io.FileDescriptor;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.UUID;

/** Exclusively created descriptor. An unlinked scratch file is discarded even on disconnect. */
public final class LocalSlot implements FolderProtocol.Slot {
    private final ParcelFileDescriptor file;
    private final String path, name;
    private boolean published;

    private LocalSlot(ParcelFileDescriptor file, String path, String name) {
        this.file = file;
        this.path = path;
        this.name = name;
    }

    public static ParcelFileDescriptor open(String path, int flags) throws Exception {
        FileDescriptor fd = Os.open(path, flags | OsConstants.O_NOFOLLOW
                | OsConstants.O_CLOEXEC | OsConstants.O_NONBLOCK, 0600);
        try { return ParcelFileDescriptor.dup(fd); }
        finally { Os.close(fd); }
    }

    public static LocalSlot scratch(String parent) throws Exception {
        String path = parent + "/.naiwa-" + UUID.randomUUID() + ".part";
        ParcelFileDescriptor fd = open(path, OsConstants.O_RDWR | OsConstants.O_CREAT | OsConstants.O_EXCL);
        try {
            if (!same(fd, path)) throw new IOException();
            Os.remove(path);
            return new LocalSlot(fd, null, null);
        } catch (Exception error) {
            fd.close();
            throw error;
        }
    }

    public static LocalSlot create(String parent, String original) throws Exception {
        for (int index = 0; index < 1000; index++) {
            String name = FolderRules.numbered(original, index);
            String path = parent + "/" + name;
            try {
                return new LocalSlot(open(path, OsConstants.O_RDWR | OsConstants.O_CREAT
                        | OsConstants.O_EXCL), path, name);
            } catch (ErrnoException occupied) {
                if (occupied.errno != OsConstants.EEXIST) throw occupied;
            }
        }
        throw new IOException();
    }

    public static boolean same(ParcelFileDescriptor fd, String path) throws Exception {
        StructStat actual = Os.fstat(fd.getFileDescriptor()), current = Os.lstat(path);
        return OsConstants.S_ISREG(actual.st_mode) && OsConstants.S_ISREG(current.st_mode)
                && current.st_nlink == 1 && actual.st_dev == current.st_dev && actual.st_ino == current.st_ino;
    }

    @Override public OutputStream output() throws Exception {
        if (path != null && !same(file, path)) throw new IOException();
        return new ParcelFileDescriptor.AutoCloseOutputStream(file.dup());
    }

    @Override public InputStream input() throws Exception {
        Os.fsync(file.getFileDescriptor());
        Os.lseek(file.getFileDescriptor(), 0, OsConstants.SEEK_SET);
        return new ParcelFileDescriptor.AutoCloseInputStream(file.dup());
    }

    @Override public String publish() throws Exception {
        if (path == null || !same(file, path)) throw new IOException();
        published = true;
        return name;
    }

    @Override public void close() throws Exception {
        try {
            if (path != null && !published && same(file, path)) Os.remove(path);
        } finally { file.close(); }
    }
}
