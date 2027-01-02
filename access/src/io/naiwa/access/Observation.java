// SPDX-License-Identifier: Apache-2.0
package io.naiwa.access;

import android.app.UiAutomation;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.content.pm.ProviderInfo;
import android.os.Binder;
import android.os.IBinder;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.InputType;
import android.util.Base64;
import android.util.SparseArray;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;
import io.naiwa.share.OwnerIme;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.UUID;

/** Per-display observation with a consumed-on-attempt focus grant. */
final class Observation {
    private final Main events;
    private final UiAutomation ui;
    private Grant grant;
    private static final int MAX_NODES = 1500;

    Observation(Main events, UiAutomation ui) {
        this.events = events;
        this.ui = ui;
    }

    private static String string(CharSequence value) {
        return value == null ? "" : value.toString();
    }

    private static JSONArray box(Rect area) {
        return new JSONArray().put(area.left).put(area.top).put(area.right).put(area.bottom);
    }

    private static boolean privateField(AccessibilityNodeInfo node) {
        int type = node.getInputType();
        int kind = type & InputType.TYPE_MASK_CLASS;
        int flags = type & InputType.TYPE_MASK_VARIATION;
        return node.isPassword()
                || (kind == InputType.TYPE_CLASS_NUMBER && flags == InputType.TYPE_NUMBER_VARIATION_PASSWORD)
                || (kind == InputType.TYPE_CLASS_TEXT && (flags == InputType.TYPE_TEXT_VARIATION_PASSWORD
                || flags == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
                || flags == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD));
    }

    private static final class Focus implements TextEdit.Field {
        final int display;
        final AccessibilityNodeInfo node;
        final String value;
        final String resource;
        final int start;
        final int end;
        final int window;
        final String app;
        final Rect bounds = new Rect();
        final int inputType;
        Rect resizedSearch;
        boolean ownerInsert;

        Focus(int display, AccessibilityNodeInfo source) {
            this.display = display;
            node = AccessibilityNodeInfo.obtain(source);
            value = source.isShowingHintText() ? "" : string(source.getText());
            start = source.getTextSelectionStart();
            end = source.getTextSelectionEnd();
            window = source.getWindowId();
            app = string(source.getPackageName());
            resource = string(source.getViewIdResourceName());
            inputType = source.getInputType();
            source.getBoundsInScreen(bounds);
        }

        byte[] proof(String salt) throws Exception {
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            String identity = new JSONArray().put(salt).put(display).put(window)
                    .put(node.hashCode()).put(box(bounds)).put(app).put(resource)
                    .put(string(node.getClassName())).put(inputType)
                    .put(start).put(end).put(value).toString();
            return hash.digest(identity.getBytes(StandardCharsets.UTF_8));
        }

