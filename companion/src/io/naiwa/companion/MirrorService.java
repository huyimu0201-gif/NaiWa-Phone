// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.app.Activity;
import android.app.KeyguardManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.view.Display;
import android.view.Surface;
import java.io.IOException;
import java.net.BindException;

/** One projection grant per foreground session. No boot receiver or automatic restart. */
public final class MirrorService extends Service {
    private static final String CHANNEL = "naiwa-mirror";
    static volatile MirrorService running;
    static volatile Runnable listener;
    static volatile String status = "未投屏";
    final Transfers files = new Transfers(this);
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Object displayLock = new Object();
    private boolean control;
    private volatile String stoppedMessage;
    private Pairing.Lan lan;
    private ConnectivityManager connectivity;
    volatile boolean selectingFile;
    private volatile ProjectionGuard scope = new ProjectionGuard(false, true);
    private volatile CompanionServer server;
    private MediaProjection projection;
    private VirtualDisplay mirror;
    private Surface attached;
    private boolean observing;
    private final BroadcastReceiver screenOff = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent event) {
            stopSharing("手机熄屏，投屏已停止。解锁后请重新确认投屏。");
        }
    };

    private static void update(String value) {
        status = value;
        refreshPanel();
    }

    static void refreshPanel() {
        Runnable changed = listener;
        if (changed != null) changed.run();
    }

    private final MediaProjection.Callback revoked = new MediaProjection.Callback() {
        @Override public void onStop() { stopSharing("系统已结束录屏。请重新确认投屏许可。"); }

        // Added to the public API in 34. Keep this callback compilable with API 31 stubs.
        public void onCapturedContentResize(int width, int height) {
            scope.resize(width, height);
            if (!ownerControl()) releaseDrag();
            streamChanged();
            SafeAccess.changed();
        }

        public void onCapturedContentVisibilityChanged(boolean visible) {
            scope.visibility(visible);
            if (!visible) releaseDrag();
            streamChanged();
            SafeAccess.changed();
        }
    };

    // A grant belongs to the original LAN only. Do not migrate a live listener to another network.
    private final ConnectivityManager.NetworkCallback networkChanges = new ConnectivityManager.NetworkCallback() {
        private void lost(String reason) {
            if (running == MirrorService.this) stopSharing("投屏已停止，配对已保留。" + reason);
        }

        @Override public void onAvailable(Network network) {
            if (!lan.network.equals(network)) lost(PairingChecks.CHANGED);
        }

        @Override public void onLost(Network network) {
            if (lan.network.equals(network)) lost(PairingChecks.NETWORK);
        }

        @Override public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) {
            if (!lan.network.equals(network)) return;
            try { Pairing.checkTransport(caps); }
            catch (PairingChecks.Issue issue) { lost(issue.getMessage()); }
        }

        @Override public void onLinkPropertiesChanged(Network network, LinkProperties link) {
            if (!lan.network.equals(network)) return;
            try {
                if (!lan.address.equals(Pairing.address(link))) lost(PairingChecks.CHANGED);
            } catch (PairingChecks.Issue issue) { lost(issue.getMessage()); }
        }
    };

    private final DisplayManager.DisplayListener changes = new DisplayManager.DisplayListener() {
        @Override public void onDisplayAdded(int id) {}
        @Override public void onDisplayRemoved(int id) {
            if (id == Display.DEFAULT_DISPLAY) stopSelf();
        }
        @Override public void onDisplayChanged(int id) {
            CompanionServer current = server;
            if (id == Display.DEFAULT_DISPLAY && current != null) current.geometry(physical());
        }
    };

    @Override public IBinder onBind(Intent request) { return null; }

    static boolean notificationsEnabled(Context context) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        NotificationChannel channel = manager.getNotificationChannel(CHANNEL);
        return manager.areNotificationsEnabled() && (channel == null
                || channel.getImportance() != NotificationManager.IMPORTANCE_NONE);
    }

    private void showNotification() {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(
                CHANNEL, "加密投屏", NotificationManager.IMPORTANCE_LOW));
        if (!notificationsEnabled(this) || manager.getNotificationChannel(CHANNEL) == null) {
            throw new SecurityException();
        }
        PendingIntent show = PendingIntent.getActivity(this, 1, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        PendingIntent end = PendingIntent.getService(this, 2,
                new Intent(this, MirrorService.class).setAction("stop"),
                PendingIntent.FLAG_IMMUTABLE);
        Notification notice = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.mark).setContentTitle("NaiWa Companion")
                .setContentText("录屏授权已开启 · 点击管理或停止")
                .setContentIntent(show).setOngoing(true).setCategory(Notification.CATEGORY_SERVICE)
                .addAction(new Notification.Action.Builder(
                        android.graphics.drawable.Icon.createWithResource(this, R.drawable.mark),
                        "停止投屏", end).build()).build();
        startForeground(1, notice, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
    }

    void stopSharing() {
        stopSharing("投屏已停止，配对已保留。");
    }

    private void stopSharing(String reason) {
        if (stoppedMessage == null) stoppedMessage = reason;
        scope.revoke();
        releaseDrag();
        files.cancel();
        stopSelf();
    }

    @Override public int onStartCommand(Intent request, int flags, int id) {
        if (request == null || "stop".equals(request.getAction())) {
            stopSharing();
            return START_NOT_STICKY;
        }
        if (running != null) return START_NOT_STICKY;
        String failure = "未能启动投屏，请重新确认录屏许可。";
        try {
            Intent grant = request.getParcelableExtra("consent");
            if (grant == null) throw new SecurityException();
            control = request.getBooleanExtra("control", false);
            if (control && !SafeAccess.ready()) {
                failure = "无障碍服务已断开，未启动投屏。请重新授权并确认本次操控。";
                throw new SecurityException();
            }
            scope = new ProjectionGuard(control, Build.VERSION.SDK_INT >= 34);
            failure = "无法显示投屏通知，请检查通知权限和「加密投屏」通知类别。";
            showNotification();
            failure = "未能建立录屏，请重新确认录屏许可。";
            projection = getSystemService(MediaProjectionManager.class)
                    .getMediaProjection(Activity.RESULT_OK, grant);
            if (projection == null) throw new SecurityException();
            projection.registerCallback(revoked, main);
            getSystemService(DisplayManager.class).registerDisplayListener(changes, main);
            registerReceiver(screenOff, new IntentFilter(Intent.ACTION_SCREEN_OFF));
            observing = true;
            failure = PairingChecks.UNKNOWN;
            lan = Pairing.lan(this);
            ConnectivityManager manager = getSystemService(ConnectivityManager.class);
            manager.registerDefaultNetworkCallback(networkChanges, main);
            connectivity = manager;
            running = this;
            update("正在建立本地加密通道…");
            new Thread(this::listen, "NaiWa TLS").start();
        } catch (PairingChecks.Issue issue) {
            stopSharing(issue.getMessage());
        } catch (RuntimeException unavailable) {
            stopSharing(failure);
        }
        return START_NOT_STICKY;
    }

    private void listen() {
        try {
            try { files.recover(); }
            catch (Exception unavailable) { /* A failed cleanup blocks only future receives. */ }
            Pairing.Lan current = Pairing.lan(this);
            if (!current.network.equals(lan.network) || !current.address.equals(lan.address)) {
                throw new PairingChecks.Issue(PairingChecks.CHANGED);
            }
            CompanionServer endpoint = new CompanionServer(this, lan.address, new Pairing(this).client());
            server = endpoint;
            if (running != this || stoppedMessage != null) { endpoint.close(); return; }
            main.post(() -> {
                if (running == this && stoppedMessage == null) update("录屏已授权，等待电脑连接。");
            });
            endpoint.serve();
        } catch (PairingChecks.Issue issue) {
            if (stoppedMessage == null) stoppedMessage = issue.getMessage();
        } catch (BindException unavailable) {
            if (stoppedMessage == null) stoppedMessage = "无法监听手机局域网地址。请检查网络和端口占用，再重新确认投屏。";
        } catch (Exception error) {
            // Local, redacted failure only. Never log network coordinates or certificate material.
            if (stoppedMessage == null) stoppedMessage = "加密通道不可用，请核对两端证书和网络后重新确认投屏。";
        } finally {
            main.post(() -> { if (running == this) stopSelf(); });
        }
    }

    /** Revocation doesn't grant input. The listener exits after flushing the final receipt. */
    boolean acceptStop(CompanionServer source) {
        if (source != server || !usable()) return false;
        scope.revoke();
        files.cancel();
        stoppedMessage = "已配对电脑结束了本次投屏。配对已保留。";
        return true;
    }

    DisplayMetrics physical() {
        DisplayMetrics metrics = new DisplayMetrics();
        getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY).getRealMetrics(metrics);
        return metrics;
    }

    int rotation() {
        return getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY).getRotation();
    }

    void attach(Surface surface, int width, int height, int density) throws IOException {
        synchronized (displayLock) {
            if (!usable() || attached != null) throw new IOException();
            if (mirror == null) {
                mirror = projection.createVirtualDisplay("NaiWa", width, height, density,
                        DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, surface,
                        new VirtualDisplay.Callback() {
                            @Override public void onStopped() { stopSelf(); }
                        }, main);
            } else {
                mirror.resize(width, height, density);
                mirror.setSurface(surface);
            }
            if (mirror == null) throw new IOException();
            attached = surface;
        }
    }

    void detach(Surface target) {
        synchronized (displayLock) {
            if (target == null || target != attached) return;
            attached = null;
            if (mirror != null) {
                try { mirror.setSurface(null); } catch (RuntimeException stopped) { stopSelf(); }
            }
        }
    }

    boolean usable() {
        return running == this && stoppedMessage == null && !getSystemService(KeyguardManager.class).isDeviceLocked();
    }

    void streamChanged() {
        main.post(() -> { if (usable()) refreshPanel(); });
    }

    boolean receivedFrame() {
        CompanionServer current = server;
        return current != null && current.receivedFrame();
    }

    String waitState() {
        CompanionServer current = server;
        return current != null && current.connected() ? "等待首帧" : "等待电脑连接";
    }

    String streamStatus() {
        if (endpoint().isEmpty()) return status;
        if (!receivedFrame()) return "录屏已授权，" + waitState() + "。请在电脑连接主屏。";
        return "电脑已收到首帧 · " + (canControl() ? "可操控" : "仅观看")
                + "。此页受保护，切到普通应用后才能看到画面。";
    }

    String endpoint() {
        if (server == null || stoppedMessage != null || lan == null) return "";
        return lan.address.getHostAddress() + ":" + CompanionServer.PORT;
    }

    // Manual input needs an opted-in, live full-display projection, never a readable tree.
    boolean ownerControl() {
        if (!usable() || !control || !SafeAccess.ready()) return false;
        DisplayMetrics display = physical();
        return scope.permits(display.widthPixels, display.heightPixels);
    }

    boolean canControl() { return !selectingFile && ownerControl(); }

    void releaseDrag() {
        CompanionServer current = server;
        if (current != null) current.releaseDrag();
    }

    @Override public void onDestroy() {
        if (running == this) running = null;
        scope.revoke();
        files.cancel();
        SafeAccess.changed();
        if (observing) unregisterReceiver(screenOff);
        if (connectivity != null) connectivity.unregisterNetworkCallback(networkChanges);
        getSystemService(DisplayManager.class).unregisterDisplayListener(changes);
        CompanionServer current = server;
        if (current != null) new Thread(current::close, "NaiWa close").start();
        synchronized (displayLock) {
            attached = null;
            if (mirror != null) mirror.release();
            mirror = null;
            if (projection != null) {
                projection.unregisterCallback(revoked);
                projection.stop();
            }
        }
        stopForeground(STOP_FOREGROUND_REMOVE);
        update(stoppedMessage != null ? stoppedMessage : "投屏已停止，配对已保留。");
        super.onDestroy();
    }
}
