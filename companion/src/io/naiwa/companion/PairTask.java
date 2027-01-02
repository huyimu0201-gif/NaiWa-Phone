// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.app.Activity;
import android.app.AlertDialog;
import android.view.WindowManager;
import java.io.IOException;
import java.net.Socket;
import java.security.cert.X509Certificate;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

final class PairTask implements PairProtocol.Device {
    private final Activity activity;
    private final Pairing pairing;
    private final Pairing.Lan lan;
    private final PairProtocol.Invite invite;
    private final PairProtocol protocol;
    private final CountDownLatch choice = new CountDownLatch(1);
    private final Consumer<String> result;
    private AlertDialog dialog;
    private volatile boolean approved;
    private volatile String stopped;

    PairTask(Activity activity, Pairing pairing, String text, Consumer<String> result) throws Exception {
        this.activity = activity;
        this.pairing = pairing;
        this.result = result;
        long now = System.currentTimeMillis() / 1000;
        invite = text == null ? null : new PairProtocol.Invite(text, now);
        lan = Pairing.lan(activity);
        protocol = new PairProtocol(this, lan.address, invite == null ? 90 : invite.expires - now);
    }

    void start() {
        show(invite == null ? "等待电脑恢复回执" : "正在验证电脑",
                "请保持当前页面和网络。只配对，不授予操控。", false);
        new Thread(() -> {
            while (stopped == null) {
                try {
                    Thread.sleep(400);
                    protocol.check();
                } catch (Exception e) {
                    stop(e instanceof PairingChecks.Issue ? e.getMessage() : PairingChecks.CHANGED);
                }
            }
        }, "NaiWa LAN check").start();
        new Thread(() -> {
            String message = "双方已核验回执。请另行选择仅观看或本次允许操控，并确认录屏。";
            try {
                if (invite == null) protocol.recover(pairing.recovery());
                else protocol.pair(invite);
            } catch (PairingChecks.Issue issue) { message = issue.getMessage(); }
            catch (Exception failure) { message = protocol.failure; }
            stop(message);
            activity.runOnUiThread(() -> {
                dialog.dismiss();
                result.accept(stopped);
            });
        }, "NaiWa pair").start();
    }

    synchronized void stop(String reason) {
        if (stopped != null) return;
        stopped = reason;
        choice.countDown();
        protocol.close();
    }

    private void show(String title, String message, boolean compare) {
        if (dialog != null) dialog.dismiss();
        AlertDialog.Builder builder = new AlertDialog.Builder(activity)
                .setTitle(title).setMessage(message)
                .setNegativeButton("取消", (d, w) -> stop(PairProtocol.CANCEL));
        if (compare) builder.setPositiveButton("核对码一致，确认配对", (d, w) -> {
            if (stopped != null) return;
            approved = true;
            choice.countDown();
            show("等待双向验证", "请在电脑确认相同的核对码。完成前不会开启投屏。", false);
        });
        dialog = builder.create();
        dialog.setOnCancelListener(d -> stop(PairProtocol.CANCEL));
        dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        dialog.show();
        if (compare) dialog.getButton(AlertDialog.BUTTON_POSITIVE).setFilterTouchesWhenObscured(true);
    }

    @Override public void check() throws Exception {
        if (stopped != null || MirrorService.running != null) throw new IOException();
        Pairing.Lan current = Pairing.lan(activity);
        if (!lan.network.equals(current.network) || !lan.address.equals(current.address))
            throw new PairingChecks.Issue(PairingChecks.CHANGED);
    }

    @Override public Socket socket() throws IOException {
        return lan.network.getSocketFactory().createSocket();
    }

    @Override public X509Certificate identity() throws Exception { return Pairing.identity(); }

    @Override public PinnedTls server(X509Certificate desktop) throws Exception {
        pairing.requireSame(desktop);
        return Pairing.serverContext(desktop);
    }

    @Override public boolean confirm(PairProtocol.Record record, String code) throws Exception {
        String name = "NaiWa Desktop · " + record.alias;
        String phone = Wire.hex(record.phone).substring(0, 10);
        activity.runOnUiThread(() -> {
            if (stopped == null && !activity.isFinishing() && !activity.isDestroyed())
                show("核对码  " + code, name + "\n本机 Companion · " + phone
                        + "\n请核对电脑上相同的六位数字。仅建立信任，不授予录屏、操控或文件权限。", true);
        });
        return choice.await(90, TimeUnit.SECONDS) && approved;
    }

    @Override public synchronized void persist(PairProtocol.Record record, boolean done) throws Exception {
        protocol.check();
        pairing.persist(record, done);
    }
}
