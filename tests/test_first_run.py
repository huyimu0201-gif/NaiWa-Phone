# SPDX-License-Identifier: Apache-2.0
import pytest

from naiwa.config import Conflict, inject
from naiwa.engine import brand_guide
from naiwa.studio import config_preview


@pytest.mark.parametrize("source", ["[]", "# heading\n[ ]\n", "\ufeff# note\r\n[] # keep\r\n"])
def test_new_dsh_profile_is_a_single_block_sequence(source):
    preview = config_preview({"client": "dsh", "source": True, "original": source})
    merged = preview["merged"]
    assert merged.startswith(source.replace("[]", "").replace("[ ]", ""))
    assert merged.count("- insert:") == 1
    assert "serverName: naiwa_phone" in merged and "[]" not in merged
    assert "# keep" not in preview["diff"] and "# heading" not in preview["diff"]
    if "\r\n" in source:
        assert "\n" not in merged.replace("\r\n", "")
    assert not config_preview({"client": "dsh", "source": True, "original": merged})["changed"]


@pytest.mark.parametrize("source", [b"[1]", b"[]\n---\n[]", b"[]\n- insert:", b"[] # note\n{}"])
def test_dsh_never_replaces_nonempty_or_ambiguous_sequences(source):
    with pytest.raises(Conflict, match="expected_cordis_patch_sequence"):
        inject(source, "dsh", replace=True)


def test_huawei_checkup_offers_usb_if_wireless_debugging_is_missing():
    for api in (None, 30, 34):
        guide = brand_guide("huawei", api)
        assert "没有「无线调试」开关" in guide["wireless"]
        assert "USB" in guide["wireless"] and "ADB" in guide["troubleshooting"]
    assert "Android 11" in brand_guide("huawei", 29)["wireless"]
