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

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.math.BigInteger;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.security.KeyFactory;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.Arrays;
import java.util.Base64;
import java.util.Date;
import java.util.List;
import javax.security.auth.x500.X500Principal;

/** Pairing exchanges public certificates only. The Android key never leaves AndroidKeyStore. */
final class Pairing {
    private static final String ALIAS = "io.naiwa.companion.server";
    private final SharedPreferences state;

    Pairing(Context context) {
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

    static X509Certificate parseClient(byte[] input) throws Exception {
        if (input.length == 0 || input.length > 16_384) throw new IOException();
        X509Certificate certificate = (X509Certificate) CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(input));
        certificate.checkValidity();
        certificate.verify(certificate.getPublicKey());
        List<String> usage = certificate.getExtendedKeyUsage();
        if (certificate.getBasicConstraints() >= 0 || usage == null
                || !usage.contains("1.3.6.1.5.5.7.3.2")) throw new IOException();
        return certificate;
    }

    X509Certificate client() throws Exception {
        String current = state.getString("client", null);
        if (current == null) throw new IOException();
        return parseClient(Base64.getDecoder().decode(current));
    }

    void confirm(X509Certificate certificate) throws Exception {
        if (MirrorService.running != null || !state.edit().putString("client",
                Base64.getEncoder().encodeToString(certificate.getEncoded())).commit()) {
            throw new IOException();
        }
    }

    synchronized void forget() throws Exception {
        if (MirrorService.running != null || !state.edit().clear().commit()) throw new IOException();
        keys().deleteEntry(ALIAS);
    }

    static PinnedTls serverContext(X509Certificate client) throws Exception {
        identity();
        return new PinnedTls(keys(), null, client);
    }

    static InetAddress lan(Context context) throws IOException {
        ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
        Network network = manager.getActiveNetwork();
        if (network == null) throw new IOException();
        NetworkCapabilities caps = manager.getNetworkCapabilities(network);
        LinkProperties link = manager.getLinkProperties(network);
        if (caps == null || link == null || caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
                || !(caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))) throw new IOException();
        for (LinkAddress address : link.getLinkAddresses()) {
            InetAddress value = address.getAddress();
            if (value instanceof Inet4Address && value.isSiteLocalAddress()) return value;
        }
        throw new IOException();
    }
}
