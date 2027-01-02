// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyInfo;
import android.security.keystore.KeyProperties;

import java.io.IOException;
import java.io.File;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.FileOutputStream;
import android.util.AtomicFile;
import java.math.BigInteger;
import java.net.InetAddress;
import java.security.KeyFactory;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.Date;
import java.util.List;
import javax.security.auth.x500.X500Principal;

/** Pairing exchanges public certificates only. The Android key never leaves AndroidKeyStore. */
final class Pairing {
    private static final String ALIAS = "io.naiwa.companion.server";
    private final SharedPreferences state;
    private final AtomicFile pending, receipt;

    Pairing(Context context) {
        pending = new AtomicFile(new File(context.getFilesDir(), "pairing.pending"));
        receipt = new AtomicFile(new File(context.getFilesDir(), "pairing.receipt"));
        state = context.getSharedPreferences("pairing", Context.MODE_PRIVATE);
    }

    private static KeyStore keys() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        return store;
    }

    static synchronized X509Certificate identity() throws Exception {
        KeyStore store = keys();
        if (!store.containsAlias(ALIAS)) {
            KeyPairGenerator generator = KeyPairGenerator.getInstance(
                    KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
            long current = System.currentTimeMillis();
            generator.initialize(new KeyGenParameterSpec.Builder(
                    ALIAS, KeyProperties.PURPOSE_SIGN | KeyProperties.PURPOSE_VERIFY)
                    .setCertificateSubject(new X500Principal("CN=NaiWa Companion"))
                    .setCertificateSerialNumber(new BigInteger(127, new SecureRandom()).add(BigInteger.ONE))
                    .setCertificateNotBefore(new Date(current - 600_000L))
                    .setCertificateNotAfter(new Date(current + 730L * 86_400_000L))
                    .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                    // Android's TLS provider can pre-hash the TLS transcript before
                    // requesting an ECDSA signature from the non-exportable key.
                    .setDigests(KeyProperties.DIGEST_NONE, KeyProperties.DIGEST_SHA256,
                            KeyProperties.DIGEST_SHA384)
                    .build());
            generator.generateKeyPair();
        }
        KeyInfo info = KeyFactory.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore")
                .getKeySpec(store.getKey(ALIAS, null), KeyInfo.class);
        if (!Arrays.asList(info.getDigests()).contains(KeyProperties.DIGEST_NONE)) {
            // Existing key authorizations are immutable. Only an explicit unpair
            // may rotate the phone identity and invalidate a desktop pin.
            throw new IOException();
        }
        X509Certificate certificate = (X509Certificate) store.getCertificate(ALIAS);
        certificate.checkValidity();
        certificate.verify(certificate.getPublicKey());
        return certificate;
    }

    static String fingerprint(X509Certificate certificate) throws Exception {
        return Wire.hex(MessageDigest.getInstance("SHA-256").digest(certificate.getEncoded()));
    }

    static String phonePem() throws Exception {
        String text = Base64.getMimeEncoder(64, new byte[]{'\n'}).encodeToString(identity().getEncoded());
        return "-----BEGIN CERTIFICATE-----\n" + text + "\n-----END CERTIFICATE-----\n";
    }

    private static boolean present(AtomicFile file) {
        return file.getBaseFile().exists() || new File(file.getBaseFile() + ".bak").exists();
    }

    private static PairProtocol.Record read(AtomicFile file) throws Exception {
        try (DataInputStream in = new DataInputStream(file.openRead())) {
            PairProtocol.Record value = PairProtocol.Record.read(in);
            if (!MessageDigest.isEqual(value.phone, MessageDigest.getInstance("SHA-256")
                    .digest(identity().getEncoded()))) throw new IOException();
            return value;
        }
    }

    boolean pending() { return present(pending); }
    boolean verified() { return !pending() && present(receipt); }

    PairProtocol.Record recovery() throws Exception {
        synchronized (Pairing.class) { return read(pending() ? pending : receipt); }
    }

    private X509Certificate saved() throws Exception {
        return present(receipt) ? read(receipt).desktop : PairingChecks.savedClient(state.getString("client", null));
    }

    X509Certificate client() throws PairingChecks.Issue {
        synchronized (Pairing.class) {
            if (pending()) throw new PairingChecks.Issue("配对待完成。请恢复回执或取消本次事务。");
            try { return saved(); }
            catch (PairingChecks.Issue e) { throw e; }
            catch (Exception unavailable) { throw new PairingChecks.Issue(PairingChecks.INVALID); }
        }
    }

    void requireSame(X509Certificate proposed) throws Exception {
        synchronized (Pairing.class) {
            if (MirrorService.running != null) throw new IOException();
            if ((present(receipt) || state.contains("client")) && !saved().equals(proposed))
                throw new PairingChecks.Issue(PairProtocol.CHANGED);
            if (pending() && !read(pending).desktop.equals(proposed))
                throw new PairingChecks.Issue(PairProtocol.CHANGED);
        }
    }

    void persist(PairProtocol.Record value, boolean done) throws Exception {
        synchronized (Pairing.class) {
            requireSame(value.desktop);
            if (pending() && !MessageDigest.isEqual(read(pending).tx, value.tx)) throw new IOException();
            if (present(receipt) && MessageDigest.isEqual(read(receipt).tx, value.tx)) {
                pending.delete();
                return;
            }
            if (done && !pending()) throw new IOException();
            AtomicFile file = done ? receipt : pending;
            FileOutputStream stream = file.startWrite();
            try {
                DataOutputStream output = new DataOutputStream(stream);
                value.write(output);
                output.flush();
                stream.getFD().sync();
                file.finishWrite(stream);
            } catch (Exception failure) {
                file.failWrite(stream);
                throw failure;
            }
            if (!MessageDigest.isEqual(read(file).tx, value.tx)) throw new IOException();
            if (done) {
                pending.delete();
                if (pending()) throw new IOException();
            }
        }
    }

    void discard() throws Exception {
        synchronized (Pairing.class) {
            if (MirrorService.running != null) throw new IOException();
            pending.delete();
            if (pending()) throw new IOException();
        }
    }

    void confirm(X509Certificate certificate) throws Exception {
        synchronized (Pairing.class) {
            requireSame(certificate);
            if (pending() || !state.edit().putString("client",
                    Base64.getEncoder().encodeToString(certificate.getEncoded())).commit()) throw new IOException();
        }
    }

    void forget() throws Exception {
        synchronized (Pairing.class) {
            if (!state.edit().clear().commit()) throw new IOException();
            pending.delete();
            receipt.delete();
            keys().deleteEntry(ALIAS);
            if (pending() || present(receipt)) throw new IOException();
        }
    }

    static PinnedTls serverContext(X509Certificate client) throws Exception {
        identity();
        return new PinnedTls(keys(), null, client);
    }

    static final class Lan {
        final Network network;
        final InetAddress address;

        Lan(Network network, InetAddress address) {
            this.network = network;
            this.address = address;
        }
    }

    static void checkTransport(NetworkCapabilities caps) throws PairingChecks.Issue {
        if (caps == null) throw new PairingChecks.Issue(PairingChecks.UNKNOWN);
        PairingChecks.transport(caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN),
                caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI),
                caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET));
    }

    static InetAddress address(LinkProperties link) throws PairingChecks.Issue {
        if (link == null) throw new PairingChecks.Issue(PairingChecks.UNKNOWN);
        List<InetAddress> addresses = new ArrayList<>();
        for (LinkAddress address : link.getLinkAddresses()) addresses.add(address.getAddress());
        return PairingChecks.address(addresses);
    }

    static Lan lan(Context context) throws PairingChecks.Issue {
        try {
            ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
            Network network = manager.getActiveNetwork();
            if (network == null) throw new PairingChecks.Issue(PairingChecks.NETWORK);
            checkTransport(manager.getNetworkCapabilities(network));
            return new Lan(network, address(manager.getLinkProperties(network)));
        } catch (RuntimeException unavailable) { throw new PairingChecks.Issue(PairingChecks.UNKNOWN); }
    }
}
