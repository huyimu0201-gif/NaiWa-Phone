// SPDX-License-Identifier: Apache-2.0
//! Small OS boundary. With no trusted local consent or clipboard backend, fail closed.
use crate::{geometry::Rect, HostResult};
use std::path::PathBuf;
use tauri::WebviewWindow;

#[derive(Clone, Copy)]
pub enum FileDialog {
    OpenPhoneCert,
    SaveDesktopCert,
    OpenBook,
    SaveBook,
    OpenCopy,
    SaveCopy,
    Send,
    Receive,
    Gif,
}

#[cfg(windows)]
mod win;
#[cfg(windows)]
pub use win::*;

#[cfg(not(windows))]
mod other {
    use super::*;

    pub fn attach(_: &WebviewWindow) -> HostResult<()> {
        Ok(())
    }
    pub fn set_aspect(_: &WebviewWindow, _: f64) -> HostResult<()> {
        Ok(())
    }
    pub fn memory_target(_: &WebviewWindow, _: bool) {}
    pub fn place(w: &WebviewWindow, r: Rect) -> HostResult<()> {
        w.set_size(tauri::PhysicalSize::new(r.w as u32, r.h as u32))
            .map_err(|_| "bad_window")?;
        w.set_position(tauri::PhysicalPosition::new(r.x, r.y))
            .map_err(|_| "bad_window".into())
    }
    pub fn recent_input(w: &WebviewWindow) -> bool {
        w.is_focused().unwrap_or(false)
    }
    pub fn primary_pressed(_: &WebviewWindow) -> bool {
        false
    }
    pub fn select(_: &WebviewWindow, _: FileDialog, _: &str) -> HostResult<PathBuf> {
        Err("picker_unavailable".into())
    }
    pub fn drag_copy(_: &WebviewWindow, _: PathBuf) -> HostResult<bool> {
        Err("drag_unavailable".into())
    }
    pub fn clipboard_event(_: &WebviewWindow, _: bool) -> HostResult<u32> {
        Err("clipboard_unavailable".into())
    }
    pub fn clipboard_sequence() -> u32 {
        0
    }
    pub fn clipboard_read(_: &WebviewWindow, _: u32) -> HostResult<String> {
        Err("clipboard_unavailable".into())
    }
    pub fn copy_finished(_: &WebviewWindow, _: u32, _: &str) -> HostResult<()> {
        Err("clipboard_unavailable".into())
    }
}
#[cfg(not(windows))]
pub use other::*;
