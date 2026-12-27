# SPDX-License-Identifier: Apache-2.0
"""Check the owner's ten original icon layers, Tauri resources, and the linked Windows PE."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import io
import os
import struct
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BASE = "desktop/src-tauri/icons/"
EDGES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
PC = "brand/pc_logo.png"
PHONE = "brand/phone_logo.png"
ICO = BASE + "icon.ico"
ORIGINAL = {
    PC: "ef5dd978e56ec9045c8ba35fe13cd667d4f21cc25b6bd8a65d4efc6bf9b155ac",
    PHONE: "bb506588615476cd7105c43005318c80144bb962d7eff8198f6c2067352ecab3",
    ICO: "f56d90d50454179827406f9dffff94c7ad817c26aca207729ba45404cef50a9f",
}
LAYERS = {BASE + f"{px}x{px}.png": px for px in EDGES}
LAYERS.update({BASE + "icon.png": 256, BASE + "128x128@2x.png": 256})


def check_png(raw: bytes, edge: int):
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as im:
        if im.size != (edge, edge) or im.mode != "RGBA" or set(im.info) - {"dpi"}:
            raise ValueError("unexpected_icon_format")
        im.verify()


def extract(ico: bytes) -> dict[int, bytes]:
    """ICO holds whole PNGs. Use the unmodified layers for WebView and platform surfaces."""
    if struct.unpack_from("<3H", ico) != (0, 1, len(EDGES)):
        raise ValueError("unexpected_icon_header")
    end = 6 + len(EDGES) * 16
    entries = {}
    for i, px in enumerate(EDGES):
        fields = struct.unpack_from("<4BHHII", ico, 6 + 16 * i)
        if fields[:6] != (px % 256, px % 256, 0, 0, 1, 32) or fields[7] != end:
            raise ValueError("unexpected_icon_layer")
        end += fields[6]
        layer = ico[fields[7] : end]
        check_png(layer, px)
        entries[px] = layer
    if end != len(ico):
        raise ValueError("trailing_icon_bytes")
    return entries


def verify(files: dict[str, bytes]):
    for name, expected in ORIGINAL.items():
        if hashlib.sha256(files.get(name, b"")).hexdigest() != expected:
            raise ValueError("owner_art_changed " + name)
    check_png(files[PC], 1504)
    check_png(files[PHONE], 1492)
    images = extract(files[ICO])
    for name, edge in LAYERS.items():
        if files.get(name) != images[edge]:
            raise ValueError("icon_source_mismatch " + name)
    return images


def source_check(images: dict[int, bytes]):
    """Optional independent build-time comparison. No Qt code or toolchain is distributed."""
    from PySide6.QtCore import QBuffer, QIODevice, Qt
    from PySide6.QtGui import QImage

    image = QImage(str(ROOT / PC)).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    for edge, expected in images.items():
        layer = image.scaledToWidth(edge, Qt.TransformationMode.SmoothTransformation)
        storage = QBuffer()
        storage.open(QIODevice.OpenModeFlag.WriteOnly)
        if not layer.save(storage, "PNG") or bytes(storage.data()) != expected:
            raise ValueError(f"unexpected_owner_raster_{edge}")
    print("Source comparison: 10/10 PNG layers byte-identical to the scaled PC logo.")


def check_exe(path: Path, images: dict[int, bytes]):
    """Read embedded resources as data. No code in the executable is loaded for execution."""
    if os.name != "nt":
        raise ValueError("windows_required")
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    word = ctypes.c_uint16
    handle = ctypes.c_void_p
    size = ctypes.c_ulong
    callback = ctypes.WINFUNCTYPE(ctypes.c_int, handle, handle, handle, ctypes.c_ssize_t)

    def bind(name, ret, *args):
        fn = getattr(api, name)
        fn.argtypes = args
        fn.restype = ret
        return fn

    load = bind("LoadLibraryExW", handle, ctypes.c_wchar_p, handle, size)
    free = bind("FreeLibrary", ctypes.c_int, handle)
    enum = bind("EnumResourceNamesW", ctypes.c_int, handle, handle, callback, ctypes.c_ssize_t)
    find = bind("FindResourceW", handle, handle, handle, handle)
    byte_count = bind("SizeofResource", size, handle, handle)
    obtain = bind("LoadResource", handle, handle, handle)
    lock = bind("LockResource", handle, handle)
    module = load(str(path.resolve(strict=True)), None, 0x22)
    if not module:
        raise ctypes.WinError(ctypes.get_last_error())
    try:

        def resource(kind, item):
            res = find(module, item, kind)
            if not res:
                raise ValueError("resource_missing")
            length = byte_count(module, res)
            address = lock(obtain(module, res))
            if not address or length > 2 << 20:
                raise ValueError("invalid_icon_resource")
            return ctypes.string_at(address, length)

        groups = []

        @callback
        def group(_, kind, name, param):
            if name and name <= word(-1).value:
                groups.append(name)
            return 1

        if not enum(module, 14, group, 0) or len(groups) != 1:
            raise ValueError("unexpected_icon_groups")
        directory = resource(14, groups[0])
        if struct.unpack_from("<3H", directory) != (0, 1, len(EDGES)):
            raise ValueError("unexpected_exe_icon_count")
        for i, edge in enumerate(EDGES):
            fields = struct.unpack_from("<BBBBHHIH", directory, 6 + 14 * i)
            png = resource(3, fields[-1])
            if (
                fields[:2] != (edge % 256, edge % 256)
                or fields[6] != len(png)
                or png != images[edge]
            ):
                raise ValueError(f"exe_icon_mismatch_{edge}")
        print("EXE: one RT_GROUP_ICON, 10/10 RT_ICON resources byte-identical.")
    finally:
        free(module)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-check",
        action="store_true",
        help="Compare with the original Qt 6.9.2 scaling recipe",
    )
    parser.add_argument(
        "--extract", action="store_true", help="Refresh PNG layers from the locked original ICO"
    )
    parser.add_argument("--exe", type=Path, help="Read a linked EXE's icon resources on Windows")
    args = parser.parse_args()
    originals = {name: (ROOT / name).read_bytes() for name in ORIGINAL}
    if args.extract:
        if hashlib.sha256(originals[ICO]).hexdigest() != ORIGINAL[ICO]:
            raise ValueError("unreviewed_icon")
        layers = extract(originals[ICO])
        for filename, size in LAYERS.items():
            (ROOT / filename).write_bytes(layers[size])
    images = verify({**originals, **{name: (ROOT / name).read_bytes() for name in LAYERS}})
    print("Owner logos: PC 1504x1504, Android 1492x1492. ICO 32-bit RGBA layers:", *images)
    if args.source_check:
        source_check(images)
    if args.exe:
        check_exe(args.exe, images)


if __name__ == "__main__":
    main()
