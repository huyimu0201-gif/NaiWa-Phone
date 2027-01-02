# SPDX-License-Identifier: Apache-2.0
"""Optional Companion provider. No discovery, enrollment, or network activity at import."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..contract import Fault
from ..engine.registry import brand_for
from .endpoint import ControlHint, ControlStatus, Endpoint, Video
from .files import FileShare
from .transport import Peer, object_from, request

__all__ = ["CompanionProvider", "Endpoint", "FileShare"]


class CompanionProvider:
    def __init__(self, peers: list[Peer]):
        self._peers = {peer.device: peer for peer in peers}
        if len(self._peers) != len(peers) or len({peer.pin for peer in peers}) != len(peers):
            raise ValueError("duplicate companion configuration")
        self._control = {peer.device: ControlHint() for peer in peers}

    @classmethod
    def from_file(cls, path: Path) -> CompanionProvider:
        """Load a trusted local config. Device aliases are the only identifiers shared with MCP."""
        try:
            path = Path(path)
            if (
                path.drive.startswith("\\\\")
                or path.is_symlink()
                or not path.is_file()
                or path.stat().st_size > 65536
            ):
                raise ValueError
            data = object_from(path.read_bytes())
            records = data["devices"]
            if (
                set(data) != {"devices"}
                or not isinstance(records, list)
                or not 1 <= len(records) <= 16
            ):
                raise ValueError
            return cls([Peer.load(path.parent, record) for record in records])
        except (OSError, ValueError, TypeError, KeyError):
            raise ValueError("invalid companion configuration or credentials") from None

    def _select(self, device: str) -> Peer:
        if device not in self._peers:
            raise ValueError("unknown companion")
        return self._peers[device]

    def conflicts(self, peer: Peer) -> bool:
        return peer.device in self._peers or any(p.pin == peer.pin for p in self._peers.values())

    def matches(self, peer: Peer) -> bool:
        return peer.device in self._peers and self._peers[peer.device].pin == peer.pin

    @property
    def companion_aliases(self) -> frozenset[str]:
        """Configured identities are reserved even when a peer is offline."""
        return frozenset(self._peers)

    def _info(self, peer: Peer) -> tuple[dict, dict, ControlStatus]:
        public = {"device": peer.device, "route": "secure", "state": "offline", "brand": "generic"}
        started = time.monotonic()
        deadline = started + 1.5
        hint = self._control[peer.device]
        try:
            with peer.connect(deadline) as sock:
                data = request(sock, 1, "info", deadline)
            if data.get("active") is not True:
                return public, {}, hint.info(started, {})
            brand = data.get("brand", "")
            if isinstance(brand, str) and len(brand) <= 64:
                public["brand"] = brand_for({"ro.product.manufacturer": brand})
            api = data.get("api")
            if type(api) is int and 29 <= api <= 99:
                public["api"] = api
            public["state"] = "device"
            return public, data, hint.info(started, data)
        except (OSError, ValueError):
            return public, {}, hint.info(started, {})

    def list_devices(self) -> list[dict]:
        if not self._peers:
            return []
        if len(self._peers) == 1:
            return [self._info(next(iter(self._peers.values())))[0]]
        with ThreadPoolExecutor(max_workers=min(8, len(self._peers))) as pool:
            return [public for public, _, _ in pool.map(self._info, self._peers.values())]

    def checkup(self, device: str, virtual: bool) -> dict:
        public, info, control = self._info(self._select(device))
        checks = []

        def add(name: str, status: str, detail: str) -> None:
            checks.append({"name": name, "status": status, "detail": detail})

        add("adb", "unknown", "Companion 使用独立的双向 TLS 通道，无需 ADB。")
        add(
            "video",
            "available" if info.get("encoder") is True else "unknown",
            "仅查询硬件编码能力，未启动捕获。",
        )
        add("virtual_display", "blocked", "此通道只接受明确选择的主屏。")
        status = "blocked" if virtual and info else control
        advice = {
            "available": "已检测到本次操控授权。未发送手势。",
            "blocked": "请在手机授权无障碍和本次操控，选择整个屏幕，再连接主屏。",
            "unknown": "尚未确认操控权限。先连接主屏，等待整屏投影就绪后再体检。",
        }[status]
        add("touch", status, advice)
        keyboard = info.get("keyboard") is True
        if status == "available" and keyboard:
            add("unicode", status, "电脑键盘输入条可见。请在非敏感输入框核对中文选词。")
        elif status == "available":
            add(
                "unicode",
                "unknown",
                "在手机启用并切换至 NaiWa 电脑键盘，点按非敏感输入框后复查。未写入文本。",
            )
        elif status == "blocked":
            add("unicode", status, "仅主屏可接收键盘输入，请先授权整个屏幕和本次操控。")
        else:
            add("unicode", status, advice)
        add("accessibility", status, "仅检查服务就绪状态。敏感窗口将拒绝读取。")
        return {
            **public,
            "virtual": virtual,
            "guide": [
                "在手机上核对双方公开证书，手动启动投屏。",
                "如需操控，请选择整个屏幕，在应用中提供本次授权。",
                "启用 NaiWa 电脑键盘，手动切换后在电脑选词。停止投屏后请切回原键盘。",
            ],
            "checks": checks,
        }

    def open(
        self, device: str, virtual: bool, profile: str, codec: str, fps: int, video: Video
    ) -> Endpoint:
        if virtual is not False:
            raise ValueError("companion requires an explicit main-display request")
        try:
            return Endpoint(
                self._select(device), profile, codec, fps, video, hint=self._control[device]
            )
        except PermissionError:
            # CompanionServer refuses open while its sole capture slot is held.
            # Never close the existing lease or retry through another route.
            raise Fault("companion_busy") from None

    def files(self, device: str) -> FileShare:
        """Only for a local user interface. Deliberately excluded from the MCP tools."""
        return FileShare(self._select(device))
