// SPDX-License-Identifier: Apache-2.0
import com.android.apksig.ApkVerifier;
import java.io.File;
import java.security.MessageDigest;
import java.util.HexFormat;

/** Offline verification of a published APK and a public certificate fingerprint. */
public final class CheckRelease {
    public static void main(String[] args) throws Exception {
        ApkVerifier.Result check = new ApkVerifier.Builder(new File(args[0]))
                .setMinCheckedPlatformVersion(29).build().verify();
        if (!check.isVerified() || !check.isVerifiedUsingV3Scheme()
                || check.getSignerCertificates().size() != 1) {
            throw new IllegalStateException("Companion v3 signature verification failed");
        }
        byte[] der = check.getSignerCertificates().get(0).getEncoded();
        byte[] fingerprint = MessageDigest.getInstance("SHA-256").digest(der);
        if (!HexFormat.of().formatHex(fingerprint).equals(args[1])) {
            throw new IllegalStateException("Unexpected Companion signing certificate");
        }
    }
}
