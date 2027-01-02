// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import java.io.ByteArrayInputStream;
import java.io.Closeable;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.security.interfaces.ECPublicKey;
import java.util.Arrays;
import java.util.Base64;
import java.util.Collections;
import java.util.Locale;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import javax.security.auth.x500.X500Principal;

/** The invitation is never an identity. Recovery only runs the pinned, reverse protocol. */
final class PairProtocol implements Closeable {
    static final String BAD_CODE = "请扫电脑上的 Companion 码。系统无线调试码无法使用。请更新两端到 0.6.0 扫码版或用手工证书。";
    static final String EXPIRED = "邀请已过期，请在电脑重新生成。";
    static final String CHANGED = "已保存的电脑证书不同。旧配对未改变，换机请先手动解除。";
    static final String VERIFY = "电脑证书或回执有误，请在电脑取消并核对身份。";
    static final String FORWARD = "手机无法验证电脑。请检查电脑选中的网卡、网络隔离、防火墙和邀请时限。";
    static final String REVERSE = "电脑未能完成回连验证。请检查回程网卡与防火墙，或恢复待完成的回执。";
    static final String CANCEL = "本次核对已取消。请在电脑重新生成。";

    interface Device {
        Socket socket() throws Exception;
        PinnedTls server(X509Certificate desktop) throws Exception;
        X509Certificate identity() throws Exception;
        void check() throws Exception;
        boolean confirm(Record proposal, String code) throws Exception;
        void persist(Record record, boolean done) throws Exception;
    }

    static final class Record {
        final X509Certificate desktop;
        final byte[] phone, tx;
        final InetAddress address;
        final int port;
        final String alias;

        Record(X509Certificate desktop, byte[] phone, byte[] tx, InetAddress address, int port,
               String alias) throws IOException {
            if (!alias.matches("(phone|tablet)-[1-9][0-9]{0,2}") || tx.length != 32
                    || phone.length != 32 || port < 1024 || port == 42961 || port > 65535
                    || address.getAddress().length != 4 || !address.isSiteLocalAddress()) throw new IOException();
            this.desktop = desktop;
            this.phone = phone;
            this.tx = tx;
            this.address = address;
            this.port = port;
            this.alias = alias;
        }

        void write(DataOutputStream out) throws Exception {
            byte[] der = desktop.getEncoded();
            out.writeShort(der.length);
            out.write(der);
            out.write(phone);
            out.write(tx);
            out.write(address.getAddress());
            out.writeShort(port);
            out.writeUTF(alias);
        }

        static Record read(DataInputStream in) throws Exception {
            Record result = new Record(client(in), bytes(in, 32), bytes(in, 32),
                    InetAddress.getByAddress(bytes(in, 4)), in.readUnsignedShort(), in.readUTF());
            if (in.read() != -1) throw new IOException();
            return result;
        }
    }

    static final class Invite {
        final byte[] session, token, pin;
        final InetAddress host;
        final int port;
        final long expires;

        Invite(String text, long now) throws Exception {
            if (text.length() != 124 || !text.startsWith("NWP1")) throw new PairingChecks.Issue(BAD_CODE);
            byte[] data;
            try { data = Base64.getDecoder().decode(text.substring(4)); }
            catch (IllegalArgumentException wrong) { throw new PairingChecks.Issue(BAD_CODE); }
            if (data.length != 90) throw new PairingChecks.Issue(BAD_CODE);
            DataInputStream in = new DataInputStream(new ByteArrayInputStream(data));
            session = bytes(in, 16);
            host = InetAddress.getByAddress(bytes(in, 4));
            port = in.readUnsignedShort();
            expires = Integer.toUnsignedLong(in.readInt());
            pin = bytes(in, 32);
            token = bytes(in, 32);
            if (!host.isSiteLocalAddress() || port < 1024) throw new PairingChecks.Issue(BAD_CODE);
            if (expires <= now || expires > now + 90) throw new PairingChecks.Issue(EXPIRED);
        }
    }

    private final Device device;
    private final InetAddress local;
    private final long deadline;
    volatile String failure = FORWARD;
    private volatile boolean closed;
    private final Closeable[] sockets = new Closeable[4];

    PairProtocol(Device device, InetAddress local, long seconds) {
        this.device = device;
        this.local = local;
        deadline = System.nanoTime() + Math.min(90, seconds) * 1_000_000_000L;
    }

