# SPDX-License-Identifier: Apache-2.0
"""License checks on source-only CI runners require no build cache or network."""

import json

import pytest

from tools import desktop_notices as notices


@pytest.fixture
def files():
    return {
        name: (notices.ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        for name in (*notices.LOCKS, notices.INVENTORY)
    }


def test_license_inventory_is_independent_of_checkout_line_endings(files):
    notices.check_lock(files)
    notices.check_lock({name: body.replace(b"\n", b"\r\n") for name, body in files.items()})
    licenses = json.loads(files[notices.INVENTORY])
    assert len(licenses["npm"]) == 10
    assert len(licenses["rust"]) == 221
    assert len(licenses["msvc_only"]) == 3
    assert set(licenses["notices"]) == {notices.GNU, notices.MSVC}


@pytest.mark.parametrize("name", (*notices.LOCKS, notices.INVENTORY))
def test_changed_inputs_fail_closed(files, name):
    files[name] += b" "
    with pytest.raises(ValueError, match="desktop_"):
        notices.check_lock(files)


def test_incomplete_metadata_and_missing_notice_are_not_accepted(files):
    licenses = json.loads(files[notices.INVENTORY])
    with pytest.raises(ValueError, match="desktop_unreviewed_cargo_graph"):
        notices._compose(licenses, notices.MSVC, [])
    with pytest.raises(ValueError, match="desktop_notices_mismatch"):
        notices.verify(b"")
