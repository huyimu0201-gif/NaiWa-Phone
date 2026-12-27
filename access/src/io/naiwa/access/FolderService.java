// SPDX-License-Identifier: Apache-2.0
package io.naiwa.access;

import android.os.ParcelFileDescriptor;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import io.naiwa.share.FolderProtocol;
import io.naiwa.share.FolderRules;
import io.naiwa.share.LocalSlot;
import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/** One operation over the selected ADB transport. Only /sdcard itself may be a system alias. */
public final class FolderService implements FolderProtocol.Directory {
    private final String path;
    private final String reference;
    private final String canonical;
    private final ParcelFileDescriptor directory;

    private static String reference(ParcelFileDescriptor folder) {
        return "/proc/self/fd/" + folder.getFd();
    }

    private FolderService(String path) throws Exception {
        if (!FolderRules.permitted(path)) throw new IOException();
        this.path = path;
        String root = new File("/sdcard").getCanonicalPath();
        if (!root.matches("/storage/emulated/[0-9]+")) throw new IOException();
        ParcelFileDescriptor parent = LocalSlot.open(root, OsConstants.O_RDONLY);
        try {
            long device = Os.fstat(parent.getFileDescriptor()).st_dev;
            String expected = root;
            // Resolve exactly one validated child at a time, relative to the pinned descriptor.
            for (String part : path.substring(FolderRules.BASE.length()).split("/")) {
                String next = reference(parent) + "/" + part;
                expected += "/" + part;
                if (!OsConstants.S_ISDIR(Os.lstat(next).st_mode)) throw new IOException();
                ParcelFileDescriptor child = LocalSlot.open(next, OsConstants.O_RDONLY);
                parent.close();
                parent = child;
                StructStat actual = Os.fstat(parent.getFileDescriptor());
                if (actual.st_dev != device || !OsConstants.S_ISDIR(actual.st_mode)
                        || !expected.equals(Os.readlink(reference(parent)))) throw new IOException();
            }
            directory = parent;
            canonical = expected;
            reference = reference(directory);
        } catch (Exception error) {
            parent.close();
            throw error;
        }
    }

    @Override public void check() throws Exception {
        if (!canonical.equals(Os.readlink(reference))) throw new IOException();
    }

    @Override public List<FolderProtocol.Entry> entries() throws Exception {
        List<FolderProtocol.Entry> rows = new ArrayList<>();
        String[] names = new File(reference).list();
        if (names == null) throw new IOException();
        for (String name : names) {
            if (!FolderRules.portable(name)) continue;
            StructStat info;
            try { info = Os.lstat(reference + "/" + name); }
            catch (ErrnoException gone) {
                if (gone.errno == OsConstants.ENOENT) continue;
                throw gone;
            }
            if (OsConstants.S_ISDIR(info.st_mode) && FolderRules.permitted(path + "/" + name)) {
                rows.add(new FolderProtocol.Entry(name, true, 0));
            } else if (OsConstants.S_ISREG(info.st_mode) && info.st_nlink == 1) {
                rows.add(new FolderProtocol.Entry(name, false, info.st_size));
            }
            if (rows.size() > FolderRules.MAX_ENTRIES) throw new FolderProtocol.DirectoryFull();
        }
        return rows;
    }

    @Override public FolderProtocol.Source source(String name) throws Exception {
        String file = reference + "/" + FolderRules.name(name);
        if (!OsConstants.S_ISREG(Os.lstat(file).st_mode)) throw new IOException();
        ParcelFileDescriptor fd = LocalSlot.open(file, OsConstants.O_RDONLY);
        try {
            if (!LocalSlot.same(fd, file)
                    || !(canonical + "/" + name).equals(Os.readlink(reference(fd)))) throw new IOException();
            long length = Os.fstat(fd.getFileDescriptor()).st_size;
            return new FolderProtocol.Source(new ParcelFileDescriptor.AutoCloseInputStream(fd), length);
        } catch (Exception error) {
            fd.close();
            throw error;
        }
    }

    @Override public FolderProtocol.Slot scratch() throws Exception { return LocalSlot.scratch(reference); }
    @Override public FolderProtocol.Slot create(String name) throws Exception { return LocalSlot.create(reference, name); }
    @Override public void close() throws IOException { directory.close(); }

    public static void main(String[] args) {
        try (DataInputStream input = new DataInputStream(new BufferedInputStream(
                new FileInputStream(FileDescriptor.in), 65536));
             DataOutputStream output = new DataOutputStream(new BufferedOutputStream(
                new FileOutputStream(FileDescriptor.out), 65536))) {
            FolderProtocol.serve(FolderService::new, input, output);
        } catch (Exception closed) {
            // Connection loss or an unverified path always ends this one-shot operation.
        }
    }
}
