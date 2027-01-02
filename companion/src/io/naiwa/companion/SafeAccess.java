// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.accessibilityservice.GestureDescription.StrokeDescription;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Path;
import android.graphics.Rect;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.DisplayMetrics;
import android.view.Display;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;
import io.naiwa.access.NodeActions;
import io.naiwa.access.TextEdit;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.TreeSet;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import org.json.JSONArray;
import org.json.JSONObject;

/** Only an opted-in, unlocked foreground projection may read or actuate the default display. */
public final class SafeAccess extends AccessibilityService {
    private static final Object CLOCK = new Object();
    private static volatile long revision = 1;
    private static volatile SafeAccess active;
    static boolean ready() { return active != null; }

    static void changed() {
        synchronized (CLOCK) { revision++; CLOCK.notifyAll(); }
    }

    static long await(long since, int timeout) throws InterruptedException, IOException {
        if (timeout < 1 || timeout > 2000) throw new IOException();
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(timeout);
        synchronized (CLOCK) {
            while (revision == since) {
                long left = deadline - System.nanoTime();
                if (left <= 0) break;
                TimeUnit.NANOSECONDS.timedWait(CLOCK, left);
            }
            return revision;
        }
    }

    @Override public void onAccessibilityEvent(AccessibilityEvent event) { changed(); }
    @Override public void onInterrupt() { changed(); }
    @Override protected void onServiceConnected() {
        super.onServiceConnected();
        active = this;
        changed();
        MirrorService.refreshPanel();
    }
    @Override public boolean onUnbind(Intent intent) {
        retire();
        changed();
        MirrorService.refreshPanel();
        return super.onUnbind(intent);
    }
    @Override public void onDestroy() {
        retire();
        changed();
        MirrorService.refreshPanel();
        super.onDestroy();
    }

    private void retire() {
        if (active != this) return;
        active = null;
        MirrorService owner = MirrorService.running;
        if (owner != null) owner.releaseDrag();
    }

    private void submit(StrokeDescription stroke, OwnerDrag.Receipt result) throws IOException {
        GestureDescription.Builder builder = new GestureDescription.Builder().addStroke(stroke);
        if (Build.VERSION.SDK_INT >= 30) builder.setDisplayId(Display.DEFAULT_DISPLAY);
        GestureResultCallback callback = result == null ? null : new GestureResultCallback() {
            @Override public void onCompleted(GestureDescription gesture) { result.finish(true); }
            @Override public void onCancelled(GestureDescription gesture) { result.finish(false); }
        };
        if (!dispatchGesture(builder.build(), callback, null)) throw new IOException();
    }

    private final Handler main = new Handler(Looper.getMainLooper());
    private final OwnerDrag.Driver<StrokeDescription> strokes = new OwnerDrag.Driver<StrokeDescription>() {
        @Override public void arm(Runnable task) throws IOException {
            if (!main.postDelayed(task, OwnerDrag.LIFETIME_MS)) throw new IOException();
        }

        @Override public void disarm(Runnable task) { main.removeCallbacks(task); }

        @Override public StrokeDescription send(StrokeDescription previous, int x, int y, int endX, int endY,
                                                boolean more, OwnerDrag.Receipt result) throws IOException {
            Path path = new Path();
            path.moveTo(x, y);
            if (x != endX || y != endY) path.lineTo(endX, endY);
            // Desktop samples already carry the timing. Only the ordered endpoints
            // need injecting here, never replay the time the mouse was held.
            StrokeDescription next = previous == null ? new StrokeDescription(path, 0, OwnerDrag.SEGMENT_MS, more)
                    : previous.continueStroke(path, 0, OwnerDrag.SEGMENT_MS, more);
            submit(next, result);
            return next;
        }
    };

    private static boolean allowed(String pkg) {
        return pkg.length() <= 255 && pkg.matches("[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z0-9_]+)+")
                && !"io.naiwa.companion".equals(pkg);
    }

    static JSONArray applications(MirrorService owner) throws Exception {
        if (!owner.canControl()) throw new IOException();
        PackageManager manager = owner.getPackageManager();
        Intent selector = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        JSONArray apps = new JSONArray();
        TreeSet<String> seen = new TreeSet<>();
        for (ResolveInfo result : manager.queryIntentActivities(selector, 0)) {
            if (result.activityInfo == null || !result.activityInfo.exported) continue;
            String pkg = result.activityInfo.packageName;
            if (!allowed(pkg) || !seen.add(pkg)) continue;
            CharSequence label = manager.getApplicationLabel(result.activityInfo.applicationInfo);
            if (label == null || label.length() == 0 || label.length() > 100) continue;
            apps.put(new JSONObject().put("name", label.toString()).put("package", pkg));
            if (apps.length() == 1024) break;
        }
        if (!owner.canControl()) throw new IOException();
        return apps;
    }

