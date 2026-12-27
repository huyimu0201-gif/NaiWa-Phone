# SPDX-License-Identifier: Apache-2.0
"""Public Android engine API. All operations are bound to explicit device aliases."""

from .adb import SERVER_SHA256, Adb, EngineError
from .checkup import brand_guide
from .provider import AndroidProvider, Endpoint
from .qrcode import qr_matrix, qr_terminal
from .registry import DeviceRegistry, Geometry, brand_for, parse_geometry

# Only fixed messages, never raw output from ADB, Android or the operating system.
PUBLIC_ERRORS = frozenset(
    """
    adb_request_failed adb_service_unavailable adb_stream_lost adb_timeout adb_unavailable
    ambiguous_transport artifact_missing artifact_unreadable device_copy_not_verified
    device_not_authorized invalid_artifact invalid_frame_size platform_tools_missing
    scrcpy_5_2_checksum_mismatch display_tasks_unverified gesture_cancelled
    package_active_on_another_display stale_video_session stream_closed touch_unavailable
    ambiguous_wireless_service invalid_pairing_reply pairing_expired pairing_failed
    qr_pairing_expired wireless_connection_failed wireless_connection_timeout
    wireless_stop_unverified wireless_stop_unknown
    wireless_device_offline wireless_identity_changed access_closed close_previous_route_first
    device_disconnected edit_outcome_unknown fresh_observation_required provider_closed
    scrcpy_5_2_server_required unicode_input_unavailable ambiguous_wireless_device
    device_not_found wireless_debugging_not_verified android_10_or_later_required
    invalid_wireless_address local_wireless_peer_required six_digit_pairing_code_required
    separate_connect_port_on_same_phone_required
    dispatch_outcome_unknown display_not_confirmed encoder_probe_unavailable
    invalid_device_message invalid_scrcpy_handshake invalid_server_path invalid_video_packet
    invalid_video_session scrcpy_handshake_failed scrcpy_server_unavailable
    unexpected_video_codec unknown_device_message virtual_display_geometry_required
""".split()
)

__all__ = [
    "PUBLIC_ERRORS",
    "SERVER_SHA256",
    "Adb",
    "AndroidProvider",
    "DeviceRegistry",
    "Endpoint",
    "EngineError",
    "Geometry",
    "brand_for",
    "brand_guide",
    "parse_geometry",
    "qr_matrix",
    "qr_terminal",
]
