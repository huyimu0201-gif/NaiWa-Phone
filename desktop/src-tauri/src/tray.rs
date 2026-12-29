// SPDX-License-Identifier: Apache-2.0
//! Tray actions target the main window. Application windows minimize independently.
use tauri::{
    image::Image,
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    App, AppHandle, Manager, WebviewWindow,
};

#[cfg(windows)]
mod instance;
#[cfg(windows)]
pub use instance::Instance;

pub const ID: &str = "naiwa-phone";
pub const OPEN: &str = "naiwa.tray.open";
pub const EXIT: &str = "naiwa.tray.exit";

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

pub fn review_can_restore(windows: impl Iterator<Item = (String, Option<bool>)>) -> bool {
    windows
        .filter(|(label, _)| label != "main")
        .all(|(_, focused)| focused == Some(false))
}

#[test]
fn review_wakeup_preserves_focused_or_unverifiable_child() {
    let can_restore = |focus| {
        review_can_restore([("main".into(), Some(false)), ("child".into(), focus)].into_iter())
    };
    assert!(!can_restore(Some(true)));
    assert!(!can_restore(None));
    assert!(can_restore(Some(false)));
    assert!(review_can_restore(std::iter::empty()));
}

pub fn restore(window: &WebviewWindow) -> tauri::Result<()> {
    window.show()?;
    window.unminimize()?;
    if window.label() == "main" {
        window.state::<crate::Visibility>().set(window, true);
    }
    window.set_focus()
}

pub fn activate(app: &AppHandle, action: &str) -> tauri::Result<()> {
    let Some(window) = app.get_webview_window("main") else {
        return Ok(());
    };
    match action {
        OPEN => restore(&window),
        EXIT => {
            crate::host::quit(&window);
            Ok(())
        }
        _ => Ok(()),
    }
}

fn opens(event: &TrayIconEvent) -> bool {
    matches!(
        event,
        TrayIconEvent::Click {
            button: MouseButton::Left,
            button_state: MouseButtonState::Up,
            ..
        } | TrayIconEvent::DoubleClick {
            button: MouseButton::Left,
            ..
        }
    )
}

pub fn install(app: &App) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, OPEN, "打开 NaiWa Phone", true, None::<&str>)?;
    let exit = MenuItem::with_id(app, EXIT, "退出 NaiWa Phone", true, None::<&str>)?;
    let divider = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(app, &[&open, &divider, &exit])?;
    TrayIconBuilder::with_id(ID)
        .tooltip("NaiWa Phone")
        .icon(small_icon())
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|icon, event| {
            if opens(&event) {
                let _ = activate(icon.app_handle(), OPEN);
            }
        })
        .on_menu_event(|app, event| {
            let _ = activate(app, event.id().as_ref());
        })
        .build(app)?;
    Ok(())
}

#[test]
fn left_release_and_double_click_restore_but_right_click_only_opens_the_menu() {
    let click = |button, button_state| TrayIconEvent::Click {
        id: ID.into(),
        position: Default::default(),
        rect: Default::default(),
        button,
        button_state,
    };
    let double = |button| TrayIconEvent::DoubleClick {
        id: ID.into(),
        position: Default::default(),
        rect: Default::default(),
        button,
    };
    assert!(opens(&click(MouseButton::Left, MouseButtonState::Up)));
    assert!(opens(&double(MouseButton::Left)));
    assert!(!opens(&click(MouseButton::Left, MouseButtonState::Down)));
    assert!(!opens(&click(MouseButton::Right, MouseButtonState::Up)));
    assert!(!opens(&double(MouseButton::Right)));
}
