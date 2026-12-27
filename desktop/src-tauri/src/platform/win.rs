// SPDX-License-Identifier: Apache-2.0
//! Win32 window geometry and user-initiated file/text exchange.
use super::*;
use crate::{
    commands::Edge,
    geometry::{resize, DEFAULT_ASPECT},
};
use std::{
    collections::HashMap,
    ffi::OsString,
    mem::size_of,
    os::windows::ffi::{OsStrExt, OsStringExt},
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    ptr,
    sync::{LazyLock, Mutex},
};
use webview2_com::Microsoft::Web::WebView2::Win32::{
    ICoreWebView2_3, COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN, COREWEBVIEW2_PHYSICAL_KEY_STATUS,
};
use webview2_com::{AcceleratorKeyPressedEventHandler, TrySuspendCompletedHandler};
use windows::{
    core::{Interface, PCWSTR},
    Win32::{
        System::{Com::IDataObject, Ole::DROPEFFECT_COPY},
        UI::Shell::{BHID_DataObject, IShellItem, SHCreateItemFromParsingName, SHDoDragDrop},
    },
};
use windows_sys::Win32::{
    Foundation::{GlobalFree, HWND, LPARAM, LRESULT, RECT, WPARAM},
    Graphics::Gdi::{GetMonitorInfoW, MonitorFromWindow, MONITORINFO, MONITOR_DEFAULTTONEAREST},
    System::{
        DataExchange::{
            CloseClipboard, EmptyClipboard, GetClipboardData, GetClipboardSequenceNumber,
            OpenClipboard, SetClipboardData,
        },
        LibraryLoader::GetModuleHandleW,
        Memory::{GlobalAlloc, GlobalLock, GlobalSize, GlobalUnlock, GMEM_MOVEABLE},
        Ole::CF_UNICODETEXT,
        SystemInformation::GetTickCount,
        Threading::{OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE},
    },
    UI::{
        Controls::Dialogs::*,
        HiDpi::GetDpiForWindow,
        Input::KeyboardAndMouse::{
            GetAsyncKeyState, GetKeyState, GetLastInputInfo, LASTINPUTINFO, VK_C, VK_CONTROL,
            VK_LBUTTON, VK_MENU, VK_RBUTTON, VK_SHIFT, VK_V,
        },
        Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
        WindowsAndMessaging::*,
    },
};

// Each top-level window has its own aspect. This small registry is never held
// while calling the event loop, including from a synchronous WM_SIZING.
static ASPECTS: LazyLock<Mutex<HashMap<usize, f64>>> = LazyLock::new(Mutex::default);

// A very short Ctrl+V may be released before IPC reaches the blocking worker.
// Capture its version at WebView key-down. No clipboard text or arbitrary keys
// are observed, and another window cannot spend this gesture.
struct ClipGesture {
    paste: bool,
    at: u32,
    version: u32,
}
static GESTURES: LazyLock<Mutex<HashMap<usize, ClipGesture>>> = LazyLock::new(Mutex::default);

pub fn set_aspect(w: &WebviewWindow, aspect: f64) -> HostResult<()> {
    let id = handle(w)?.addr();
    ASPECTS.lock().map_err(|_| "bad_window")?.insert(id, aspect);
    Ok(())
}

// Retain a wait-only process handle, not a PID that might later be reused.
#[derive(Default, Clone)]
pub struct BrowserProcess(std::sync::Arc<Mutex<Option<OwnedHandle>>>);
impl BrowserProcess {
    pub fn observe(&self, window: &WebviewWindow) {
        let state = self.0.clone();
        let _ = window.with_webview(move |view| unsafe {
            let mut pid = 0;
            if let Ok(browser) = view.controller().CoreWebView2() {
                if browser.BrowserProcessId(&mut pid).is_ok() && pid != 0 {
                    let h = OpenProcess(PROCESS_SYNCHRONIZE, 0, pid);
                    if !h.is_null() {
                        let handle = OwnedHandle::from_raw_handle(h);
                        if let Ok(mut slot) = state.lock() {
                            *slot = Some(handle);
                        }
                    }
                }
            }
        });
    }
    pub fn wait(&self) {
        if let Some(handle) = self.0.lock().ok().and_then(|mut slot| slot.take()) {
            unsafe {
                WaitForSingleObject(handle.as_raw_handle(), 5000);
            }
        }
    }
}

