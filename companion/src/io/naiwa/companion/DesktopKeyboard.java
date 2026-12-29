// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.app.KeyguardManager;
import android.inputmethodservice.InputMethodService;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Display;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.FrameLayout;
import io.naiwa.share.OwnerIme;
import java.io.IOException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;

/** An explicitly selected local IME. No receiver, clipboard, network or surrounding-text reads. */
public final class DesktopKeyboard extends InputMethodService {
    private static volatile DesktopKeyboard visible;
    // The active EditorInfo may know a custom view is secret even when
    // Accessibility reports an ordinary node or the IME strip is hidden.
    private static volatile DesktopKeyboard privateInput;
    static boolean privateEditor() { return privateInput != null; }

    private void clearInput() {
        if (privateInput == this) privateInput = null;
        retire();
    }
    private View bar;
    private volatile long generation;

    static long session() {
        DesktopKeyboard ime = visible;
        return ime == null ? 0 : ime.generation;
    }

    static int ownerInsert(long session, String text) {
        DesktopKeyboard ime = visible;
        if (ime == null) return OwnerIme.UNAVAILABLE;
        if (session == 0 || session != ime.generation || !OwnerIme.valid(text)) {
            return OwnerIme.DENIED;
        }
        OwnerRequest request = new OwnerRequest();
        try {
            send(null, "insert", text, -1, () -> {
                KeyguardManager lock = ime.getSystemService(KeyguardManager.class);
                return visible == ime && ime.generation == session && lock != null
                        && !lock.isKeyguardLocked() && !lock.isDeviceLocked()
                        && ime.getSystemService(PowerManager.class).isInteractive();
            }, request);
            return OwnerIme.SENT;
        } catch (Exception failed) {
            return request.failure;
        }
    }

    private static final class OwnerRequest {
        volatile int failure = OwnerIme.DENIED;
    }

    @Override public View onCreateInputView() {
        FrameLayout strip = new FrameLayout(this);
        strip.setBackgroundColor(ConsoleView.CANVAS);
        int inset = ConsoleView.dp(this, 10), gap = ConsoleView.dp(this, 6);
        strip.setPadding(inset, gap, inset, gap);
        Button button = new Button(this);
        button.setText("NaiWa 电脑键盘   ·   轻触切换输入法");
        button.setTextSize(14);
        button.setAllCaps(false);
        ConsoleView.style(button, 0xff11191e, 0xffdef3ee, ConsoleView.EDGE);
        ConsoleView.dot(button, ConsoleView.MINT);
        button.setOnClickListener(v -> getSystemService(InputMethodManager.class).showInputMethodPicker());
        strip.addView(button, FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT);
        bar = button;
        return strip;
    }

    private void retire() {
        if (visible == this) visible = null;
        generation++;
    }

    @Override public boolean onEvaluateFullscreenMode() { return false; }
    @Override public void onStartInput(EditorInfo info, boolean restarting) {
        retire();
        privateInput = info != null && secret(info.inputType) ? this : null;
        super.onStartInput(info, restarting);
    }
    @Override public void onStartInputView(EditorInfo info, boolean restarting) {
        super.onStartInputView(info, restarting);
        generation++;
        visible = this;
    }
    @Override public void onFinishInputView(boolean finishing) {
        retire();
        super.onFinishInputView(finishing);
    }
    @Override public void onFinishInput() { clearInput(); super.onFinishInput(); }
    @Override public void onUnbindInput() { clearInput(); super.onUnbindInput(); }
    @Override public void onDestroy() { clearInput(); super.onDestroy(); }

    static boolean secret(int input) {
        int c = input & InputType.TYPE_MASK_CLASS;
        int v = input & InputType.TYPE_MASK_VARIATION;
        return (c == InputType.TYPE_CLASS_NUMBER && v == InputType.TYPE_NUMBER_VARIATION_PASSWORD)
                || (c == InputType.TYPE_CLASS_TEXT && (v == InputType.TYPE_TEXT_VARIATION_PASSWORD
                || v == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
                || v == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD));
    }

    static boolean available() { return visible != null; }

