// SPDX-License-Identifier: Apache-2.0
//! Verify what the Windows loader selects from the linked Tauri executable.
use tauri::image::Image;
use windows_sys::Win32::UI::WindowsAndMessaging::{GetSystemMetrics, SM_CXSMICON};

#[test]
fn windows_loads_all_ten_sizes_from_the_application_group() {
    for size in [16, 20, 24, 32, 40, 48, 64, 96, 128, 256] {
        let image = Image::from_app_icon_resource(size).expect("application icon is missing");
        assert_eq!((image.width(), image.height()), (size, size));
        let (pixels, tail) = image.rgba().as_chunks::<4>();
        assert!(tail.is_empty());
        assert!(pixels.iter().any(|p| p[3] == 0));
        assert!(pixels.iter().any(|p| p[3] == 255));
    }
}

#[test]
fn tray_uses_the_application_group_at_notification_area_size() {
    let size = unsafe { GetSystemMetrics(SM_CXSMICON) };
    assert!(size > 0);
    let loaded = Image::from_app_icon_resource(size as u32).unwrap();
    let tray = crate::tray::small_icon();
    assert_eq!(
        (tray.width(), tray.height()),
        (loaded.width(), loaded.height())
    );
    assert!(tray.rgba() == loaded.rgba());
}