pub fn memory_target(w: &WebviewWindow, shown: bool) {
    // Do not trim the shared browser process, which may still present another
    // display. A WebView2 runtime without this interface still releases frames
    // through the existing visibility event.
    let _ = w.with_webview(move |view| unsafe {
        let controller = view.controller();
        let Ok(core) = controller.CoreWebView2() else {
            return;
        };
        // TrySuspend/Resume already switch MemoryUsageTargetLevel. Do not
        // mix explicit level changes with a pending suspend operation.
        if shown {
            if let Ok(view) = core.cast::<ICoreWebView2_3>() {
                let _ = view.Resume();
            }
            let _ = controller.SetIsVisible(true);
        } else if controller.SetIsVisible(false).is_ok() {
            if let Ok(view) = core.cast::<ICoreWebView2_3>() {
                let done = TrySuspendCompletedHandler::create(Box::new(|_, _| Ok(())));
                let _ = view.TrySuspend(&done);
            }
        }
    });
}

fn handle(w: &WebviewWindow) -> HostResult<HWND> {
    w.hwnd().map(|h| h.0).map_err(|_| "bad_window".into())
}

fn rect(r: RECT) -> Rect {
    Rect {
        x: r.left,
        y: r.top,
        w: r.right - r.left,
        h: r.bottom - r.top,
    }
}

unsafe extern "system" fn size_proc(
    hwnd: HWND,
    msg: u32,
    wp: WPARAM,
    lp: LPARAM,
    tag: usize,
    _: usize,
) -> LRESULT {
    if msg == WM_NCDESTROY {
        if let Ok(mut all) = ASPECTS.lock() {
            all.remove(&hwnd.addr());
        }
        RemoveWindowSubclass(hwnd, Some(size_proc), tag);
    }
    if msg == WM_NCDESTROY || (msg == WM_ACTIVATE && wp & 0xffff == 0) {
        if let Ok(mut all) = GESTURES.lock() {
            all.remove(&hwnd.addr());
        }
    }
    if (msg == WM_SIZING || msg == WM_MOVING) && lp != 0 {
        let aspect = ASPECTS
            .lock()
            .ok()
            .and_then(|all| all.get(&hwnd.addr()).copied())
            .unwrap_or_default();
        if aspect <= 0. {
            return DefSubclassProc(hwnd, msg, wp, lp);
        }
        let mut info = MONITORINFO {
            cbSize: size_of::<MONITORINFO>() as u32,
            ..Default::default()
        };
        let mon = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
        if GetMonitorInfoW(mon, &mut info) != 0 {
            let area = rect(info.rcWork);
            let dpi = f64::from(GetDpiForWindow(hwnd)) / 96.;
            // Windows supplies a writable RECT only for the two messages above.
            let pos = &mut *(lp as *mut RECT);
            let next = if msg == WM_SIZING {
                let edge = match wp as u32 {
                    WMSZ_LEFT => Edge::W,
                    WMSZ_RIGHT => Edge::E,
                    WMSZ_TOP => Edge::N,
                    WMSZ_BOTTOM => Edge::S,
                    WMSZ_TOPLEFT => Edge::Nw,
                    WMSZ_TOPRIGHT => Edge::Ne,
                    WMSZ_BOTTOMLEFT => Edge::Sw,
                    WMSZ_BOTTOMRIGHT => Edge::Se,
                    _ => return DefSubclassProc(hwnd, msg, wp, lp),
                };
                resize(rect(*pos), edge, aspect, dpi, area)
            } else {
                rect(*pos).snap(area, dpi)
            };
            *pos = RECT {
                left: next.x,
                top: next.y,
                right: next.x + next.w,
                bottom: next.y + next.h,
            };
            return 1;
        }
    }
    DefSubclassProc(hwnd, msg, wp, lp)
}

