// SPDX-License-Identifier: Apache-2.0
import com.android.apksig.ApkSigner;
import com.android.apksig.ApkVerifier;
import java.io.DataInputStream;
import java.io.File;
import java.security.KeyFactory;
import java.security.PrivateKey;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Arrays;
import java.util.Collections;

/** Offline signing and verification. The signing identity arrives on stdin and is never stored. */
public final class CheckSigning {
    public static void main(String[] args) throws Exception {
        try (DataInputStream input = new DataInputStream(System.in)) {
            int length = input.readInt();
            if (length < 512 || length > 8192) throw new IllegalArgumentException();
            byte[] material = new byte[length];
            input.readFully(material);
            PrivateKey key;
            try {
                key = KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(material));
            } finally { Arrays.fill(material, (byte) 0); }
            X509Certificate certificate = (X509Certificate) CertificateFactory.getInstance("X.509")
                    .generateCertificate(input);
            File result = new File(args[1]);
            ApkSigner.SignerConfig signer = new ApkSigner.SignerConfig.Builder(
                    "NaiWa", key, Collections.singletonList(certificate)).build();
            new ApkSigner.Builder(Collections.singletonList(signer))
                    .setInputApk(new File(args[0])).setOutputApk(result)
                    .setMinSdkVersion(29).setV1SigningEnabled(false)
                    .setV2SigningEnabled(true).setV3SigningEnabled(true).setV4SigningEnabled(false)
                    .build().sign();
            ApkVerifier.Result check = new ApkVerifier.Builder(result)
                    .setMinCheckedPlatformVersion(29).build().verify();
            if (!check.isVerified() || !check.isVerifiedUsingV3Scheme()
                    || !check.getSignerCertificates().contains(certificate)) {
                throw new IllegalStateException("signature verification failed");
            }
            System.out.println("APK signature and matching signer verified (v3)");
        }
    }
}
