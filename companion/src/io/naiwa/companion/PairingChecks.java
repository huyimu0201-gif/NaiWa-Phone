// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.security.cert.CertificateExpiredException;
import java.security.cert.CertificateFactory;
import java.security.cert.CertificateNotYetValidException;
import java.security.cert.X509Certificate;
import java.util.Base64;
import java.util.List;

/** Only these local descriptions may reach the pairing panel, never provider exception text. */
final class PairingChecks {
    private PairingChecks() {}
    static final String MISSING = "请在「配对电脑」扫 Companion 码，或点「选择电脑公开证书」导入 desktop.crt。";
    static final String INVALID = "电脑证书无效。请重新选择 desktop.crt，不要选择 phone.crt 或私钥。";
    static final String DATES = "电脑证书已过期或尚未生效。请核对两端时间，必要时重新生成并导入 desktop.crt。";
    static final String NETWORK = "请将手机与电脑接入同一可信 Wi-Fi 或有线局域网。仅用移动数据无法投屏。";
    static final String VPN = "手机当前使用 VPN，无法开启局域网投屏。请改用 USB，或在允许时断开 VPN 后重试。";
    static final String UNKNOWN = "无法读取手机网络状态。请检查应用联网权限，重新连接可信 Wi-Fi 后再试。";
    static final String IPV4 = "手机未获得局域网 IPv4 地址。请重新连接 Wi-Fi 或有线网络，仍无地址可改用 USB。";
    static final String CHANGED = "手机网络或地址已改变。请核对电脑配置中的手机地址，再重新确认投屏。";

    static final class Issue extends IOException {
        Issue(String hint) { super(hint); }
    }

    static X509Certificate savedClient(String current) throws Issue {
        if (current == null) throw new Issue(MISSING);
        try { return parseClient(Base64.getDecoder().decode(current)); }
        catch (IllegalArgumentException malformed) { throw new Issue(INVALID); }
    }

    static X509Certificate parseClient(byte[] input) throws Issue {
        if (input.length == 0 || input.length > 16_384) throw new Issue(INVALID);
        try {
            X509Certificate certificate = (X509Certificate) CertificateFactory.getInstance("X.509")
                    .generateCertificate(new ByteArrayInputStream(input));
            certificate.checkValidity();
            certificate.verify(certificate.getPublicKey());
            List<String> usage = certificate.getExtendedKeyUsage();
            if (certificate.getBasicConstraints() >= 0 || usage == null
                    || !usage.contains("1.3.6.1.5.5.7.3.2")) throw new Issue(INVALID);
            return certificate;
        } catch (CertificateExpiredException | CertificateNotYetValidException invalidTime) {
            throw new Issue(DATES);
        } catch (Exception invalid) { throw new Issue(INVALID); }
    }

    static void transport(boolean vpn, boolean wifi, boolean ethernet) throws Issue {
        if (vpn) throw new Issue(VPN);
        if (!wifi && !ethernet) throw new Issue(NETWORK);
    }

    static InetAddress address(List<InetAddress> addresses) throws Issue {
        for (InetAddress value : addresses) {
            if (value instanceof Inet4Address && value.isSiteLocalAddress()) return value;
        }
        throw new Issue(IPV4);
    }
}
