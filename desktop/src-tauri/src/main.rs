// SPDX-License-Identifier: Apache-2.0
#![cfg_attr(all(windows, not(test)), windows_subsystem = "windows")]

#[cfg(all(test, windows))]
mod brand_tests;
mod clipboard;
mod commands;
mod confirmation;
mod daemon;
mod files;
mod geometry;
mod host;
mod panes;
mod platform;
mod projection;
#[cfg(all(test, windows, feature = "webview-test"))]
mod smoke;
mod tray;

use commands::WindowAction;
use daemon::{Daemon, Launch};
use host::{desktop, Host};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc,
};
use tauri::{
    webview::{NewWindowResponse, PermissionKind, PermissionResponse},
    App, AppHandle, Manager, RunEvent, WebviewEvent, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder, WindowEvent,
};

type HostResult<T> = Result<T, String>;

struct IsolatedProfile {
    directory: std::path::PathBuf,
    #[cfg(windows)]
    process: platform::BrowserProcess,
}

// A native-created child uses the same CSP, application origin and disabled
// browser features as the main view. Window URLs never contain IDs or packages.
fn build_window(app: &AppHandle, label: &str) -> tauri::Result<WebviewWindow> {
    let port = app.state::<Arc<Host>>().daemon.port;
    let builder = WebviewWindowBuilder::new(app, label, WebviewUrl::App("index.html".into()))
        .title(if label == "main" {
            "NaiWa Phone"
        } else {
            "NaiWa Phone · 独立应用"
        })
        .icon(tray::small_icon())?
        .use_https_scheme(true)
        .inner_size(432., 722.)
        .visible(false)
        .decorations(false)
        .transparent(true)
        .shadow(false)
        .maximizable(false)
        .resizable(true)
        .zoom_hotkeys_enabled(false)
        .browser_accelerator_keys(false)
        .browser_extensions_enabled(false)
        .general_autofill_enabled(false)
        .additional_browser_args(
            "--disable-background-networking --disable-features=msWebOOUI,msPdfOOUI",
        )
        .devtools(false)
        .on_page_load(|window, payload| {
            if matches!(payload.event(), tauri::webview::PageLoadEvent::Started) {
                window.state::<Arc<Host>>().cancel_invitation(&window);
            }
        })
        .on_navigation(host::trusted_url)
        .on_new_window(|_, _| NewWindowResponse::Deny)
        .on_download(|_, _| false)
        .on_permission_request(|_, kind| match kind {
            PermissionKind::Other => PermissionResponse::Default,
            _ => PermissionResponse::Deny,
        })
        .on_web_resource_request(move |_, response| {
            if let Some(csp) = response.headers_mut().get_mut("Content-Security-Policy") {
                // Narrow the static fallback to this child's ephemeral video endpoint.
                let policy = csp.to_str().unwrap_or("default-src 'none'").replace(
                    "ws://127.0.0.1:*",
                    &format!("ws://127.0.0.1:{port}/v1/video"),
                );
                *csp = policy.parse().expect("valid local CSP");
            }
        });
    let builder = if let Some(profile) = app.try_state::<IsolatedProfile>() {
        // Match the normal WebView2 cache policy during benchmarks. Only the
        // profile directory changes, and this directory dies with the demo.
        builder.data_directory(profile.directory.clone())
    } else {
        builder
    };
    #[cfg(all(test, windows, feature = "webview-test"))]
    let builder = builder
        .focused(false)
        .incognito(true)
        .initialization_script(smoke::OBSERVE)
        .data_directory(app.state::<smoke::Profile>().0.clone());
    builder.build()
}

#[derive(Clone)]
struct Visibility(Arc<AtomicBool>);

impl Visibility {
    fn set(&self, frame: &WebviewWindow, shown: bool) {
        if self.0.swap(shown, Ordering::AcqRel) == shown {
            return;
        }
        let notify =
            format!("window.dispatchEvent(new CustomEvent('naiwa-visibility',{{detail:{shown}}}))");
        if shown {
            platform::memory_target(frame, true);
            let _ = frame.eval(notify);
        } else {
            frame.state::<Arc<Host>>().cancel_invitation(frame);
            // Let the renderer release video surfaces before suspending. A
            // rapid restore must cancel the pending suspend, including from tray.
            let target = frame.clone();
            let visible = self.clone();
            if frame
                .eval_with_callback(notify, move |_| {
                    if !visible.0.load(Ordering::Acquire) {
                        platform::memory_target(&target, false);
                    }
                })
                .is_err()
            {
                platform::memory_target(frame, false);
            }
        }
    }
}

fn observe(window: &WebviewWindow) {
    let frame = window.clone();
    let visible = Visibility(Arc::new(AtomicBool::new(true)));
    if frame.label() == "main" {
        frame.manage(visible.clone());
    }
    window.on_window_event(move |event| match event {
        WindowEvent::CloseRequested { api, .. } => {
            api.prevent_close();
            if frame.label() == "main" {
                // Hiding a Windows HWND does not necessarily emit Resized.
                if frame.hide().is_ok() {
                    visible.set(&frame, false);
                }
            } else {
                host::child_closed(&frame, false);
            }
        }
        WindowEvent::Destroyed if frame.label() != "main" => host::child_closed(&frame, true),
        WindowEvent::Resized(size) => {
            if frame.is_visible().unwrap_or(false) {
                let shown =
                    size.width > 0 && size.height > 0 && !frame.is_minimized().unwrap_or(true);
                visible.set(&frame, shown);
            }
        }
        WindowEvent::DragDrop(event) if frame.label() == "main" => {
            frame.state::<Arc<Host>>().selections.drag(&frame, event)
        }
        _ => {}
    });
    // Tauri routes drag events to the containing window or its child WebView, per platform.
    if window.label() == "main" {
        let frame = window.clone();
        window.on_webview_event(move |event| {
            if let WebviewEvent::DragDrop(event) = event {
                frame.state::<Arc<Host>>().selections.drag(&frame, event);
            }
        });
    }
}

