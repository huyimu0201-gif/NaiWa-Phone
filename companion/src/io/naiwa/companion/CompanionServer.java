// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.util.DisplayMetrics;
import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.security.cert.X509Certificate;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Semaphore;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;
import org.json.JSONObject;

/** One pinned computer, one live display lease, separate control and encoded video streams. */
final class CompanionServer implements AutoCloseable {
    static final int PORT = 42961;
    private final MirrorService owner;
    private final SSLServerSocket listener;
    private final PinnedTls tls;
    private final Set<SSLSocket> clients = ConcurrentHashMap.newKeySet();
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(
            0, 8, 20, TimeUnit.SECONDS, new SynchronousQueue<>());
    private final Semaphore available = new Semaphore(1);
    private volatile Session active;
    private volatile boolean stopped;

    CompanionServer(MirrorService service, InetAddress local, X509Certificate desktop) throws Exception {
        owner = service;
        tls = Pairing.serverContext(desktop);
        listener = tls.bind(new InetSocketAddress(local, PORT));
    }

    void serve() throws IOException {
        try {
            while (!stopped) {
                SSLSocket client = (SSLSocket) listener.accept();
                clients.add(client);
                if (stopped || !owner.usable() || !client.getInetAddress().isSiteLocalAddress()) {
                    drop(client);
                    continue;
                }
                try { workers.execute(() -> handle(client)); }
                catch (RuntimeException overloaded) { drop(client); }
            }
        } finally { close(); }
    }

    private static JSONObject next(DataInputStream input, int seq, int length) throws Exception {
        JSONObject body = new JSONObject(Wire.read(input, length));
        if (body.getInt("v") != 1 || body.getLong("seq") != seq) throw new IOException();
        return body;
    }

    private static JSONObject answer(int seq) throws Exception {
        return new JSONObject().put("v", 1).put("seq", seq).put("ok", true);
    }

    private void handle(SSLSocket client) {
        try {
            tls.verify(client);
            if (!owner.usable() || stopped) return;
            DataInputStream in = new DataInputStream(client.getInputStream());
            JSONObject body = next(in, 1, in.readInt());
            String op = body.getString("op");
            int capacity = "open".equals(op) || "info".equals(op) ? Wire.CONTROL_BUFFER : 32 * 1024;
            DataOutputStream out = new DataOutputStream(new BufferedOutputStream(
                    client.getOutputStream(), capacity));
            switch (op) {
                case "info":
                    Wire.write(out, answer(1).put("active", owner.usable())
                            .put("brand", android.os.Build.MANUFACTURER)
                            .put("api", android.os.Build.VERSION.SDK_INT)
                            .put("encoder", Capture.available())
                            .put("keyboard", owner.ownerControl() && DesktopKeyboard.available())
                            .put("access", owner.ownerControl()).toString());
                    break;
                case "open":
                    if (!available.tryAcquire()) { Wire.write(out, answer(1).put("ok", false).toString()); break; }
                    try (Session session = new Session(client, new Capture(owner, body))) {
                        active = session;
                        if (!stopped && owner.usable()) session.serve(in, out);
                    } finally {
                        active = null;
                        owner.streamChanged();
                        available.release();
                    }
                    break;
                case "video":
                    Session selected = active;
                    if (selected == null || !selected.attach(client, body.getString("lease"))) break;
                    try {
                        Wire.write(out, answer(1).toString());
                        selected.capture.reset();
                        selected.capture.send(out);
                    } finally { selected.close(); }
                    break;
                case "put":
                case "get":
                    client.setSoTimeout(15_000);
                    owner.files.run(body, in, out);
                    break;
                case "directory":
                    Session lease = active;
                    if (lease == null || !lease.valid() || !lease.token.equals(body.getString("lease"))) {
                        Wire.write(out, answer(1).put("ok", false).toString());
                        break;
                    }
                    client.setSoTimeout(30_000);
                    owner.files.directory(in, out, lease::valid);
                    break;
                default: Wire.write(out, answer(1).put("ok", false).toString());
            }
        } catch (Exception invalid) {
            // A lost receipt is ambiguous. Never send a second response, retry, or log payloads.
        } finally { drop(client); }
    }

    private final class Session implements AutoCloseable {
        final SSLSocket control;
        final Capture capture;
        final SafeAccess.Lease access = new SafeAccess.Lease();
        final byte[] lease = Wire.tokenBytes();
        final String token = Wire.hex(lease);
        final AtomicBoolean closed = new AtomicBoolean();
        volatile SSLSocket video;
        volatile boolean received;

        Session(SSLSocket channel, Capture current) {
            control = channel;
            capture = current;
        }