pub fn attach(w: &WebviewWindow) -> HostResult<()> {
    let hwnd = handle(w)?;
    // Tao assigns its window icon to ICON_SMALL. Give Explorer and Alt+Tab
    // the matching standard large icon from the very same application group.
    // LoadIconW returns a shared handle with module lifetime.
    unsafe {
        let module = GetModuleHandleW(ptr::null());
        if module.is_null() {
            return Err("missing_app_icon".into());
        }
        let id = tauri::utils::platform::WINDOWS_APP_ICON_RESOURCE_ID;
        let icon = LoadIconW(module, id as *const u16);
        if icon.is_null() {
            return Err("missing_app_icon".into());
        }
        SendMessageW(hwnd, WM_SETICON, ICON_BIG as usize, icon as isize);
    }
    let frame = w.clone();
    let owner = hwnd.addr();
    w.with_webview(move |view| {
        // Also remove native context-menu paste, print and save actions. Ctrl+V goes
        // through the same controlled command regardless of debug/release profile.
        let configured = unsafe {
            let controller = view.controller();
            let handler = AcceleratorKeyPressedEventHandler::create(Box::new(move |_, args| {
                let Some(args) = args else { return Ok(()) };
                let mut kind = COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN;
                args.KeyEventKind(&mut kind)?;
                if kind != COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN
                    || GetForegroundWindow().addr() != owner
                    || GetKeyState(i32::from(VK_CONTROL)) >= 0
                    || GetKeyState(i32::from(VK_SHIFT)) < 0
                    || GetKeyState(i32::from(VK_MENU)) < 0
                {
                    return Ok(());
                }
                let mut key = 0;
                args.VirtualKey(&mut key)?;
                if key != u32::from(VK_V) && key != u32::from(VK_C) {
                    return Ok(());
                }
                let mut status = COREWEBVIEW2_PHYSICAL_KEY_STATUS::default();
                args.PhysicalKeyStatus(&mut status)?;
                if !status.WasKeyDown.as_bool() {
                    if let Ok(mut all) = GESTURES.lock() {
                        all.insert(
                            owner,
                            ClipGesture {
                                paste: key == u32::from(VK_V),
                                at: GetTickCount(),
                                version: clipboard_sequence(),
                            },
                        );
                    }
                }
                Ok(())
            }));
            let mut token = 0;
            controller
                .CoreWebView2()
                .and_then(|browser| browser.Settings())
                .and_then(|settings| {
                    settings.SetAreDefaultScriptDialogsEnabled(false)?;
                    settings.SetAreDefaultContextMenusEnabled(false)?;
                    controller.add_AcceleratorKeyPressed(&handler, &mut token)
                })
        };
        if configured.is_err() {
            let _ = frame.destroy();
        }
    })
    .map_err(|_| "bad_window")?;
    // Called on the owner thread, once per HWND. Undone on WM_NCDESTROY.
    if unsafe { SetWindowSubclass(hwnd, Some(size_proc), 1, 0) } == 0 {
        return Err("bad_window".into());
    }
    set_aspect(w, DEFAULT_ASPECT)
}

pub fn place(w: &WebviewWindow, r: Rect) -> HostResult<()> {
    let win = handle(w)?;
    // One transaction preserves the stationary edge and avoids intermediate aspect ratios.
    if unsafe {
        SetWindowPos(
            win,
            ptr::null_mut(),
            r.x,
            r.y,
            r.w,
            r.h,
            SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER,
        )
    } == 0
    {
        return Err("bad_window".into());
    }
    Ok(())
}

fn active(win: HWND) -> bool {
    unsafe {
        !win.is_null()
            && GetForegroundWindow() == win
            && IsWindowVisible(win) != 0
            && IsIconic(win) == 0
    }
}

