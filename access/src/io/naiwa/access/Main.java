// SPDX-License-Identifier: Apache-2.0
package io.naiwa.access;

import android.accessibilityservice.AccessibilityServiceInfo;
import android.app.UiAutomation;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.SystemClock;
import android.util.SparseArray;
import android.view.accessibility.AccessibilityEvent;

import org.json.JSONObject;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

/** Runs only on the user's authorized adb transport. No listener, shell or clipboard API. */
public final class Main {
    private long revision = 1;
    private final SparseArray<String> focusSessions = new SparseArray<>();

    private synchronized void changed(AccessibilityEvent event) {
        if (event.getEventType() == AccessibilityEvent.TYPE_VIEW_FOCUSED) {
            focusSessions.remove(event.getWindowId());
        }
        revision++;
        notifyAll();
    }

    synchronized String focusSession(int window) {
        String current = focusSessions.get(window);
        if (current == null) {
            if (focusSessions.size() >= 64) focusSessions.clear();
            current = UUID.randomUUID().toString();
            focusSessions.put(window, current);
        }
        return current;
    }

    synchronized long version() {
        return revision;
    }

    private synchronized boolean await(long previous, int millis) throws InterruptedException {
        long stop = SystemClock.elapsedRealtime() + Math.max(0, Math.min(millis, 150));
        long left;
        while (previous == revision && (left = stop - SystemClock.elapsedRealtime()) > 0) {
            wait(left);
        }
        return previous != revision;
    }

    private UiAutomation automation(Looper looper) throws Exception {
        // Public instrumentation normally supplies this binder. app_process has no instrumentation.
        Object transport = Class.forName("android.app.UiAutomationConnection")
                .getDeclaredConstructor().newInstance();
        Class<?> binderType = Class.forName("android.app.IUiAutomationConnection");
        UiAutomation ui = UiAutomation.class.getConstructor(Looper.class, binderType)
                .newInstance(looper, transport);
        UiAutomation.class.getMethod("connect", int.class)
                .invoke(ui, UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);
        AccessibilityServiceInfo info = ui.getServiceInfo();
        info.flags |= AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
                | AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS
                | AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS;
        info.eventTypes = AccessibilityEvent.TYPES_ALL_MASK;
        info.notificationTimeout = 0;
        ui.setServiceInfo(info);
        ui.setOnAccessibilityEventListener(this::changed);
        return ui;
    }

    private void serve(UiAutomation ui) throws Exception {
        DataInputStream in = new DataInputStream(new FileInputStream(FileDescriptor.in));
        DataOutputStream out = new DataOutputStream(new FileOutputStream(FileDescriptor.out));
        Observation reader = new Observation(this, ui);
        int last = 0;
        for (;;) {
            int length = in.readInt();
            if (length < 2 || length > 32768) return;
            byte[] body = new byte[length];
            in.readFully(body);
            JSONObject request = new JSONObject(new String(body, StandardCharsets.UTF_8));
            int id = request.getInt("id");
            if (id != ++last) return;
            int display = request.optInt("display", -1);
            JSONObject result = new JSONObject().put("id", id).put("display", display);
            try {
                String op = request.getString("op");
                switch (op) {
                    case "observe":
                        reader.read(display, request.optBoolean("focus_only", false), result);
                        break;
                    case "input_guard":
                        reader.read(display, false, result, request);
                        break;
                    case "frame":
                        reader.frame(display, request, result);
                        break;
                    case "wait":
                        result.put("changed", await(request.getLong("revision"), request.getInt("ms")));
                        break;
                    case "edit":
                        reader.edit(display, request, result);
                        break;
                    case "owner_insert":
                        result.put("status", reader.ownerInsert(display, request));
                        break;
                    default:
                        return;
                }
                result.put("ok", true);
            } catch (Exception denied) {
                // Never echo a request, an exception, or a partially collected tree.
                result = new JSONObject().put("id", id).put("display", display).put("ok", false);
            }
            byte[] reply = result.toString().getBytes(StandardCharsets.UTF_8);
            if (reply.length > 2097152) return;
            out.writeInt(reply.length);
            out.write(reply);
            out.flush();
        }
    }

    @SuppressWarnings("deprecation")
    public static void main(String[] args) {
        HandlerThread callback = new HandlerThread("NaiWaEvents");
        UiAutomation ui = null;
        try {
            if (Looper.getMainLooper() == null) Looper.prepareMainLooper();
            callback.start();
            Main entry = new Main();
            ui = entry.automation(callback.getLooper());
            entry.serve(ui);
        } catch (Throwable closed) {
            // EOF, invalid transport or unsupported platform. Fail closed without printing UI data.
        } finally {
            if (ui != null) {
                try {
                    UiAutomation.class.getMethod("disconnect").invoke(ui);
                } catch (Exception ignored) { }
            }
            callback.quitSafely();
        }
        System.exit(0);
    }
}