    private synchronized <T extends Closeable> T track(T socket, int slot) throws IOException {
        if (closed) {
            socket.close();
            throw new IOException();
        }
        sockets[slot] = socket;
        return socket;
    }

    @Override public synchronized void close() {
        closed = true;
        for (Closeable socket : sockets) {
            if (socket != null) try { socket.close(); } catch (IOException ignored) {}
        }
    }

    void check() throws Exception {
        if (closed) throw new PairingChecks.Issue(CANCEL);
        if (System.nanoTime() >= deadline) throw new PairingChecks.Issue(EXPIRED);
        device.check();
    }

    private static byte[] bytes(DataInputStream in, int length) throws IOException {
        if (length < 1 || length > 4096) throw new IOException();
        byte[] value = new byte[length];
        in.readFully(value);
        return value;
    }

    private static X509Certificate client(DataInputStream in) throws Exception {
        byte[] der = bytes(in, in.readUnsignedShort());
        X509Certificate cert = PairingChecks.parseClient(der);
        if (!Arrays.equals(der, cert.getEncoded()) || !role(cert, "Desktop", "2"))
            throw new PairingChecks.Issue(VERIFY);
        return cert;
    }

    private static boolean role(X509Certificate cert, String name, String purpose) throws Exception {
        cert.checkValidity();
        cert.verify(cert.getPublicKey());
        return cert.getSubjectX500Principal().equals(new X500Principal("CN=NaiWa " + name))
                && cert.getSubjectX500Principal().equals(cert.getIssuerX500Principal())
                && cert.getBasicConstraints() < 0 && cert.getPublicKey() instanceof ECPublicKey
                && ((ECPublicKey) cert.getPublicKey()).getParams().getCurve().getField().getFieldSize() == 256
                && Collections.singletonList("1.3.6.1.5.5.7.3." + purpose).equals(cert.getExtendedKeyUsage())
                && (cert.getKeyUsage() == null || cert.getKeyUsage()[0]);
    }

    private static byte[] digest(X509Certificate cert) throws Exception {
        return MessageDigest.getInstance("SHA-256").digest(cert.getEncoded());
    }

    private static SSLSocket pinned(Socket raw, Invite qr) throws Exception {
        SSLContext context = SSLContext.getInstance("TLSv1.3");
        context.init(null, new TrustManager[]{new X509TrustManager() {
            public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            public void checkClientTrusted(X509Certificate[] chain, String type) throws CertificateException {
                throw new CertificateException();
            }
            public void checkServerTrusted(X509Certificate[] chain, String type) throws CertificateException {
                try {
                    if (chain.length == 1 && MessageDigest.isEqual(qr.pin, digest(chain[0]))
                            && role(chain[0], "Invitation", "1")) return;
                } catch (Exception invalid) { throw new CertificateException(); }
                throw new CertificateException();
            }
        }}, null);
        SSLSocket socket = (SSLSocket) context.getSocketFactory().createSocket(
                raw, qr.host.getHostAddress(), qr.port, true);
        socket.setEnabledProtocols(new String[]{"TLSv1.3"});
        return socket;
    }

