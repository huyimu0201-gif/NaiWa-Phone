// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import io.naiwa.share.OwnerIme;

/** No storage, queryable data or URI grants. Only an authorized Android shell. */
public final class OwnerInput extends ContentProvider {
    @Override public boolean onCreate() { return true; }

    @Override public Bundle call(String method, String arg, Bundle data) {
        if (Binder.getCallingUid() != 2000 || arg != null) throw new SecurityException();
        getContext().enforceCallingPermission("android.permission.DUMP", "Shell only");
        Bundle result = new Bundle();
        if ("session".equals(method) && data == null) {
            result.putLong("session", DesktopKeyboard.session());
        } else if ("insert".equals(method) && data != null) {
            String pkg = data.getString("package");
            String text = data.getString("text");
            if (pkg == null || text == null) throw new SecurityException();
            result.putInt("status", DesktopKeyboard.ownerInsert(data.getLong("session"), pkg, text));
        } else throw new SecurityException();
        return result;
    }

    @Override public Cursor query(Uri u, String[] p, String s, String[] a, String o) {
        throw new UnsupportedOperationException();
    }
    @Override public String getType(Uri u) { return null; }
    @Override public Uri insert(Uri u, ContentValues v) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri u, ContentValues v, String s, String[] a) {
        throw new UnsupportedOperationException();
    }
    @Override public int delete(Uri u, String s, String[] a) { throw new UnsupportedOperationException(); }
}
