// SPDX-License-Identifier: Apache-2.0
//! One desktop per local session and profile. Claim before starting Python so a
//! second launch never replaces the resident daemon's MCP rendezvous.
use super::{activate, AppHandle, Manager, WebviewWindow, EXIT, OPEN};
use crate::HostResult;
use std::{
    env,
    hash::{DefaultHasher, Hash, Hasher},
    os::windows::io::{FromRawHandle, OwnedHandle},
    ptr,
    time::{Duration, Instant},
};
use windows_sys::{
    w,
    Win32::{
        Foundation::{GetLastError, ERROR_ALREADY_EXISTS, HWND, LPARAM, LRESULT, WPARAM},
        System::Threading::CreateMutexW,
        UI::{
            Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
            WindowsAndMessaging::{
                AllowSetForegroundWindow, FindWindowExW, GetPropW, GetWindowThreadProcessId,
                PostMessageW, RegisterWindowMessageW, RemovePropW, SetPropW, WM_NCDESTROY,
            },
        },
    },
};

pub struct Instance {
    _mutex: OwnedHandle,
    marker: Vec<u16>,
    open: u32,
    isolated: bool,
}

fn marker(demo: bool, isolated: bool) -> Vec<u16> {
    let mut key = DefaultHasher::new();
    env::var_os("LOCALAPPDATA").hash(&mut key);
    demo.hash(&mut key);
    isolated.hash(&mut key);
    if isolated {
        env::temp_dir().hash(&mut key);
    }
    format!("Local\\io.naiwa.phone.desktop.{:016x}\0", key.finish())
        .encode_utf16()
        .collect()
}

impl Instance {
    pub fn claim(demo: bool, isolated: bool) -> HostResult<Option<Self>> {
        let marker = marker(demo, isolated);
        unsafe {
            let open = RegisterWindowMessageW(w!("io.naiwa.phone.desktop.Show"));
            let mutex = CreateMutexW(ptr::null(), 0, marker.as_ptr());
            let exists = GetLastError() == ERROR_ALREADY_EXISTS;
            if mutex.is_null() {
                return Err("instance_lock_failed".into());
            }
            let mutex = OwnedHandle::from_raw_handle(mutex);
            if open == 0 {
                return Err("instance_message_failed".into());
            }
            if !exists {
                return Ok(Some(Self {
                    _mutex: mutex,
                    marker,
                    open,
                    isolated,
                }));
            }
            // The first launch may still be starting the local daemon. Target
            // only its tagged top-level window, including a hidden one.
            drop(mutex);
            let deadline = Instant::now() + Duration::from_secs(25);
            while Instant::now() < deadline {
                let mut hwnd = ptr::null_mut();
                loop {
                    hwnd = FindWindowExW(ptr::null_mut(), hwnd, w!("Tauri Window"), ptr::null());
                    if hwnd.is_null() {
                        break;
                    }
                    if GetPropW(hwnd, marker.as_ptr()) == hwnd {
                        let mut pid = 0;
                        GetWindowThreadProcessId(hwnd, &mut pid);
                        if pid != 0 {
                            AllowSetForegroundWindow(pid);
                            if PostMessageW(hwnd, open, 0, 0) != 0 {
                                return Ok(None);
                            }
                        }
                    }
                }
                std::thread::sleep(Duration::from_millis(80));
            }
        }
        Err("instance_unavailable".into())
    }

    pub fn attach(&self, window: &WebviewWindow) -> HostResult<()> {
        let hwnd = window.hwnd().map_err(|_| "bad_window")?.0;
        unsafe {
            // Only explicitly isolated smoke sessions accept this exit signal.
            let quit = self
                .isolated
                .then(|| RegisterWindowMessageW(w!("io.naiwa.phone.desktop.IsolatedQuit")));
            if quit == Some(0) || SetPropW(hwnd, self.marker.as_ptr(), hwnd) == 0 {
                return Err("instance_message_failed".into());
            }
            let handler = Box::into_raw(Box::new(Handler {
                app: window.app_handle().clone(),
                marker: self.marker.clone(),
                open: self.open,
                quit,
            }));
            if SetWindowSubclass(hwnd, Some(receive), 1, handler as usize) == 0 {
                RemovePropW(hwnd, self.marker.as_ptr());
                drop(Box::from_raw(handler));
                return Err("instance_listener_failed".into());
            }
        }
        Ok(())
    }
}

struct Handler {
    app: AppHandle,
    marker: Vec<u16>,
    open: u32,
    quit: Option<u32>,
}

unsafe extern "system" fn receive(
    hwnd: HWND,
    msg: u32,
    wp: WPARAM,
    lp: LPARAM,
    tag: usize,
    data: usize,
) -> LRESULT {
    // Owned exclusively by this HWND's event thread from SetWindowSubclass
    // through WM_NCDESTROY. No reference survives a reentrant Tauri call.
    if msg == WM_NCDESTROY {
        RemoveWindowSubclass(hwnd, Some(receive), tag);
        let handler = Box::from_raw(data as *mut Handler);
        RemovePropW(hwnd, handler.marker.as_ptr());
    } else {
        let handler = &*(data as *const Handler);
        if msg == handler.open || Some(msg) == handler.quit {
            let action = if msg == handler.open { OPEN } else { EXIT };
            let app = handler.app.clone();
            let _ = activate(&app, action);
            return 0;
        }
    }
    DefSubclassProc(hwnd, msg, wp, lp)
}

#[test]
fn smoke_demo_and_resident_windows_have_distinct_names() {
    assert_eq!(marker(false, false), marker(false, false));
    assert_ne!(marker(false, false), marker(true, false));
    assert_ne!(marker(false, false), marker(false, true));
    assert_ne!(marker(true, true), marker(false, true));
}
