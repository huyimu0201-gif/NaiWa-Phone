// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import io.naiwa.share.FolderFixture;
import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.net.InetSocketAddress;
import java.security.KeyFactory;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Arrays;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;

/** JSSE counterpart for the Python provider. Test-only loopback, no Android runtime. */
public final class Loopback {
    private static byte[] block(DataInputStream input) throws Exception {
        int n = input.readInt();
        if (n < 1 || n > 8192) throw new IllegalArgumentException();
        byte[] out = new byte[n];
        input.readFully(out);
        return out;
    }

    private static X509Certificate certificate(DataInputStream input) throws Exception {
        return (X509Certificate) CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(block(input)));
    }

    public static void main(String[] args) throws Exception {
        DataInputStream source = new DataInputStream(System.in);
        byte[] pkcs8 = block(source);
        KeyStore store = KeyStore.getInstance("PKCS12");
        store.load(null, null);
        char[] password = new char[0];
        try {
            store.setKeyEntry("test", KeyFactory.getInstance("EC")
                    .generatePrivate(new PKCS8EncodedKeySpec(pkcs8)), password,
                    new X509Certificate[]{certificate(source)});
        } finally { Arrays.fill(pkcs8, (byte) 0); }
        X509Certificate clientCertificate = PairingChecks.parseClient(block(source));
        String saved = java.util.Base64.getEncoder().encodeToString(clientCertificate.getEncoded());
        PinnedTls tls = new PinnedTls(store, password, PairingChecks.savedClient(saved));
        try (SSLServerSocket server = tls.bind(new InetSocketAddress("127.0.0.1", 0))) {
            server.setSoTimeout(10000);
            System.out.println(server.getLocalPort());
            System.out.flush();
            FolderFixture folders = new FolderFixture();
            for (int i = args.length > 0 ? Integer.parseInt(args[0]) : 1; i > 0; i--) {
                try (SSLSocket client = (SSLSocket) server.accept()) {
                    tls.verify(client);
                    if (!"TLSv1.3".equals(client.getSession().getProtocol())) throw new AssertionError();
                    String request = Wire.read(new DataInputStream(client.getInputStream()));
                    DataOutputStream output = new DataOutputStream(client.getOutputStream());
                    if (request.contains("\"op\":\"info\"")) {
                        Wire.write(output, "{\"v\":1,\"seq\":1,\"ok\":true,\"active\":true,\"brand\":\"Google\",\"api\":35}");
                    } else if (request.contains("\"op\":\"directory\"") && request.contains("\"lease\":")) {
                        Wire.write(output, "{\"v\":1,\"seq\":1,\"ok\":true}");
                        folders.serve(client);
                    } else throw new AssertionError();
                }
            }
        }
    }
}