    void pair(Invite qr) throws Exception {
        check();
        try (Socket raw = track(device.socket(), 0)) {
            raw.bind(new InetSocketAddress(local, 0));
            raw.connect(new InetSocketAddress(qr.host, qr.port), 5000);
            try (SSLSocket socket = track(pinned(raw, qr), 1)) {
                socket.setSoTimeout(5000);
                socket.startHandshake();
                check();
                if (!"TLSv1.3".equals(socket.getSession().getProtocol())
                        || !MessageDigest.isEqual(qr.pin, digest((X509Certificate)
                        socket.getSession().getPeerCertificates()[0]))) throw new PairingChecks.Issue(VERIFY);
                DataOutputStream out = new DataOutputStream(socket.getOutputStream());
                DataInputStream in = new DataInputStream(socket.getInputStream());
                check();
                expect(in, "NWC1", null);
                byte[] commit = bytes(in, 32);
                X509Certificate phone = device.identity();
                byte[] der = phone.getEncoded();
                byte[] nonce = new byte[32];
                new SecureRandom().nextBytes(nonce);
                // Bind before announcing the port, but don't accept until both owners confirm.
                try (java.net.ServerSocket listener = track(new java.net.ServerSocket(), 2)) {
                    listener.setReuseAddress(true);
                    listener.bind(new InetSocketAddress(local, 0), 1);
                    int port = listener.getLocalPort();
                    if (port == 42961) throw new IOException();
                    check();
                    out.writeBytes("NWP1");
                    out.write(qr.session);
                    out.write(qr.token);
                    Arrays.fill(qr.token, (byte) 0);
                    out.write(nonce);
                    out.writeShort(port);
                    out.writeShort(der.length);
                    out.write(der);
                    out.flush();
                    failure = VERIFY;
                    expect(in, "NWD1", null);
                    byte[] challenge = bytes(in, 32);
                    byte[] alias = bytes(in, in.readUnsignedByte());
                    X509Certificate desktop = client(in);
                    byte[] desktopPin = digest(desktop);
                    MessageDigest commitment = MessageDigest.getInstance("SHA-256");
                    commitment.update("NWP1/commit\0".getBytes(StandardCharsets.US_ASCII));
                    commitment.update(qr.session);
                    commitment.update(challenge);
                    if (!MessageDigest.isEqual(commit, commitment.digest(desktopPin))) {
                        throw new PairingChecks.Issue(VERIFY);
                    }
                    PinnedTls tls = device.server(desktop);
                    MessageDigest hash = MessageDigest.getInstance("SHA-256");
                    hash.update("NWP1/desktop\0".getBytes(StandardCharsets.US_ASCII));
                    hash.update(qr.session);
                    hash.update(challenge);
                    hash.update(desktopPin);
                    hash.update("phone\0".getBytes(StandardCharsets.US_ASCII));
                    hash.update(nonce);
                    hash.update(digest(phone));
                    hash.update((byte) (port >> 8));
                    hash.update((byte) port);
                    byte[] tx = hash.digest(alias);
                    Record record = new Record(desktop, digest(phone), tx, qr.host, port,
                            new String(alias, StandardCharsets.US_ASCII));
                    String code = String.format(Locale.ROOT, "%06d",
                            Integer.toUnsignedLong(ByteBuffer.wrap(tx).getInt()) % 1000000);
                    check();
                    if (!device.confirm(record, code)) throw new PairingChecks.Issue(CANCEL);
                    check();
                    send(out, "YES1", tx);
                    socket.setSoTimeout(90000);
                    expect(in, "GO!!", tx);
                    failure = REVERSE;
                    check();
                    listener.setSoTimeout(10000);
                    try (Socket connection = track(listener.accept(), 3)) {
                        if (!raw.getInetAddress().equals(connection.getInetAddress())) throw new IOException();
                        try (SSLSocket reverse = tls.wrap(connection)) {
                            transact(reverse, tls, record);
                        }
                    }
                }
            }
        }
    }

    void recover(Record record) throws Exception {
        failure = REVERSE;
        check();
        if (!MessageDigest.isEqual(digest(device.identity()), record.phone)) throw new IOException();
        PinnedTls tls = device.server(record.desktop);
        try (SSLServerSocket listener = track(tls.bind(new InetSocketAddress(local, record.port)), 2)) {
            listener.setSoTimeout(90000);
            try (SSLSocket socket = track((SSLSocket) listener.accept(), 3)) {
                if (!record.address.equals(socket.getInetAddress())) throw new IOException();
                transact(socket, tls, record);
            }
        }
    }

    private void transact(SSLSocket socket, PinnedTls tls, Record record) throws Exception {
        tls.verify(socket);
        check();
        DataOutputStream out = new DataOutputStream(socket.getOutputStream());
        DataInputStream in = new DataInputStream(socket.getInputStream());
        byte[] tx = record.tx;
        expect(in, "VRFY", tx);
        check();
        send(out, "RDY!", tx);
        expect(in, "CMIT", tx);
        check();
        device.persist(record, false);
        send(out, "STOR", tx);
        expect(in, "ACK!", tx);
        check();
        send(out, "DONE", tx);
        expect(in, "LIVE", tx);
        check();
        device.persist(record, true);
        send(out, "BOTH", tx);
    }

    private static void expect(DataInputStream in, String op, byte[] tx) throws IOException {
        if (!Arrays.equals(bytes(in, 4), op.getBytes(StandardCharsets.US_ASCII))
                || (tx != null && !MessageDigest.isEqual(bytes(in, 32), tx)))
            throw new PairingChecks.Issue(VERIFY);
    }

    private static void send(DataOutputStream out, String op, byte[] tx) throws IOException {
        out.writeBytes(op);
        out.write(tx);
        out.flush();
    }
}