    static void manual(String name, String text, BooleanSupplier valid) throws Exception {
        send(null, name, text, -1, valid, new OwnerRequest());
    }

    static BooleanSupplier send(String pkg, String name, String text, BooleanSupplier valid) throws Exception {
        return send(pkg, name, text, -1, valid);
    }

    static BooleanSupplier send(String pkg, String name, String text, int selectionEnd, BooleanSupplier valid)
            throws Exception {
        return send(pkg, name, text, selectionEnd, valid, null);
    }

    private static BooleanSupplier send(String pkg, String name, String text, int selectionEnd,
                                        BooleanSupplier valid, OwnerRequest manual) throws Exception {
        if (Looper.myLooper() == Looper.getMainLooper()) throw new IOException();
        DesktopKeyboard ime = visible;
        if (ime == null) throw new IOException();
        long revision = ime.generation;
        long deadline = SystemClock.elapsedRealtime() + 400;
        FutureTask<Boolean> work = new FutureTask<>(() -> {
            if (ime != visible || revision != ime.generation || !ime.getCurrentInputStarted()
                    || !ime.isInputViewShown() || ime.bar == null || !ime.bar.isShown()
                    || ime.bar.getDisplay() == null || ime.bar.getDisplay().getDisplayId() != Display.DEFAULT_DISPLAY) {
                return false;
            }
            EditorInfo field = ime.getCurrentInputEditorInfo();
            InputConnection input = ime.getCurrentInputConnection();
            if (manual != null && (field == null || input == null)) {
                manual.failure = OwnerIme.UNAVAILABLE;
                return false;
            }
            if (field == null || input == null || (pkg != null && !pkg.equals(field.packageName))
                    || (manual == null && (pkg == null || field.inputType == InputType.TYPE_NULL
                            || secret(field.inputType)))
                    || !valid.getAsBoolean() || SystemClock.elapsedRealtime() > deadline) return false;
            if (manual != null) {
                manual.failure = OwnerIme.UNKNOWN;
            }
            if ("insert".equals(name)) return input.commitText(text, 1);
            int code;
            switch (name) {
                // The context-menu action can open floating application panels over the editor.
                case "select_all":
                    if (manual != null) {
                        int ctrl = KeyEvent.META_CTRL_ON | KeyEvent.META_CTRL_LEFT_ON;
                        long time = SystemClock.uptimeMillis();
                        return input.sendKeyEvent(new KeyEvent(time, time, KeyEvent.ACTION_DOWN,
                                KeyEvent.KEYCODE_A, 0, ctrl)) && input.sendKeyEvent(new KeyEvent(
                                time, time, KeyEvent.ACTION_UP, KeyEvent.KEYCODE_A, 0, ctrl));
                    }
                    return selectionEnd > 0 && selectionEnd <= EditorCommit.LIMIT
                        && input.setSelection(0, selectionEnd);
                case "newline": return input.commitText("\n", 1);
                case "delete": code = KeyEvent.KEYCODE_DEL; break;
                case "tab": code = KeyEvent.KEYCODE_TAB; break;
                case "enter": code = KeyEvent.KEYCODE_ENTER; break;
                case "escape": code = KeyEvent.KEYCODE_ESCAPE; break;
                case "space": return input.commitText(" ", 1);
                case "up": code = KeyEvent.KEYCODE_DPAD_UP; break;
                case "down": code = KeyEvent.KEYCODE_DPAD_DOWN; break;
                case "left": code = KeyEvent.KEYCODE_DPAD_LEFT; break;
                case "right": code = KeyEvent.KEYCODE_DPAD_RIGHT; break;
                default: return false;
            }
            ime.sendDownUpKeyEvents(code);
            return true;
        });
        if (!new Handler(Looper.getMainLooper()).post(work)) throw new IOException();
        try {
            if (!work.get(600, TimeUnit.MILLISECONDS)) throw new IOException();
        } finally {
            work.cancel(false);
        }
        // A read-back belongs only to the same still-visible input session.
        return () -> visible == ime && ime.generation == revision;
    }
}