        @Override public boolean setText(String target) {
            Bundle args = new Bundle();
            args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, target);
            return node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args);
        }

        @Override public boolean refreshAndMatch(String target) {
            if (!node.refresh() || !node.isFocused() || !node.isEnabled() || !node.isEditable()
                    || !node.isVisibleToUser() || privateField(node) || node.getWindowId() != window
                    || !app.equals(string(node.getPackageName()))
                    || !resource.equals(string(node.getViewIdResourceName()))) return false;
            Rect area = new Rect();
            node.getBoundsInScreen(area);
            if (node.getInputType() != inputType
                    || !target.equals(node.isShowingHintText() ? "" : string(node.getText()))) {
                return false;
            }
            // SearchView adds/removes its clear button on the first/last character.
            // This is a read-back of the refreshed original node, never a focus grant.
            if (!bounds.equals(area)) {
                if ((!ownerInsert && !resource.endsWith("/search_src_text")) || area.isEmpty()
                        || bounds.left != area.left || bounds.top != area.top
                        || bounds.bottom != area.bottom
                        || Math.abs(bounds.width() - area.width()) > 2L * area.height()
                        || value.isEmpty() == target.isEmpty()
                        || value.isEmpty() != (bounds.width() > area.width())) return false;
                resizedSearch = area;
            }
            return true;
        }

        @Override public boolean atCaret(int offset) {
            return node.getTextSelectionStart() == offset && node.getTextSelectionEnd() == offset;
        }

        @Override public boolean setCaret(int offset) {
            if (resizedSearch != null || !node.getActionList().contains(
                    AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_SELECTION)) return false;
            Bundle args = new Bundle();
            args.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, offset);
            args.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, offset);
            return node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, args);
        }
    }

    // A pending edit retains neither an Android node nor its text.
    private final class Grant {
        final String ticket = UUID.randomUUID().toString();
        final String salt = UUID.randomUUID().toString();
        final long until = SystemClock.elapsedRealtime() + 3000;
        final byte[] proof;
        final int display;
        final long revision;
        final boolean focusOnly;
        final String session;
        boolean imeOnly;

        Grant(Focus focus, long revision, boolean focusOnly) throws Exception {
            this.focusOnly = focusOnly;
            display = focus.display;
            session = events.focusSession(focus.window) + ":" + focus.node.hashCode();
            proof = focus.proof(salt);
            this.revision = revision;
        }

        void check(Focus focus, long version) throws Exception {
            if (focus == null || (!focusOnly && revision != version) || SystemClock.elapsedRealtime() >= until
                    || !session.equals(events.focusSession(focus.window) + ":" + focus.node.hashCode())
                    || !MessageDigest.isEqual(proof, focus.proof(salt))) {
                throw new SecurityException();
            }
        }
    }

    private static final class Tree extends ObservationSample {
        final int display;
        boolean focusOnly;
        final JSONArray masks = new JSONArray();
        final JSONArray nodes = new JSONArray();
        final JSONArray titles = new JSONArray();
        int windowId = -1;
        boolean semantic;
        boolean activeRoot;
        boolean systemWindow;
        boolean barsOnly = true;
        JSONObject inputGuard;
        final JSONArray imeWindows = new JSONArray();
        Integer inputFocus;
        boolean ambiguousFocus;
        boolean inputObscured;
        int touchX = -1, touchY = -1;
        final LinkedHashSet<String> markers = new LinkedHashSet<>();
        final Rect screen;
        String app = "";
        boolean empty;
        int count;
        int chars;
        Focus focus;

        Tree(int display, long revision) throws Exception {
            super(revision);
            if (display < 0 || (display > 0 && Build.VERSION.SDK_INT < 30)) {
                throw new SecurityException();
            }
            this.display = display;
            Class<?> type = Class.forName("android.hardware.display.DisplayManagerGlobal");
            Object manager = type.getMethod("getInstance").invoke(null);
            Object info = type.getMethod("getDisplayInfo", int.class).invoke(manager, display);
            if (info == null) throw new SecurityException();
            Class<?> fields = info.getClass();
            int width = fields.getField("logicalWidth").getInt(info);
            int height = fields.getField("logicalHeight").getInt(info);
            if (width <= 0 || height <= 0) throw new SecurityException();
            screen = new Rect(0, 0, width, height);
        }

        @Override public void close() {
            if (focus != null) {
                focus.node.recycle();
                focus = null;
            }
        }

        void visit(AccessibilityNodeInfo node, int depth) throws Exception {
            if (++count > MAX_NODES || depth > 75 || !complete || sensitive) {
                complete = false;
                return;
            }
            Rect area = new Rect();
            node.getBoundsInScreen(area);
            // UiAutomation can return cached descendants. Refresh the actual hit
            // path and focus independently of events, including in WebViews.
            if (inputGuard != null && (node.isFocused()
                    || (touchX >= 0 && area.contains(touchX, touchY)))) {
                if (!node.refresh()) throw new SecurityException();
                node.getBoundsInScreen(area);
                if (node.isEditable() && node.getInputType() == InputType.TYPE_NULL) {
                    throw new SecurityException();
                }
            }
            if (node.getWindowId() != windowId) {
                complete = false;
                return;
            }
            if (privateField(node)) {
                sensitive = true;
                return;
            }
            if (node.isFocused()) {
                ambiguousFocus |= inputFocus != null;
                inputFocus = node.hashCode();
            }
            if (node.isVisibleToUser() && area.intersect(screen)) {
                // Traverse embedded widgets too. A descendant may be a password
                // field. Retain the provider so the gateway requires local approval.
                String owner = string(node.getPackageName());
                boolean edit = node.isEditable();
                String value = node.isShowingHintText() ? "" : string(node.getText());
                String hint = string(node.getHintText());
                String desc = string(node.getContentDescription());
                String id = string(node.getViewIdResourceName());
                if (!id.isEmpty()) markers.add(id);
                markers.add(string(node.getClassName()));
                String error = string(node.getError());
                String state = Build.VERSION.SDK_INT >= 30 ? string(node.getStateDescription()) : "";
                chars += value.length() + hint.length() + desc.length() + id.length()
                        + error.length() + state.length();
                semantic |= edit || node.isClickable() || node.isScrollable() || node.isLongClickable()
                        || !hint.isEmpty() || !desc.isEmpty() || !value.isEmpty() || !error.isEmpty()
                        || !state.isEmpty();
                if (chars > 220000 || value.length() > 16384) {
                    complete = false;
                    return;
                }
                if (edit && node.isFocused() && node.isEnabled()) {
                    if (focus != null) {
                        complete = false;
                        return;
                    }
                    focus = new Focus(display, node);
                }
                nodes.put(new JSONObject()
                        .put("package", owner.isEmpty() ? app : owner)
                        .put("text", value).put("desc", desc).put("hint", hint).put("id", id)
                        .put("class", string(node.getClassName())).put("window", node.getWindowId())
                        .put("checked", node.isChecked()).put("long_clickable", node.isLongClickable())
                        .put("error", error).put("state_description", state)
                        .put("box", box(area)).put("clickable", node.isClickable())
                        .put("selection_start", edit ? node.getTextSelectionStart() : -1)
                        .put("selection_end", edit ? node.getTextSelectionEnd() : -1)
                        .put("editable", edit).put("enabled", node.isEnabled())
                        .put("focusable", node.isFocusable()).put("interactive", NodeActions.interactive(node))
                        .put("focused", node.isFocused()).put("password", false)
                        .put("selected", node.isSelected() || node.isChecked())
                        .put("scrollable", node.isScrollable()).put("inputType", node.getInputType()));
            }
            if (focusOnly) return;
            int size = node.getChildCount();
            if (size > MAX_NODES) complete = false;
            for (int i = 0; i < size && complete && !sensitive; ++i) {
                AccessibilityNodeInfo child = node.getChild(i);
                if (child == null) {
                    complete = false;
                    break;
                }
                try {
                    visit(child, depth + 1);
                } finally {
                    child.recycle();
                }
            }
        }

        private void verifyFocus(AccessibilityNodeInfo root) throws Exception {
            if (!activeRoot || !complete || sensitive || !semantic || ambiguousFocus || inputObscured) {
                throw new SecurityException();
            }
            AccessibilityNodeInfo current = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (current == null) {
                // A plain button can be tapped with only the app window in focus.
                // Never assume a missing input connection is safe for an edit key.
                if (inputFocus != null || imeWindows.length() != 0
                        || inputGuard.getBoolean("needs_focus")) throw new SecurityException();
                return;
            }
            try {
                if (!current.refresh() || !current.isVisibleToUser() || !current.isEnabled()
                        || !current.isFocused() || current.getWindowId() != windowId
                        || inputFocus == null || current.hashCode() != inputFocus
                        || privateField(current) || current.isEditable() != (focus != null)) {
                    throw new SecurityException();
                }
                if (focus != null) {
                    Rect area = new Rect();
                    current.getBoundsInScreen(area);
                    if (!current.equals(focus.node) || current.getInputType() == InputType.TYPE_NULL
                            || current.getInputType() != focus.inputType || !focus.bounds.equals(area)
                            || !focus.app.equals(string(current.getPackageName()))
                            || !focus.resource.equals(string(current.getViewIdResourceName()))) {
                        throw new SecurityException();
                    }
                }
            } finally {
                if (current != root) current.recycle();
            }
        }

        void collect(List<AccessibilityWindowInfo> windows) throws Exception {
            if (windows == null || windows.size() > 64) {
                complete = false;
                return;
            }
            if (windows.isEmpty()) {
                empty = display > 0;
                complete = empty;
                return;
            }
            AccessibilityWindowInfo selected = null;
            boolean onlyBars = display > 0;
            // An OEM may keep inactive application windows in the same list.
            // A focused, active system dialog is a reviewable target. Never
            // fall through to an application behind it.
            int focusedId = -1;
            int focusedLayer = -1;
            Rect focusedBounds = new Rect();
            for (AccessibilityWindowInfo candidate : windows) {
                if (candidate.isFocused() && (candidate.getType() == AccessibilityWindowInfo.TYPE_APPLICATION
                        || (candidate.getType() == AccessibilityWindowInfo.TYPE_SYSTEM && candidate.isActive()))) {
                    if (focusedId >= 0) { complete = false; return; }
                    focusedId = candidate.getId();
                    focusedLayer = candidate.getLayer();
                    candidate.getBoundsInScreen(focusedBounds);
                }
            }
            for (AccessibilityWindowInfo window : windows) {
                if (Build.VERSION.SDK_INT >= 30 && window.getDisplayId() != display) {
                    complete = false;
                    return;
                }
                Rect area = new Rect();
                window.getBoundsInScreen(area);
                if (!area.intersect(screen)) {
                    onlyBars = false;
                    continue;
                }
                // Only the Agent guard uses this bit. A full-screen overlay
                // has no ordinary mask, and a second app can sit above the
                // focused app without taking input focus (e.g. a floating pane).
                if (window.getId() != focusedId && Rect.intersects(area, focusedBounds)) {
                    boolean appWindow = window.getType() == AccessibilityWindowInfo.TYPE_APPLICATION;
                    inputObscured |= window.isFocused() || window.isActive()
                            || (appWindow ? window.getLayer() >= focusedLayer : area.equals(screen));
                }
                if (window.getType() == AccessibilityWindowInfo.TYPE_APPLICATION
                        || (focusedId >= 0 && window.getId() == focusedId)) {
                    onlyBars = false;
                    if (focusedId >= 0 && window.getId() != focusedId) continue;
                    String title = string(window.getTitle());
                    if (!title.isEmpty()) titles.put(title);
                    if (selected != null) {
                        complete = false;
                        return;
                    }
                    selected = window;
                } else {
                    boolean ime = window.getType() == AccessibilityWindowInfo.TYPE_INPUT_METHOD;
                    if (ime) imeWindows.put(window.getId());
                    boolean chrome = NodeActions.systemBar(window, area, screen);
                    barsOnly &= chrome;
                    onlyBars &= chrome;
                    // Huawei gesture navigation, floating docks and cutouts need
                    // not span a full edge. An inactive decoration is not a PIN pad.
                    if (!ime && !chrome && window.isFocused()) {
                        sensitive = true;
                        return;
                    }
                    if (!focusOnly && (ime || chrome || !area.equals(screen))) {
                        masks.put(box(area));
                    }
                }
            }
            if (selected == null) {
                // A new virtual display may be empty except for edge-aligned system bars.
                empty = onlyBars && masks.length() == windows.size();
                complete = empty;
                return;
            }
            systemWindow = selected.getType() == AccessibilityWindowInfo.TYPE_SYSTEM;
            windowId = selected.getId();
            AccessibilityNodeInfo root = selected.getRoot();
            if (root == null) {
                complete = false;
                return;
            }
            try {
                if (inputGuard != null) {
                    if (inputObscured || !root.refresh()) throw new SecurityException();
                    if (inputGuard.has("x")) {
                        touchX = (int) (inputGuard.getLong("x") * screen.width() / inputGuard.getInt("width"));
                        touchY = (int) (inputGuard.getLong("y") * screen.height() / inputGuard.getInt("height"));
                        if (!screen.contains(touchX, touchY)
                                || !focusedBounds.contains(touchX, touchY)) throw new SecurityException();
                    }
                }
                activeRoot = selected.isFocused() && selected.isActive() && root.isVisibleToUser();
                app = string(root.getPackageName());
                if (app.isEmpty() || root.getWindowId() != selected.getId()) complete = false;
                else if (focusOnly) {
                    AccessibilityNodeInfo editor = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
                    if (editor == null) { complete = false; return; }
                    try {
                        visit(editor, 0);
                    } finally {
                        if (editor != root) editor.recycle();
                    }
                } else visit(root, 0);
                if (inputGuard != null) verifyFocus(root);
            } finally {
                root.recycle();
            }
        }
    }

    private static void recycle(List<AccessibilityWindowInfo> windows) {
        if (windows != null) {
            for (AccessibilityWindowInfo window : windows) window.recycle();
        }
    }

    private void collect(Tree tree) throws Exception {
        if (Build.VERSION.SDK_INT >= 30) {
            // EMUI may drop an empty display from the accessibility cache
            // after the first read. Refresh the same service configuration
            // once. An absent entry is NEVER proof of an empty display.
            for (int attempt = 0; attempt < 2; attempt++) {
                SparseArray<List<AccessibilityWindowInfo>> all = ui.getWindowsOnAllDisplays();
                try {
                    List<AccessibilityWindowInfo> windows = all.get(tree.display);
                    if (windows != null || tree.display == 0 || attempt != 0) {
                        tree.collect(windows);
                        return;
                    }
                } finally {
                    for (int i = 0; i < all.size(); i++) recycle(all.valueAt(i));
                }
                ui.setServiceInfo(ui.getServiceInfo());
            }
        } else {
            List<AccessibilityWindowInfo> windows = ui.getWindows();
            try {
                tree.collect(windows);
            } finally {
                recycle(windows);
            }
        }
    }

    private Tree capture(int display) throws Exception {
        return capture(display, false);
    }

    private Tree capture(int display, boolean focusOnly) throws Exception {
        return capture(display, focusOnly, null);
    }

    private Tree capture(int display, boolean focusOnly, JSONObject inputGuard) throws Exception {
        Tree tree = new Tree(display, events.version());
        tree.focusOnly = focusOnly;
        tree.inputGuard = inputGuard;
        try {
            collect(tree);
            // A focus-only grant is re-bound to the same node, value and
            // selection twice before writing. Unrelated clock/IME events do not
            // invalidate it. Whole-screen evidence keeps the revision check.
            if (!focusOnly) tree.finish(events.version());
            return tree;
        } catch (Exception | Error failed) {
            tree.close();
            throw failed;
        }
    }

    private static boolean eligible(Tree tree) {
        return tree.display == 0 && tree.complete && !tree.empty && !tree.sensitive
                && !tree.semantic && tree.windowId >= 0 && tree.masks.length() == 0
                && tree.focus == null && tree.titles.length() <= 1 && tree.activeRoot
                && tree.nodes.length() > 0 && tree.markers.size() <= 256;
    }

    // Same Binder API as Android's shell content client. Use the actual shell
    // identity and keep the text in memory, never in a process argument or URI.
    private static final class OwnerChannel implements AutoCloseable {
        final IBinder token = new Binder();
        final Class<?> manager = Class.forName("android.app.IActivityManager");
        final Object am = Class.forName("android.app.ActivityManager").getMethod("getService").invoke(null);
        Object provider;
        boolean acquired;

        OwnerChannel() throws Exception { }

        boolean open(int uid) throws Exception {
            Object holder = manager.getMethod("getContentProviderExternal",
                    String.class, int.class, IBinder.class, String.class)
                    .invoke(am, OwnerIme.AUTHORITY, 0, token, "NaiWa");
            if (holder == null) return false;
            acquired = true;
            ProviderInfo info = (ProviderInfo) holder.getClass().getField("info").get(holder);
            if (!"io.naiwa.companion".equals(info.packageName) || info.applicationInfo.uid != uid
                    || !OwnerIme.AUTHORITY.equals(info.authority)) return false;
            provider = holder.getClass().getField("provider").get(holder);
            return provider != null;
        }

        Bundle call(String method, Bundle data) throws Exception {
            Class<?> api = Class.forName("android.content.IContentProvider");
            String shell = "com.android.shell";
            if (Build.VERSION.SDK_INT >= 31) {
                android.content.AttributionSource source =
                        new android.content.AttributionSource.Builder(android.os.Process.myUid())
                                .setPackageName(shell).build();
                return (Bundle) api.getMethod("call", android.content.AttributionSource.class,
                        String.class, String.class, String.class, Bundle.class)
                        .invoke(provider, source, OwnerIme.AUTHORITY, method, null, data);
            }
            if (Build.VERSION.SDK_INT == 30) {
                return (Bundle) api.getMethod("call", String.class, String.class, String.class,
                        String.class, String.class, Bundle.class)
                        .invoke(provider, shell, null, OwnerIme.AUTHORITY, method, null, data);
            }
            return (Bundle) api.getMethod("call", String.class, String.class,
                    String.class, String.class, Bundle.class)
                    .invoke(provider, shell, OwnerIme.AUTHORITY, method, null, data);
        }

        @Override public void close() {
            if (!acquired) return;
            try {
                manager.getMethod("removeContentProviderExternal", String.class, IBinder.class)
                        .invoke(am, OwnerIme.AUTHORITY, token);
            } catch (Exception ignored) { }
        }
    }

    String ownerInsert(int display, JSONObject request) {
        // A direct owner insertion needs only the selected IME. A fallback
        // also consumes the original, unspent editor proof on this attempt.
        Grant token = grant;
        grant = null;
        boolean submitting = false;
        try {
            if (display != 0) return "denied";
            int uid = request.getInt("uid");
            String text = request.getString("text");
            if (uid % 100000 < 10000 || uid % 100000 > 19999
                    || !OwnerIme.valid(text)) return "denied";
            boolean fallback = request.has("fallback");
            if (fallback != (token != null && token.imeOnly)) return "changed";
            if (fallback && (!token.focusOnly || token.display != display
                    || !token.ticket.equals(request.getString("fallback")))) return "changed";
            try (OwnerChannel channel = new OwnerChannel()) {
                if (!channel.open(uid)) return "unavailable";
                long session = channel.call("session", null).getLong("session");
                if (session == 0) return "unavailable";
                if (fallback) {
                    // Capture *inside* the IME session. DesktopKeyboard checks
                    // that same session again on its UI thread at commitText.
                    try (Tree fresh = capture(display, true)) {
                        if (!fresh.complete || fresh.sensitive) return "changed";
                        token.check(fresh.focus, fresh.revision);
                    } catch (Exception changed) {
                        return "changed";
                    }
                }
                Bundle data = new Bundle();
                data.putLong("session", session);
                data.putString("text", text);
                submitting = true;
                int reply = channel.call("insert", data).getInt("status", OwnerIme.UNKNOWN);
                if (reply == OwnerIme.SENT) return "sent";
                if (reply == OwnerIme.UNAVAILABLE) return "unavailable";
                if (reply == OwnerIme.DENIED) return "denied";
                return "unknown";
            }
        } catch (Exception failed) {
            return submitting ? "unknown" : "denied";
        }
    }

    void read(int display, boolean focusOnly, JSONObject response) throws Exception {
        read(display, focusOnly, response, null);
    }

    void read(int display, boolean focusOnly, JSONObject response, JSONObject inputGuard) throws Exception {
        grant = null;
        try (Tree tree = ObservationSample.observe(() -> capture(display, focusOnly, inputGuard))) {
            boolean safe = tree.complete && !tree.sensitive;
            boolean visual = eligible(tree);
            JSONObject snapshot = new JSONObject()
                    .put("display", display).put("package", safe ? tree.app : "")
                    .put("complete", tree.complete).put("sensitive", tree.sensitive).put("guarded", tree.systemWindow)
                    .put("width", tree.screen.width()).put("height", tree.screen.height())
                    .put("nodes", safe && !visual ? tree.nodes : new JSONArray())
                    .put("masks", tree.empty ? new JSONArray() : tree.masks)
                    .put("system_bars_only", tree.barsOnly)
                    .put("window_titles", safe ? tree.titles : new JSONArray())
                    .put("revision", tree.revision)
                    .put("empty_virtual", safe && tree.empty);
            if (visual) {
                snapshot.put("visual_verified", true).put("window", tree.windowId)
                        .put("visual_markers", new JSONArray(tree.markers));
            }
            if (safe && !focusOnly && !tree.empty && !visual) {
                snapshot.put("input_context", new JSONArray().put(tree.windowId)
                        .put(tree.activeRoot && !tree.ambiguousFocus && !tree.inputObscured)
                        .put(tree.inputFocus == null ? JSONObject.NULL : tree.inputFocus)
                        .put(tree.imeWindows));
            }
            if (safe && tree.focus != null) {
                if (inputGuard == null) {
                    if (focusOnly || (tree.activeRoot && !tree.ambiguousFocus && !tree.inputObscured)) {
                        grant = new Grant(tree.focus, tree.revision, focusOnly);
                        response.put("editor", grant.ticket);
                        snapshot.put("editor_session", grant.session);
                    }
                } else {
                    snapshot.put("editor_session", events.focusSession(tree.focus.window)
                            + ":" + tree.focus.node.hashCode());
                }
            }
            if (inputGuard != null) {
                if (!safe || !tree.activeRoot || tree.ambiguousFocus || tree.inputObscured
                        || tree.empty || visual || tree.revision != events.version()) {
                    throw new SecurityException();
                }
                response.put("verified", true);
            }
            response.put("snapshot", snapshot);
        }
    }

    private void verifyFrame(JSONObject request) throws Exception {
        try (Tree tree = capture(0)) {
            if (!eligible(tree) || tree.revision != request.getLong("revision")
                    || tree.windowId != request.getInt("window")
                    || !tree.app.equals(request.getString("package"))) {
                throw new SecurityException();
            }
        }
    }

    /** Only a trusted local plugin can request this after an eligible, empty observation. */
    void frame(int display, JSONObject request, JSONObject response) throws Exception {
        grant = null;
        if (display != 0) throw new SecurityException();
        verifyFrame(request);
        Bitmap image = ui.takeScreenshot();
        if (image == null) throw new SecurityException();
        try {
            verifyFrame(request);
            ByteArrayOutputStream encoded = new ByteArrayOutputStream();
            if (!image.compress(Bitmap.CompressFormat.JPEG, 90, encoded)
                    || encoded.size() > 1400000 || events.version() != request.getLong("revision")) {
                throw new SecurityException();
            }
            response.put("frame", Base64.encodeToString(encoded.toByteArray(), Base64.NO_WRAP));
        } finally {
            image.recycle();
        }
    }

    void edit(int display, JSONObject request, JSONObject response) throws Exception {
        Grant token = grant;
        grant = null;
        if (token == null || token.imeOnly || token.display != display
                || !token.ticket.equals(request.getString("editor"))) throw new SecurityException();
        try (Tree fresh = capture(display, token.focusOnly)) {
            if (!fresh.complete || fresh.sensitive
                    || (!token.focusOnly && (!fresh.activeRoot || fresh.ambiguousFocus || fresh.inputObscured))) {
                throw new SecurityException();
            }
            Focus prior = fresh.focus;
            token.check(prior, fresh.revision);
            String text = request.getString("text");
            String mode = request.getString("mode");
            prior.ownerInsert = "insert".equals(mode)
                    && request.optBoolean("owner", false) && OwnerIme.valid(text);
            AccessibilityNodeInfo current = prior.node;
            if (!current.refresh() || !current.isFocused() || !current.isEnabled()
                    || !current.isEditable() || !current.isVisibleToUser() || privateField(current)) {
                throw new SecurityException();
            }
            Focus check = new Focus(display, current);
            try {
                token.check(check, events.version());
            } finally {
                check.node.recycle();
            }
            if (!current.getActionList().contains(
                    AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_TEXT)) {
                if (!prior.ownerInsert || !token.focusOnly || display != 0) throw new SecurityException();
                // No performAction call has been made. Only this path can
                // exchange the one-use editor grant for an IME-only grant.
                token.imeOnly = true;
                grant = token;
                response.put("dispatched", false).put("status", "missing_set_text")
                        .put("fallback", token.ticket);
                return;
            }
            TextEdit edit = TextEdit.plan(prior.value, prior.start, prior.end, text, mode);
            TextEdit.Result result = edit.apply(prior);
            response.put("dispatched", result != TextEdit.Result.REJECTED);
            response.put("verified", result == TextEdit.Result.VERIFIED);
            if (result == TextEdit.Result.VERIFIED && prior.resizedSearch != null) {
                response.put("resized_search", box(prior.resizedSearch));
            }
        }
    }
}