pub fn recent_input(w: &WebviewWindow) -> bool {
    let Ok(win) = handle(w) else { return false };
    let mut info = LASTINPUTINFO {
        cbSize: size_of::<LASTINPUTINFO>() as u32,
        dwTime: 0,
    };
    active(win)
        && unsafe {
            GetLastInputInfo(&mut info) != 0 && GetTickCount().wrapping_sub(info.dwTime) < 1200
        }
}

pub fn primary_pressed(w: &WebviewWindow) -> bool {
    let Ok(win) = handle(w) else { return false };
    active(win)
        && unsafe {
            let primary = if GetSystemMetrics(SM_SWAPBUTTON) != 0 {
                VK_RBUTTON
            } else {
                VK_LBUTTON
            };
            GetAsyncKeyState(i32::from(primary)) < 0
        }
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}

fn drag_object(path: &std::path::Path) -> HostResult<IDataObject> {
    let name: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    // Ask the Shell for one file object, never publish it to the system clipboard.
    unsafe {
        let item: IShellItem = SHCreateItemFromParsingName(PCWSTR(name.as_ptr()), None)
            .map_err(|_| "drag_unavailable")?;
        item.BindToHandler(None, &BHID_DataObject)
            .map_err(|_| "drag_unavailable".into())
    }
}

pub fn drag_copy(window: &WebviewWindow, path: PathBuf) -> HostResult<bool> {
    let frame = window.clone();
    let (tx, rx) = std::sync::mpsc::channel();
    // WebView2's UI thread owns the OLE apartment. The Shell supplies its standard
    // IDropSource and nested event loop, with only the copy effect enabled.
    window
        .run_on_main_thread(move || {
            let result = (|| {
                let hwnd = frame.hwnd().map_err(|_| "bad_window")?;
                let data = drag_object(&path)?;
                unsafe {
                    if !primary_pressed(&frame) {
                        return Err("gesture_required".into());
                    }
                    let effect = SHDoDragDrop(Some(hwnd), &data, None, DROPEFFECT_COPY)
                        .map_err(|_| "drag_unavailable")?;
                    Ok(effect == DROPEFFECT_COPY)
                }
            })();
            let _ = tx.send(result);
        })
        .map_err(|_| "bad_window")?;
    rx.recv().map_err(|_| "bad_window")?
}

#[cfg(test)]
pub(crate) fn read_shell_drop(path: &std::path::Path) -> PathBuf {
    use windows::Win32::{
        System::{
            Com::{DVASPECT_CONTENT, FORMATETC, STGMEDIUM, TYMED_HGLOBAL},
            Ole::{OleInitialize, OleUninitialize, ReleaseStgMedium, CF_HDROP},
        },
        UI::Shell::{DragQueryFileW, HDROP},
    };

    struct Apartment;
    impl Drop for Apartment {
        fn drop(&mut self) {
            unsafe { OleUninitialize() }
        }
    }
    struct Medium(STGMEDIUM);
    impl Drop for Medium {
        fn drop(&mut self) {
            unsafe { ReleaseStgMedium(&mut self.0) }
        }
    }
    // Act as a local recipient. No clipboard, pointer synthesis, user window
    // or file manager is involved. The Shell owns the HGLOBAL until release.
    unsafe {
        OleInitialize(None).unwrap();
        let _apartment = Apartment;
        let data = drag_object(path).unwrap();
        let format = FORMATETC {
            cfFormat: CF_HDROP.0,
            ptd: ptr::null_mut(),
            dwAspect: DVASPECT_CONTENT.0,
            lindex: -1,
            tymed: TYMED_HGLOBAL.0 as u32,
        };
        assert!(data.QueryGetData(&format).is_ok());
        let medium = Medium(data.GetData(&format).unwrap());
        assert_eq!(medium.0.tymed, TYMED_HGLOBAL.0 as u32);
        let files = HDROP(medium.0.u.hGlobal.0);
        assert_eq!(DragQueryFileW(files, u32::MAX, None), 1);
        let size = DragQueryFileW(files, 0, None);
        assert!(size > 0 && size <= 32767);
        let mut name = vec![0; size as usize + 1];
        assert_eq!(DragQueryFileW(files, 0, Some(&mut name)), size);
        PathBuf::from(OsString::from_wide(&name[..size as usize]))
    }
}

