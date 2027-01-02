// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import java.io.*;
import java.net.*;
import java.security.KeyStore;
import java.security.cert.X509Certificate;
import java.util.Arrays;
import java.util.Base64;

/** Host JVM with the same pairing protocol and server verifier as the APK. */
public final class PairLoopback implements PairProtocol.Device {
    private final KeyStore keys;
    private final char[] password;
    private final String scenario;
    private final DataInputStream input;

    private PairLoopback(DataInputStream input, String scenario) throws Exception {
        this.scenario = scenario;
        this.input = input;
        password = input.readUTF().toCharArray();
        keys = KeyStore.getInstance("PKCS12");
        byte[] key = new byte[input.readInt()];
        input.readFully(key);
        keys.load(new ByteArrayInputStream(key), password);
    }

    public Socket socket() {
        return new Socket() {
            @Override public void connect(SocketAddress endpoint, int timeout) throws IOException {
                super.connect(new InetSocketAddress("127.0.0.1", ((InetSocketAddress) endpoint).getPort()), timeout);
            }
        };
    }

    public PinnedTls server(X509Certificate desktop) throws Exception {
        return new PinnedTls(keys, password, desktop);
    }

    public X509Certificate identity() throws Exception {
        return (X509Certificate) keys.getCertificate("phone");
    }

    public void check() {}

    public boolean confirm(PairProtocol.Record record, String code) throws Exception {
        System.out.println(code);
        return input.readBoolean();
    }

    public void persist(PairProtocol.Record record, boolean done) throws Exception {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        record.write(new DataOutputStream(output));
        PairProtocol.Record copy = PairProtocol.Record.read(new DataInputStream(
                new ByteArrayInputStream(output.toByteArray())));
        if (!Arrays.equals(copy.tx, record.tx) || !copy.desktop.equals(record.desktop))
            throw new AssertionError();
        if (scenario.equals(done ? "lost" : "crash")) throw new IOException();
        System.out.println(done ? "DONE" : "STAGED");
    }

    public static void main(String[] args) throws Exception {
        DataInputStream input = new DataInputStream(System.in);
        String text = input.readUTF();
        long now = System.currentTimeMillis() / 1000;
        PairProtocol.Invite qr = new PairProtocol.Invite(text, now);
        for (String invalid : new String[]{"WIFI:T:ADB;", text + "x", "NWP2" + text.substring(4)}) {
            try { new PairProtocol.Invite(invalid, now); throw new AssertionError(); }
            catch (PairingChecks.Issue expected) {}
        }
        for (long invalid : new long[]{qr.expires, qr.expires - 91}) {
            try { new PairProtocol.Invite(text, invalid); throw new AssertionError(); }
            catch (PairingChecks.Issue expected) {}
        }
        byte[] payload = Base64.getDecoder().decode(text.substring(4));
        payload[16] = 127;
        try {
            new PairProtocol.Invite("NWP1" + Base64.getEncoder().encodeToString(payload), now);
            throw new AssertionError();
        } catch (PairingChecks.Issue expected) {}
        PairLoopback phone = new PairLoopback(input, args[0]);
        if (args[0].equals("wrong-pin")) qr.pin[0] ^= 1;
        if (args[0].equals("wrong-token")) qr.token[0] ^= 1;
        try (PairProtocol protocol = new PairProtocol(phone, InetAddress.getByName("127.0.0.1"), 90)) {
            protocol.pair(qr);
        } catch (IOException expected) {
            if (args[0].equals("success")) throw expected;
            System.out.println("STOP");
        }
    }
}