        synchronized boolean attach(SSLSocket socket, String supplied) {
            if (closed.get() || video != null || !token.equals(supplied)) return false;
            video = socket;
            return true;
        }

        boolean valid() {
            return !stopped && !closed.get() && owner.usable() && video != null
                    && active == this && capture.matches(owner.physical());
        }

        private synchronized boolean acceptStop(JSONObject request) {
            // This session owns the single display slot through the final reply.
            return request.length() == 4 && token.equals(request.opt("lease"))
                    && valid() && owner.acceptStop(CompanionServer.this);
        }

        void serve(DataInputStream channel, DataOutputStream output) throws Exception {
            JSONObject opening = capture.describe(answer(1)).put("lease", token)
                    .put("touch", true).put("pointer_v", 1).put("frame_receipt", true);
            // A full-display resize callback can arrive after open on API 34+.
            if (owner.ownerControl()) opening.put("access", true);
            Wire.write(output, opening.toString());
            owner.streamChanged();
            control.setSoTimeout(65_000);
            // Even the largest pointer frame (94 bytes) fits in a single buffered TLS read.
            DataInputStream input = new DataInputStream(new BufferedInputStream(channel, 128));
            PointerWire pointer = new PointerWire();
            int seq = 1;
            while (!stopped && !closed.get() && owner.usable()) {
                int header = input.readInt();
                if (++seq < 2) throw new IOException();
                if (header < 0) {
                    boolean accepted = pointer.read(input, header, seq, lease);
                    if (!valid()) break;
                    if (accepted) {
                        try { accepted = access.pointer(owner, pointer, this::valid); }
                        catch (Exception refused) { accepted = false; }
                    }
                    if (!valid()) break;
                    PointerWire.reply(output, seq, accepted);
                    continue;
                }
                JSONObject body = next(input, seq, header);
                if (!valid()) break;
                JSONObject reply = answer(seq);
                // Only this already authenticated, ordered control stream can end
                // the current projection. Never expose it through act or a new socket.
                if ("stop_wireless".equals(body.opt("op"))) {
                    if (!acceptStop(body)) {
                        Wire.write(output, reply.put("ok", false).toString());
                        continue;
                    }
                    try {
                        Wire.write(output, reply.put("stopping", true).put("lease", token).toString());
                    } finally {
                        // Closing this listener also ends this MirrorService's listen loop.
                        // An interrupted receipt cannot undo an accepted revocation.
                        CompanionServer.this.close();
                    }
                    return;
                }
                try {
                    switch (body.getString("op")) {
                        case "first_frame":
                            if (received || body.length() != 4 || !token.equals(body.opt("lease")))
                                throw new IOException();
                            received = true;
                            reply.put("lease", token).put("access", owner.canControl());
                            owner.streamChanged();
                            break;
                        case "snapshot": access.snapshot(owner, reply); break;
                        case "wait": reply.put("revision", SafeAccess.await(
                                body.getLong("since"), body.getInt("ms"))); break;
                        case "packages": reply.put("packages", SafeAccess.packages(
                                owner, body.getString("query"))); break;
                        case "applications": reply.put("apps", SafeAccess.applications(owner)); break;
                        case "manual":
                            if (!token.equals(body.opt("lease"))) throw new IOException();
                            access.manual(owner, body, reply, this::valid);
                            break;
                        case "act": access.act(owner, body, reply, this::valid); break;
                        case "idr": capture.reset(); break;
                        case "ping": reply.put("access", owner.canControl()); break;
                        default: throw new IOException();
                    }
                } catch (Exception refused) {
                    reply = answer(seq).put("ok", false);
                }
                if (!valid()) break;
                Wire.write(output, reply.toString());
            }
        }

        @Override public synchronized void close() {
            if (!closed.compareAndSet(false, true)) return;
            access.drag.release();
            SafeAccess.changed();
            drop(control);
            if (video != null) drop(video);
            capture.close();
        }
    }

    boolean connected() {
        Session current = active;
        return current != null && !current.closed.get();
    }

    boolean receivedFrame() {
        Session current = active;
        return current != null && current.received && current.valid();
    }

    void geometry(DisplayMetrics metrics) {
        Session session = active;
        if (session != null && !session.capture.matches(metrics)) session.close();
    }

    void releaseDrag() {
        Session session = active;
        if (session != null) session.access.drag.release();
    }

    private void drop(SSLSocket client) {
        if (clients.remove(client)) {
            try { client.close(); } catch (IOException ignored) {}
        }
    }

    @Override public void close() {
        stopped = true;
        try { listener.close(); } catch (IOException ignored) {}
        Session current = active;
        if (current != null) current.close();
        for (SSLSocket client : clients) drop(client);
        workers.shutdownNow();
    }
}
