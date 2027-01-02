// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import com.google.zxing.BinaryBitmap;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.io.DataInputStream;

/** Exercise the actual subset selected for D8, not the full development JAR. */
public final class ScanCheck {
    public static void main(String[] args) throws Exception {
        DataInputStream input = new DataInputStream(System.in);
        String expected = input.readUTF();
        int side = 49 * 6;
        byte[] luma = new byte[side * side];
        input.readFully(luma);
        PlanarYUVLuminanceSource source = new PlanarYUVLuminanceSource(
                luma, side, side, 0, 0, side, side, false);
        String actual = new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(source))).getText();
        if (!expected.equals(actual)) throw new AssertionError("unexpected QR payload");
        new PairProtocol.Invite(actual, 1000);
        System.out.println("Companion QR decoded with the packaged ZXing classes");
    }
}
