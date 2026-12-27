// SPDX-License-Identifier: Apache-2.0
//! Tray actions target the main window. Application windows minimize independently.
use tauri::{
    image::Image,
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    App, AppHandle, Manager,
};

pub const ID: &str = "naiwa-phone";
pub const OPEN: &str = "naiwa.tray.open";
pub const MINIMIZE: &str = "naiwa.tray.minimize";
const EXIT: &str = "naiwa.tray.exit";

pub fn small_icon() -> Image<'static> {
    #[cfg(windows)]
    {
        use windows_sys::Win32::UI::WindowsAndMessaging::{GetSystemMetrics, SM_CXSMICON};
        // Windows uses small icons in the notification area, e.g. 20px at 125% DPI.
        let size = unsafe { GetSystemMetrics(SM_CXSMICON) };
        if size > 0 {
            if let Ok(icon) = Image::from_app_icon_resource(size as u32) {
                return icon;
            }
        }
    }
    tauri::include_image!("icons/32x32.png")
}

pub fn activate(app: &AppHandle, action: &str) -> tauri::Result<()> {
    let Some(window) = app.get_webview_window("main") else {
        return Ok(());
    };
    match action {
        OPEN => {
            window.show()?;
            window.unminimize()?;
            window.set_focus()
        }
        MINIMIZE => window.minimize(),
        // This raises CloseRequested. The same in-app confirmation and cleanup
        // used by Alt+F4 run before the daemon, canvas and tray are released.
        EXIT => window.close(),
        _ => Ok(()),
    }
}

pub fn install(app: &App) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, OPEN, "打开 NaiWa Phone", true, None::<&str>)?;
    let minimize = MenuItem::with_id(app, MINIMIZE, "最小化", true, None::<&str>)?;
    let exit = MenuItem::with_id(app, EXIT, "退出 NaiWa Phone", true, None::<&str>)?;
    let divider = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(app, &[&open, &minimize, &divider, &exit])?;
    TrayIconBuilder::with_id(ID)
        .tooltip("NaiWa Phone")
        .icon(small_icon())
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|icon, event| {
            if matches!(
                event,
                TrayIconEvent::Click {
                    button: MouseButton::Left,
                    button_state: MouseButtonState::Up,
                    ..
                }
            ) {
                let _ = activate(icon.app_handle(), OPEN);
            }
        })
        .on_menu_event(|app, event| {
            let _ = activate(app, event.id().as_ref());
        })
        .build(app)?;
    Ok(())
}