    static JSONArray packages(MirrorService owner, String query) throws IOException {
        if (!owner.canControl() || query.length() > 100) throw new IOException();
        String filter = query.toLowerCase(Locale.ROOT);
        PackageManager manager = owner.getPackageManager();
        Intent selector = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        TreeSet<String> found = new TreeSet<>();
        for (ResolveInfo result : manager.queryIntentActivities(selector, 0)) {
            if (result.activityInfo == null || !result.activityInfo.exported) continue;
            String pkg = result.activityInfo.packageName;
            if (allowed(pkg) && (pkg.toLowerCase(Locale.ROOT).contains(filter)
                    || String.valueOf(result.loadLabel(manager)).toLowerCase(Locale.ROOT).contains(filter))) {
                found.add(pkg);
                if (found.size() == 200) break;
            }
        }
        return new JSONArray(found);
    }

    private static String value(CharSequence name) throws IOException {
        if (name == null) return "";
        if (name.length() > EditorCommit.LIMIT) throw new IOException();
        return name.toString();
    }

    private static JSONArray box(Rect bounds) {
        return new JSONArray().put(bounds.left).put(bounds.top).put(bounds.right).put(bounds.bottom);
    }

    private static int[] edges(Rect bounds) {
        return new int[]{bounds.left, bounds.top, bounds.right, bounds.bottom};
    }

    private static final class Tree implements AutoCloseable {
        final long version = revision;
        final Rect screen;
        final List<Rect> hidden = new ArrayList<>();
        final JSONArray nodes = new JSONArray();
        final JSONArray titles = new JSONArray();
        final JSONArray imeWindows = new JSONArray();
        final SafeAccess access = active;
        String pkg, editorPackage;
        int window, visited;
        boolean systemWindow;
        boolean barsOnly = true;
        boolean activeRoot;
        Integer inputFocus;
        boolean ambiguousFocus;
        boolean inputObscured;
        AccessibilityNodeInfo editor;

        Tree(DisplayMetrics metrics) {
            screen = new Rect(0, 0, metrics.widthPixels, metrics.heightPixels);
        }

        void load(MirrorService owner) throws Exception {
            if (!owner.canControl() || access == null || DesktopKeyboard.privateEditor()) throw new IOException();
            List<AccessibilityWindowInfo> windows = access.getWindows();
            if (windows == null || windows.size() > 64) throw new IOException();
            AccessibilityWindowInfo top = null;
            Rect topBounds = new Rect();
            try {
                for (AccessibilityWindowInfo item : windows) {
                    if (Build.VERSION.SDK_INT >= 30 && item.getDisplayId() != Display.DEFAULT_DISPLAY) continue;
                    if (item.isFocused() && (item.getType() == AccessibilityWindowInfo.TYPE_APPLICATION
                            || item.getType() == AccessibilityWindowInfo.TYPE_SYSTEM)) {
                        if (top != null) throw new IOException();
                        top = item;
                    }
                }
                if (top == null || !top.isActive()) throw new IOException();
                systemWindow = top.getType() == AccessibilityWindowInfo.TYPE_SYSTEM;
                window = top.getId();
                if (window < 0) throw new IOException();
                top.getBoundsInScreen(topBounds);
                titles.put(value(top.getTitle()));
                for (AccessibilityWindowInfo item : windows) {
                    if (Build.VERSION.SDK_INT >= 30 && item.getDisplayId() != Display.DEFAULT_DISPLAY) continue;
                    if (item == top) continue;
                    int type = item.getType();
                    Rect area = new Rect();
                    item.getBoundsInScreen(area);
                    boolean onScreen = area.intersect(screen);
                    if (type == AccessibilityWindowInfo.TYPE_INPUT_METHOD) {
                        if (item.getId() >= 0) imeWindows.put(item.getId());
                        else inputObscured = true;
                    }
                    if (onScreen && Rect.intersects(area, topBounds)) {
                        boolean appWindow = type == AccessibilityWindowInfo.TYPE_APPLICATION;
                        inputObscured |= item.isFocused() || item.isActive()
                                || (appWindow ? item.getLayer() >= top.getLayer() : area.equals(screen));
                    }
                    if (item.getLayer() <= top.getLayer() || !onScreen) continue;
                    if (type != AccessibilityWindowInfo.TYPE_SYSTEM
                            && type != AccessibilityWindowInfo.TYPE_INPUT_METHOD) throw new IOException();
                    if ((area.width() * (long) area.height() > screen.width() * (long) screen.height() / 3
                            && type != AccessibilityWindowInfo.TYPE_INPUT_METHOD) || hidden.size() >= 16) {
                        throw new IOException();
                    }
                    titles.put(value(item.getTitle()));
                    barsOnly &= NodeActions.systemBar(item, area, screen);
                    hidden.add(area);
                }
                AccessibilityNodeInfo root = top.getRoot();
                if (root == null) throw new IOException();
                try {
                    activeRoot = top.isFocused() && top.isActive() && root.isVisibleToUser();
                    pkg = value(root.getPackageName());
                    if (!allowed(pkg) && !"android".equals(pkg)) throw new IOException();
                    visit(root, 0);
                    checkFocus(root);
                } finally { root.recycle(); }
            } finally {
                for (AccessibilityWindowInfo item : windows) item.recycle();
            }
            if (!valid(owner)) throw new IOException();
        }