#[cfg(test)]
#[test]
fn native_shell_object_exposes_a_file_drop_without_dragging_or_using_the_clipboard() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("NaiWa-received.bin");
    std::fs::write(&path, b"demo").unwrap();
    assert_eq!(
        std::fs::canonicalize(read_shell_drop(&path)).unwrap(),
        std::fs::canonicalize(&path).unwrap()
    );
}

pub fn select(w: &WebviewWindow, kind: FileDialog, suggested: &str) -> HostResult<PathBuf> {
    use FileDialog::*;
    let (save, title) = match kind {
        OpenPhoneCert => (false, "选择手机导出的公开证书 phone.crt"),
        SaveDesktopCert => (true, "另存电脑公开证书 desktop.crt · 仅新建"),
        OpenBook => (false, "导入本地任务剧本"),
        SaveBook => (true, "导出任务剧本 · 仅新建"),
        OpenCopy => (false, "选择客户端配置以预览变更 · 确认前不会写入"),
        SaveCopy => (true, "另存为新副本 · 保留原有文件"),
        Send => (false, "选择单个文件发送到已授权的手机"),
        Receive => (true, "保存手机文件 · 不覆盖已有文件"),
        Gif => (true, "另存操作复盘 GIF · 仅新建"),
    };
    let title = wide(title);
    let filter = wide(match kind {
        OpenBook | SaveBook => "任务剧本\0*.json\0",
        OpenPhoneCert | SaveDesktopCert => "公开证书\0*.crt\0",
        OpenCopy => "客户端配置\0*.json;*.jsonc;*.toml;*.yaml;*.yml\0",
        Gif => "操作复盘 GIF\0*.gif\0",
        _ => "文件\0*.*\0",
    });
    let mut buffer = vec![0_u16; 32768];
    let hint = wide(suggested);
    if hint.len() > buffer.len() {
        return Err("invalid_file".into());
    }
    buffer[..hint.len()].copy_from_slice(&hint);
    let mut dialog = OPENFILENAMEW {
        lStructSize: size_of::<OPENFILENAMEW>() as u32,
        hwndOwner: handle(w)?,
        lpstrTitle: title.as_ptr(),
        lpstrFilter: filter.as_ptr(),
        lpstrFile: buffer.as_mut_ptr(),
        nMaxFile: buffer.len() as u32,
        Flags: OFN_EXPLORER
            | OFN_NOCHANGEDIR
            | OFN_DONTADDTORECENT
            | OFN_NODEREFERENCELINKS
            | OFN_PATHMUSTEXIST
            | if save {
                OFN_NOTESTFILECREATE
            } else {
                OFN_FILEMUSTEXIST
            },
        ..Default::default()
    };
    let ok = unsafe {
        if save {
            GetSaveFileNameW(&mut dialog)
        } else {
            GetOpenFileNameW(&mut dialog)
        }
    };
    if ok == 0 {
        return Err("native_cancelled".into());
    }
    let end = buffer.iter().position(|n| *n == 0).ok_or("invalid_file")?;
    let path = PathBuf::from(OsString::from_wide(&buffer[..end]));
    Ok(path)
}

