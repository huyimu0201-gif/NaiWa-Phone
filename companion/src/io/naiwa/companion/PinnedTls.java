// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.X509Certificate;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManagerFactory;

/** Explicit trust anchors plus an exact post-handshake leaf check. No platform root fallback. */
final class PinnedTls {
    private static final String[] PROTOCOLS = {"TLSv1.3"};
    private final SSLContext context;
    private final byte[] peer;

    PinnedTls(KeyStore identity, char[] password, X509Certificate desktop) throws Exception {
        desktop.checkValidity();
        peer = desktop.getEncoded();
        KeyManagerFactory keys = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        keys.init(identity, password);
        KeyStore anchors = KeyStore.getInstance(KeyStore.getDefaultType());
        anchors.load(null, null);
        anchors.setCertificateEntry("desktop", desktop);
        TrustManagerFactory trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        trust.init(anchors);
        context = SSLContext.getInstance("TLSv1.3");
        context.init(keys.getKeyManagers(), trust.getTrustManagers(), null);
    }

    SSLServerSocket bind(InetSocketAddress local) throws IOException {
        SSLServerSocket listener = (SSLServerSocket) context.getServerSocketFactory().createServerSocket();
        try {
            listener.setEnabledProtocols(PROTOCOLS);
            listener.setNeedClientAuth(true);
            listener.setReuseAddress(true);
            listener.bind(local, 8);
            return listener;
        } catch (IOException | RuntimeException error) {
            listener.close();
            throw error;
        }
    }

    SSLSocket wrap(java.net.Socket connection) throws IOException {
        SSLSocket socket = (SSLSocket) context.getSocketFactory().createSocket(connection,
                connection.getInetAddress().getHostAddress(), connection.getPort(), true);
        socket.setUseClientMode(false);
        return socket;
    }

    void verify(SSLSocket socket) throws Exception {
        socket.setSoTimeout(4000);
        socket.setTcpNoDelay(true);
        socket.setEnabledProtocols(PROTOCOLS);
        socket.setNeedClientAuth(true);
        socket.startHandshake();
        X509Certificate client = (X509Certificate) socket.getSession().getPeerCertificates()[0];
        client.checkValidity();
        if (!MessageDigest.isEqual(peer, client.getEncoded())) throw new IOException();
    }
}