        private void checkFocus(AccessibilityNodeInfo root) throws Exception {
            if (DesktopKeyboard.available() && imeWindows.length() == 0) imeWindows.put(0);
            for (AccessibilityNodeInfo candidate : new AccessibilityNodeInfo[]{
                    root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT),
                    access.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)}) {
                if (candidate == null) continue;
                try {
                    if (candidate.isPassword() || DesktopKeyboard.secret(candidate.getInputType())) {
                        throw new IOException();
                    }
                    if (candidate.getWindowId() != window) {
                        ambiguousFocus = true;
                    } else {
                        int focusId = candidate.hashCode();
                        if (inputFocus == null) {
                            inputFocus = focusId;
                            ambiguousFocus = true;
                        } else if (inputFocus != focusId) {
                            ambiguousFocus = true;
                        }
                    }
                } finally {
                    if (candidate != root) candidate.recycle();
                }
            }
        }

        boolean sameDisplay(MirrorService owner) {
            DisplayMetrics now = owner.physical();
            return access != null && access == active && owner.canControl() && !DesktopKeyboard.privateEditor()
                    && now.widthPixels == screen.width() && now.heightPixels == screen.height();
        }

        boolean valid(MirrorService owner) {
            return sameDisplay(owner) && version == revision;
        }

        void visit(AccessibilityNodeInfo item, int depth) throws Exception {
            if (depth > 40 || ++visited > 512 || item.getWindowId() != window) throw new IOException();
            if (item.isPassword() || DesktopKeyboard.secret(item.getInputType())) throw new IOException();
            boolean visible = item.isVisibleToUser();
            Rect area = new Rect();
            if (visible) {
                item.getBoundsInScreen(area);
                visible = area.intersect(screen);
            }
            if (item.isFocused()) {
                ambiguousFocus |= inputFocus != null || !visible;
                inputFocus = item.hashCode();
            }
            if (visible) {
                String provider = value(item.getPackageName());
                if (item.isEditable() && item.isFocused()) {
                    if (editor != null) throw new IOException();
                    editorPackage = provider;
                    editor = AccessibilityNodeInfo.obtain(item);
                }
                JSONObject row = new JSONObject().put("box", box(area)).put("window", window)
                        .put("text", item.isShowingHintText() ? "" : value(item.getText()))
                        .put("id", value(item.getViewIdResourceName()))
                        .put("desc", value(item.getContentDescription())).put("hint", value(item.getHintText()))
                        .put("error", value(item.getError())).put("tooltip", value(item.getTooltipText()))
                        .put("input_type", item.getInputType()).put("checked", item.isChecked())
                        .put("long_clickable", item.isLongClickable())
                        .put("class", value(item.getClassName())).put("password", false)
                        .put("clickable", item.isClickable()).put("editable", item.isEditable())
                        .put("scrollable", item.isScrollable()).put("enabled", item.isEnabled())
                        .put("focusable", item.isFocusable()).put("interactive", NodeActions.interactive(item))
                        .put("focused", item.isFocused()).put("selected", item.isSelected());
                if (!provider.isEmpty() && !pkg.equals(provider)) row.put("package", provider);
                if (Build.VERSION.SDK_INT >= 30) row.put("state_description", value(item.getStateDescription()));
                if (item.isEditable() && item.isFocused()) {
                    row.put("selection_start", item.isShowingHintText() ? 0 : item.getTextSelectionStart())
                            .put("selection_end", item.isShowingHintText() ? 0 : item.getTextSelectionEnd());
                }
                nodes.put(row);
            }
            int count = item.getChildCount();
            if (count > 512) throw new IOException();
            for (int i = 0; i < count; i++) {
                AccessibilityNodeInfo child = item.getChild(i);
                if (child == null) throw new IOException();
                try { visit(child, depth + 1); } finally { child.recycle(); }
            }
        }

        JSONObject describe(JSONObject response) throws Exception {
            JSONArray masks = new JSONArray();
            for (Rect area : hidden) masks.put(box(area));
            JSONArray context = new JSONArray().put(window)
                    .put(activeRoot && !ambiguousFocus && !inputObscured)
                    .put(inputFocus == null ? JSONObject.NULL : inputFocus)
                    .put(imeWindows);
            return response.put("display", 0).put("width", screen.width()).put("height", screen.height())
                    .put("package", pkg).put("revision", version).put("complete", true).put("guarded", systemWindow)
                    .put("system_bars_only", barsOnly).put("input_context", context)
                    .put("sensitive", false).put("nodes", nodes).put("masks", masks).put("window_titles", titles);
        }

        byte[] fingerprint() throws Exception {
            String model = describe(new JSONObject()).toString();
            if (model.length() > 450_000) throw new IOException();
            return MessageDigest.getInstance("SHA-256").digest(model.getBytes(StandardCharsets.UTF_8));
        }

        AccessibilityNodeInfo editor() throws Exception {
            if (editor == null || !editor.refresh() || !editor.isFocused() || !editor.isEnabled()
                    || !editor.isEditable() || !editor.isVisibleToUser() || editor.isPassword()
                    || DesktopKeyboard.secret(editor.getInputType()) || editor.getWindowId() != window
                    || !editorPackage.equals(value(editor.getPackageName()))) throw new IOException();
            return editor;
        }

        boolean gesture(JSONObject args, boolean swipe, BooleanSupplier valid, boolean finish) throws Exception {
            int x = args.getInt("x"), y = args.getInt("y"), ms = args.getInt("ms");
            int x2 = swipe ? args.getInt("x2") : x, y2 = swipe ? args.getInt("y2") : y;
            return gesture(x, y, x2, y2, ms, swipe, valid, finish);
        }

        boolean gesture(int x, int y, int x2, int y2, int ms, boolean swipe,
                        BooleanSupplier valid, boolean finish) throws Exception {
            if (!screen.contains(x, y) || !screen.contains(x2, y2) || ms < 10 || ms > 5000) {
                throw new IOException();
            }
            Rect pathBox = new Rect(Math.min(x, x2), Math.min(y, y2), Math.max(x, x2) + 1, Math.max(y, y2) + 1);
            for (Rect mask : hidden) if (Rect.intersects(pathBox, mask)) throw new IOException();
            Path path = new Path();
            path.moveTo(x, y);
            if (swipe) path.lineTo(x2, y2);
            StrokeDescription stroke = new StrokeDescription(path, 0, ms);
            OwnerDrag.Receipt result = finish ? new OwnerDrag.Receipt() : null;
            if (!valid.getAsBoolean()) throw new IOException();
            access.submit(stroke, result);
            return result != null && result.await(ms);
        }

        void key(String name, BooleanSupplier valid, JSONObject result) throws Exception {
            int code;
            switch (name) {
                case "back": code = GLOBAL_ACTION_BACK; break;
                case "home": code = GLOBAL_ACTION_HOME; break;
                case "recent": code = GLOBAL_ACTION_RECENTS; break;
                default:
                    if (!name.matches("delete|tab|enter|escape|space|up|down|left|right")) throw new IOException();
                    prepareKey(name);
                    DesktopKeyboard.send(editorPackage, name, "", valid);
                    result.put("input_route", "ime");
                    return;
            }
            if (!valid.getAsBoolean() || !access.performGlobalAction(code)) throw new IOException();
        }

        int prepareKey(String name) throws Exception {
            if ("select_all".equals(name)) {
                // Compare the node in the proven snapshot with the same node after refresh.
                if (editor == null || editor.isShowingHintText()) throw new IOException();
                String observed = value(editor.getText());
                String id = value(editor.getViewIdResourceName()), kind = value(editor.getClassName());
                int type = editor.getInputType();
                int anchor = editor.getTextSelectionStart(), cursor = editor.getTextSelectionEnd();
                AccessibilityNodeInfo current = editor();
                if (current.isShowingHintText() || type != current.getInputType()
                        || !id.equals(value(current.getViewIdResourceName()))
                        || !kind.equals(value(current.getClassName()))
                        || anchor != current.getTextSelectionStart() || cursor != current.getTextSelectionEnd()) {
                    throw new IOException();
                }
                return EditorCommit.selectionEnd(observed, value(current.getText()), anchor, cursor);
            }
            AccessibilityNodeInfo target = editor();
            if ("space".equals(name) || "newline".equals(name) || "tab".equals(name) || "enter".equals(name)) {
                String original = target.isShowingHintText() ? "" : value(target.getText());
                EditorCommit.plan(original, original.isEmpty() ? 0 : target.getTextSelectionStart(),
                        original.isEmpty() ? 0 : target.getTextSelectionEnd(), " ", "insert");
            }
            return -1;
        }

        // A calculator can expose a formula and physical-looking buttons but
        // no InputConnection. Query only the specific key, never walk its tree.
        boolean manualCalculator(String key, BooleanSupplier valid) throws IOException {
            String id;
            switch (key) {
                case "delete": id = "del"; break;
                case "enter": case "=": id = "eq"; break;
                case "+": id = "op_add"; break;
                case "-": case "−": id = "op_sub"; break;
                case "*": case "×": id = "op_mul"; break;
                case "/": case "÷": id = "op_div"; break;
                case ".": id = "dec_point"; break;
                default:
                    if (!key.matches("[0-9]")) return false;
                    id = "digit_" + key;
            }
            String prefix = "com.huawei.calculator:id/";
            AccessibilityNodeInfo focus = access.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (focus == null) return false;
            try {
                if (!(prefix + "formula").equals(focus.getViewIdResourceName())
                        || !focus.isEnabled() || !focus.isFocused()) return false;
                AccessibilityNodeInfo root = access.getRootInActiveWindow();
                if (root == null) return false;
                try {
                    if (root.getWindowId() != focus.getWindowId()
                            || !"com.huawei.calculator".equals(String.valueOf(root.getPackageName()))) return false;
                    List<AccessibilityNodeInfo> keys = root.findAccessibilityNodeInfosByViewId(prefix + id);
                    try {
                        if (keys.size() != 1) return false;
                        AccessibilityNodeInfo target = keys.get(0);
                        if (!target.isVisibleToUser() || !target.isEnabled() || !target.isClickable()
                                || target.isEditable() || target.getWindowId() != focus.getWindowId()) return false;
                        if (!valid.getAsBoolean() || !target.performAction(AccessibilityNodeInfo.ACTION_CLICK))
                            throw new IOException();
                        return true;
                    } finally { for (AccessibilityNodeInfo item : keys) item.recycle(); }
                } finally { root.recycle(); }
            } finally { focus.recycle(); }
        }

        // Fallback when the owner hasn't selected our IME. Query only the live
        // focus, with no traversal or disclosure of its value to the desktop.
        void manualEdit(String mode, String text, BooleanSupplier valid) throws Exception {
            AccessibilityNodeInfo target = access.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (target == null) throw new IOException();
            try {
                AccessibilityWindowInfo source = target.getWindow();
                if (source != null) {
                    try {
                        if (Build.VERSION.SDK_INT >= 30 && source.getDisplayId() != Display.DEFAULT_DISPLAY)
                            throw new IOException();
                    } finally { source.recycle(); }
                }
                String value = text;
                if ("insert".equals(mode)) {
                    int a = target.getTextSelectionStart(), b = target.getTextSelectionEnd();
                    if (target.isPassword() || DesktopKeyboard.secret(target.getInputType())) {
                        // Never copy a masked value into a password. Only an empty
                        // field can be set without reading or replacing prior input.
                        if (a != 0 || b != 0 || (target.getText() != null
                                && target.getText().length() != 0 && !target.isShowingHintText()))
                            throw new IOException();
                    } else {
                        CharSequence existing = target.isShowingHintText() ? null : target.getText();
                        String prior = existing == null ? "" : existing.toString();
                        if (a < 0 || b < 0) a = b = prior.length();
                        value = prior.substring(0, Math.min(a,b)) + text + prior.substring(Math.max(a,b));
                    }
                } else if (!"replace".equals(mode) && !"clear".equals(mode)) throw new IOException();
                Bundle data = new Bundle();
                data.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value);
                if (!valid.getAsBoolean() || !target.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, data))
                    throw new IOException();
            } finally { target.recycle(); }
        }

        void edit(JSONObject args, BooleanSupplier valid, BooleanSupplier readable, JSONObject result)
                throws Exception {
            boolean worker = Looper.myLooper() != Looper.getMainLooper();
            if (!worker || editor == null) throw new IOException();
            Rect before = new Rect(), after = new Rect();
            editor.getBoundsInScreen(before);
            String id = value(editor.getViewIdResourceName()), kind = value(editor.getClassName());
            int type = editor.getInputType();
            String original = editor.isShowingHintText() ? "" : value(editor.getText());
            int start = original.isEmpty() ? 0 : editor.getTextSelectionStart();
            int end = original.isEmpty() ? 0 : editor.getTextSelectionEnd();
            AccessibilityNodeInfo target = editor();
            target.getBoundsInScreen(after);
            if (!before.equals(after) || type != target.getInputType()
                    || !id.equals(value(target.getViewIdResourceName()))
                    || !kind.equals(value(target.getClassName()))
                    || !original.equals(target.isShowingHintText() ? "" : value(target.getText()))
                    || (!original.isEmpty() && (start != target.getTextSelectionStart()
                    || end != target.getTextSelectionEnd()))) throw new IOException();
            String input = args.getString("text"), mode = args.getString("mode");
            TextEdit plan = EditorCommit.plan(original, start, end, input, mode);
            boolean keyboard = "insert".equals(mode) && DesktopKeyboard.available();
            int caret = keyboard ? Math.min(start, end) + input.length() : -1;
            TextEdit.Result state = plan.apply(new EditorCommit(original, caret, worker) {
                private BooleanSupplier sameInput = () -> true;
                private long observed;

                @Override public boolean setText(String expected) {
                    if (!valid.getAsBoolean()) return false;
                    if (keyboard) {
                        try { sameInput = DesktopKeyboard.send(editorPackage, "insert", input, valid); return true; }
                        catch (Exception unknown) { return false; } // Never fall back after dispatch.
                    }
                    Bundle values = new Bundle();
                    values.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, expected);
                    return target.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, values);
                }

                @Override boolean current() {
                    return readable.getAsBoolean() && sameInput.getAsBoolean();
                }

                @Override String read() throws Exception {
                    observed = revision;
                    // Refresh the original node only. Never search for another focused editor.
                    AccessibilityNodeInfo current = editor();
                    if (current != target || type != current.getInputType()
                            || !id.equals(value(current.getViewIdResourceName()))
                            || !kind.equals(value(current.getClassName()))) throw new IOException();
                    AccessibilityWindowInfo top = current.getWindow();
                    if (top == null) throw new IOException();
                    try {
                        if (top.getId() != window || !top.isFocused() || !top.isActive()
                                || top.getType() != (systemWindow ? AccessibilityWindowInfo.TYPE_SYSTEM
                                        : AccessibilityWindowInfo.TYPE_APPLICATION)
                                || (Build.VERSION.SDK_INT >= 30 && top.getDisplayId() != Display.DEFAULT_DISPLAY)) {
                            throw new IOException();
                        }
                        current.getBoundsInScreen(after);
                        return current.isShowingHintText() ? "" : value(current.getText());
                    } finally { top.recycle(); }
                }

                @Override void awaitChange(int millis) throws Exception {
                    SafeAccess.await(observed, millis);
                }

                @Override public boolean atCaret(int offset) {
                    return target.getTextSelectionStart() == offset && target.getTextSelectionEnd() == offset;
                }

                @Override public boolean setCaret(int offset) {
                    if (keyboard || !before.equals(after) || !valid.getAsBoolean()) return false;
                    Bundle values = new Bundle();
                    values.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, offset);
                    values.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, offset);
                    return target.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, values);
                }
            });
            if (state == TextEdit.Result.REJECTED) throw new IOException();
            result.put("input_route", keyboard ? "ime" : "accessibility");
            // Never use changed geometry to authorize a write. Only the final, exact
            // text (and IME caret) receipt may attest to the refreshed logical bounds.
            if (state == TextEdit.Result.VERIFIED && !before.equals(after)) {
                boolean resized = screen.contains(before) && screen.contains(after)
                        && EditorCommit.resizedSearch(id, original.isEmpty(), "clear".equals(mode),
                                edges(before), edges(after));
                for (Rect mask : hidden) {
                    if (Rect.intersects(before, mask) || Rect.intersects(after, mask)) resized = false;
                }
                if (resized) result.put("resized_search", box(after));
                else state = TextEdit.Result.UNVERIFIED;
            }
            result.put("verified", state == TextEdit.Result.VERIFIED);
        }

        void launch(String target, BooleanSupplier valid) throws Exception {
            if (!allowed(target)) throw new IOException();
            Intent intent = access.getPackageManager().getLaunchIntentForPackage(target);
            if (intent == null || intent.getComponent() == null
                    || !target.equals(intent.getComponent().getPackageName()) || !valid.getAsBoolean()) {
                throw new IOException();
            }
            access.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        }

        @Override public void close() { if (editor != null) editor.recycle(); }
    }

    /** The proof is private to one ordered TLS connection and consumed before any attempted write. */
    static final class Lease {
        private String token;
        private byte[] fingerprint;
        private long expiry;
        final OwnerDrag<StrokeDescription> drag = new OwnerDrag<>();

        private static int pixel(JSONObject args, String key) throws Exception {
            Object value = args.get(key);
            if (!(value instanceof Integer)) throw new IOException();
            return (int) value;
        }

        private void touch(MirrorService owner, JSONObject args, BooleanSupplier connected) throws Exception {
            if (!(args.get("id") instanceof String)) throw new IOException();
            String phase = args.getString("phase");
            boolean down = "down".equals(phase), cancel = "cancel".equals(phase);
            if (args.length() != (down ? 6 : 4)) throw new IOException();
            touch(owner, args.getString("id"), phase, cancel ? 0 : pixel(args, "x"), cancel ? 0 : pixel(args, "y"),
                    down ? pixel(args, "x2") : 0, down ? pixel(args, "y2") : 0, 0, connected);
        }

        private void touch(MirrorService owner, String id, String phase, int x, int y, int x2, int y2,
                           int downSeq, BooleanSupplier connected) throws IOException {
            SafeAccess service = active;
            DisplayMetrics screen = owner.physical();
            if (service == null || x < 0 || x >= screen.widthPixels || y < 0 || y >= screen.heightPixels
                    || x2 < 0 || x2 >= screen.widthPixels || y2 < 0 || y2 >= screen.heightPixels) {
                throw new IOException();
            }
            drag.step(service.strokes, id, phase, x, y, x2, y2, downSeq,
                    () -> service == active && connected.getAsBoolean() && owner.ownerControl());
        }

        // Only the paired desktop's explicit manual operation enters here. Never
        // consume an Agent proof as owner authority or leave one usable afterwards.
        private void beginManual() {
            token = null;
            fingerprint = null;
        }

        private Tree manualDisplay(MirrorService owner) throws IOException {
            drag.requireIdle();
            if (!owner.ownerControl()) throw new IOException();
            return new Tree(owner.physical());
        }

        private static BooleanSupplier manualGuard(MirrorService owner, Tree display, BooleanSupplier connected) {
            return () -> connected.getAsBoolean() && display.access == active
                    && display.access != null && owner.ownerControl();
        }

        boolean pointer(MirrorService owner, PointerWire frame, BooleanSupplier connected) throws Exception {
            beginManual();
            if (frame.phase != null) {
                touch(owner, frame.id, frame.phase, frame.x, frame.y, frame.x2, frame.y2, frame.downSeq, connected);
                return true;
            }
            try (Tree display = manualDisplay(owner)) {
                BooleanSupplier valid = manualGuard(owner, display, connected);
                if (!valid.getAsBoolean()) throw new IOException();
                return display.gesture(frame.x, frame.y, frame.x2, frame.y2, frame.ms, frame.swipe, valid, true);
            }
        }

        void manual(MirrorService owner, JSONObject request, JSONObject reply,
                    BooleanSupplier connected) throws Exception {
            beginManual();
            if (request.has("proof")) throw new IOException();
            JSONObject args = request.getJSONObject("args");
            String action = request.getString("action");
            if ("touch".equals(action)) {
                touch(owner, args, connected);
                reply.put("dispatched", true);
                return;
            }
            try (Tree display = manualDisplay(owner)) {
                BooleanSupplier valid = manualGuard(owner, display, connected);
                if (!valid.getAsBoolean()) throw new IOException();
                switch (action) {
                    case "tap": case "swipe":
                        boolean finish = Boolean.TRUE.equals(request.opt("finish"));
                        boolean completed = display.gesture(args, "swipe".equals(action), valid, finish);
                        if (finish) reply.put("completed", completed);
                        break;
                    case "launch": display.launch(args.getString("package"), valid); break;
                    case "key": case "shortcut":
                        String name = args.getString("name");
                        if ("home".equals(name) || "back".equals(name) || "recent".equals(name)) {
                            display.key(name, valid, reply);
                        } else if (!DesktopKeyboard.available() && ("delete".equals(name) || "enter".equals(name))
                                && display.manualCalculator(name, valid)) {
                            reply.put("input_route", "accessibility");
                        } else {
                            DesktopKeyboard.manual(name, "", valid);
                            reply.put("input_route", "ime");
                        }
                        break;
                    case "text":
                        String mode = args.getString("mode"), text = args.getString("text");
                        if ("insert".equals(mode) && DesktopKeyboard.available()) {
                            // Opaque editors (including XWeb) expose only an InputConnection.
                            DesktopKeyboard.manual("insert", text, valid);
                            reply.put("input_route", "ime");
                        } else if (!"insert".equals(mode) || text.length() != 1
                                || !display.manualCalculator(text, valid)) {
                            display.manualEdit(mode, text, valid);
                        }
                        break;
                    default: throw new IOException();
                }
                reply.put("dispatched", true);
            }
        }

        JSONObject snapshot(MirrorService owner, JSONObject reply) throws Exception {
            token = null;
            fingerprint = null;
            drag.requireIdle();
            DisplayMetrics metrics = owner.physical();
            long started = revision;
            try (Tree tree = new Tree(metrics)) {
                tree.load(owner);
                fingerprint = tree.fingerprint();
                token = Wire.token();
                expiry = SystemClock.elapsedRealtime() + 5000;
                return tree.describe(reply).put("proof", token);
            } catch (Exception denied) {
                token = null;
                fingerprint = null;
                // A concurrent accessibility event should trigger a fresh observation, never a write.
                boolean moved = started != revision && owner.canControl();
                return reply.put("display", 0).put("width", metrics.widthPixels)
                        .put("height", metrics.heightPixels).put("revision", started)
                        .put("complete", false).put("sensitive", !moved).put("nodes", new JSONArray());
            }
        }

        JSONObject act(MirrorService owner, JSONObject request, JSONObject reply,
                       BooleanSupplier connected) throws Exception {
            String pending = token;
            byte[] model = fingerprint;
            token = null;
            fingerprint = null;
            drag.requireIdle();
            if (pending == null || !pending.equals(request.getString("proof"))
                    || SystemClock.elapsedRealtime() >= expiry) throw new IOException();
            try (Tree tree = new Tree(owner.physical())) {
                tree.load(owner);
                if (!MessageDigest.isEqual(model, tree.fingerprint())) throw new IOException();
                String action = request.getString("action");
                if (!"launch".equals(action)
                        && (!tree.activeRoot || tree.ambiguousFocus || tree.inputObscured)) {
                    throw new IOException();
                }
                BooleanSupplier valid = () -> connected.getAsBoolean() && tree.valid(owner)
                        && SystemClock.elapsedRealtime() < expiry;
                JSONObject args = request.getJSONObject("args");
                reply.put("input_route", "accessibility");
                switch (action) {
                    case "tap": tree.gesture(args, false, valid, false); break;
                    case "swipe": tree.gesture(args, true, valid, false); break;
                    case "key": tree.key(args.getString("name"), valid, reply); break;
                    case "shortcut":
                        String name = args.getString("name");
                        if (!"select_all".equals(name) && !"newline".equals(name)) throw new IOException();
                        int selectionEnd = tree.prepareKey(name);
                        DesktopKeyboard.send(tree.editorPackage, name, "", selectionEnd, valid);
                        reply.put("input_route", "ime");
                        break;
                    case "text":
                        // A successful write can advance the accessibility revision.
                        // Only verification may observe this change. All writes still use valid.
                        tree.edit(args, valid, () -> connected.getAsBoolean() && tree.sameDisplay(owner)
                                && SystemClock.elapsedRealtime() < expiry, reply);
                        break;
                    case "launch": tree.launch(args.getString("package"), valid); break;
                    default: throw new IOException();
                }
                return reply.put("dispatched", true);
            }
        }
    }
}