fn setup_window(app: &mut App) -> Result<(), Box<dyn std::error::Error>> {
    let host = app.state::<Arc<Host>>();
    let window = build_window(app.handle(), "main")?;
    platform::attach(&window)?;
    #[cfg(windows)]
    if let Some(isolated) = app.try_state::<IsolatedProfile>() {
        isolated.process.observe(&window);
    }
    host.layout.lock().map_err(|_| "bad_window")?.apply(
        &window,
        WindowAction::DockRight,
        None,
        None,
        None,
    )?;
    observe(&window);
    tray::install(app)?;
    #[cfg(windows)]
    if let Some(instance) = app.try_state::<tray::Instance>() {
        instance.attach(&window)?;
    }
    window.show()?;
    // No WebView polling in the tray. A new review can wake the existing
    // window, but cannot answer the prompt or change the active authority.
    host.daemon.watch_reviews(move || {
        if !window.state::<Visibility>().0.load(Ordering::Acquire) {
            let target = window.clone();
            let _ = window.run_on_main_thread(move || {
                // An automatic restore focuses main and would cancel a drag or
                // IME composition in a child. Explicit tray opens stay unchanged.
                if !target.state::<Visibility>().0.load(Ordering::Acquire)
                    && target.state::<Arc<Host>>().trusted(&target).is_ok()
                    && tray::review_can_restore(
                        target
                            .webview_windows()
                            .into_iter()
                            .filter(|(label, _)| label != "main")
                            .map(|(_, child)| (child.is_focused().ok(), child.is_minimized().ok())),
                    )
                {
                    let _ = tray::restore(&target);
                }
            });
        }
    })?;
    Ok(())
}

// Called by an async command's worker, never inside a WebView2 event callback.
// Only the HWND subclass installation must run on the window's owning thread.
fn show_child(parent: &WebviewWindow, label: &str, child: &panes::Child) -> HostResult<()> {
    let window = build_window(parent.app_handle(), label).map_err(|_| "app_window_failed")?;
    let result = (|| {
        let frame = window.clone();
        let (tx, rx) = std::sync::mpsc::channel();
        window
            .run_on_main_thread(move || {
                let _ = tx.send(platform::attach(&frame));
            })
            .map_err(|_| "app_window_failed")?;
        rx.recv_timeout(std::time::Duration::from_secs(5))
            .map_err(|_| "app_window_failed")??;
        child
            .layout
            .lock()
            .map_err(|_| "bad_window")?
            .beside(parent, &window)?;
        observe(&window);
        window.show().map_err(|_| "app_window_failed".into())
    })();
    if result.is_err() {
        let _ = window.destroy();
    }
    result
}

fn make_app(host: Arc<Host>) -> HostResult<App> {
    let builder = tauri::Builder::default();
    #[cfg(all(test, windows, feature = "webview-test"))]
    let builder = builder.any_thread();
    builder
        .manage(host)
        .invoke_handler(tauri::generate_handler![desktop])
        .setup(setup_window)
        .build(tauri::generate_context!())
        .map_err(|_| "window_start_failed".into())
}

fn run() -> HostResult<()> {
    let exe = std::env::current_exe().map_err(|_| "invalid_launcher_path")?;
    let settings = Launch::desktop(
        exe.parent().ok_or("invalid_launcher_path")?,
        std::env::args_os().skip(1),
    )?;
    let isolated = settings.isolated_demo
        || std::env::var_os("NAIWA_TEMPORARY_WEBVIEW").as_deref()
            == Some(std::ffi::OsStr::new("1"));
    #[cfg(windows)]
    let Some(instance) = tray::Instance::claim(settings.demo, isolated)?
    else {
        return Ok(());
    };
    let profile = if isolated {
        Some(
            tempfile::Builder::new()
                .prefix("naiwa-webview-")
                .tempdir()
                .map_err(|_| "runtime_unavailable")?,
        )
    } else {
        None
    };
    // Discovery and display attachment still require separate foreground actions.
    let host = Arc::new(Host::new(Daemon::start(settings)?));
    let app = make_app(host.clone())?;
    #[cfg(windows)]
    app.manage(instance);
    #[cfg(windows)]
    let process = platform::BrowserProcess::default();
    if let Some(profile) = &profile {
        app.manage(IsolatedProfile {
            directory: profile.path().to_owned(),
            #[cfg(windows)]
            process: process.clone(),
        });
    }
    let exit = app.run_return(move |_, event| {
        if let RunEvent::Exit = event {
            host.stop()
        }
    });
    if let Some(profile) = profile {
        // Only an explicitly isolated launch owns its browser and profile.
        #[cfg(windows)]
        process.wait();
        close_profile(profile)?;
    }
    if exit != 0 {
        return Err("bad_window".into());
    }
    Ok(())
}

fn close_profile(profile: tempfile::TempDir) -> HostResult<()> {
    // A browser child can briefly outlive its parent. Retry only our own
    // temporary directory. Never enumerate or remove other application data.
    for _ in 0..30 {
        match std::fs::remove_dir_all(profile.path()) {
            Ok(()) => return Ok(()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(()),
            Err(_) => std::thread::sleep(std::time::Duration::from_millis(100)),
        }
    }
    profile.close().map_err(|_| "profile_cleanup_failed".into())
}

fn main() {
    if let Err(code) = run() {
        eprintln!("NaiWa Phone · {code}");
        std::process::exit(1);
    }
}