pub fn clipboard_event(w: &WebviewWindow, paste: bool) -> HostResult<u32> {
    let win = handle(w)?;
    if let Some(gesture) = GESTURES
        .lock()
        .map_err(|_| "clipboard_busy")?
        .remove(&win.addr())
    {
        if gesture.paste == paste
            && active(win)
            && unsafe { GetTickCount().wrapping_sub(gesture.at) } <= 400
        {
            if gesture.version != clipboard_sequence() {
                return Err("clipboard_changed".into());
            }
            return Ok(gesture.at);
        }
    }
    let mut info = LASTINPUTINFO {
        cbSize: size_of::<LASTINPUTINFO>() as u32,
        dwTime: 0,
    };
    let key = if paste { VK_V } else { VK_C };
    if !active(win)
        || unsafe {
            GetLastInputInfo(&mut info) == 0
                || GetTickCount().wrapping_sub(info.dwTime) > 400
                || GetAsyncKeyState(i32::from(VK_CONTROL)) >= 0
                || GetAsyncKeyState(i32::from(key)) >= 0
        }
    {
        return Err(if paste {
            "paste_gesture_required"
        } else {
            "copy_gesture_required"
        }
        .into());
    }
    Ok(info.dwTime)
}

pub fn clipboard_sequence() -> u32 {
    unsafe { GetClipboardSequenceNumber() }
}

pub fn clipboard_read(w: &WebviewWindow, version: u32) -> HostResult<String> {
    let win = handle(w)?;
    if !active(win) || version != clipboard_sequence() {
        return Err("clipboard_changed".into());
    }
    // The OS owns the HGLOBAL. Bound and validate the UTF-16 span while it is locked.
    unsafe {
        if OpenClipboard(win) == 0 {
            return Err("clipboard_busy".into());
        }
        let result = (|| {
            if version != clipboard_sequence() {
                return Err("clipboard_changed".into());
            }
            let data = GetClipboardData(CF_UNICODETEXT.into());
            if data.is_null() {
                return Err("clipboard_unavailable".into());
            }
            let size = GlobalSize(data) / size_of::<u16>();
            if size == 0 {
                return Err("clipboard_unavailable".into());
            }
            let units = GlobalLock(data) as *const u16;
            if units.is_null() {
                return Err("clipboard_busy".into());
            }
            // 4096 Unicode scalar values can occupy up to 8192 UTF-16 units.
            let slice = std::slice::from_raw_parts(units, size.min(8193));
            let text = slice
                .iter()
                .position(|&c| c == 0)
                .and_then(|end| String::from_utf16(&slice[..end]).ok());
            GlobalUnlock(data);
            if !active(win) || version != clipboard_sequence() {
                return Err("clipboard_changed".into());
            }
            text.ok_or_else(|| "invalid_arguments".into())
        })();
        CloseClipboard();
        result
    }
}

pub fn copy_finished(w: &WebviewWindow, version: u32, text: &str) -> HostResult<()> {
    let win = handle(w)?;
    if !active(win) || text.is_empty() || text.contains('\0') || text.chars().count() > 4096 {
        return Err("copy_cancelled".into());
    }
    let data = wide(text);
    // A copy never reads clipboard content. Compare sequence numbers again *under* the
    // clipboard lock, so a concurrent local copy cannot be silently replaced.
    unsafe {
        if OpenClipboard(win) == 0 {
            return Err("clipboard_busy".into());
        }
        let result = (|| {
            if !active(win) || GetClipboardSequenceNumber() != version {
                return Err("clipboard_changed".into());
            }
            let bytes = data.len() * size_of::<u16>();
            let memory = GlobalAlloc(GMEM_MOVEABLE, bytes);
            if memory.is_null() {
                return Err("clipboard_busy".into());
            }
            let out = GlobalLock(memory) as *mut u16;
            if out.is_null() {
                GlobalFree(memory);
                return Err("clipboard_busy".into());
            }
            ptr::copy_nonoverlapping(data.as_ptr(), out, data.len());
            GlobalUnlock(memory);
            if EmptyClipboard() == 0 || SetClipboardData(CF_UNICODETEXT.into(), memory).is_null() {
                GlobalFree(memory);
                return Err("clipboard_busy".into());
            }
            // Ownership of memory transferred to the OS.
            Ok(())
        })();
        CloseClipboard();
        result
    }
}
