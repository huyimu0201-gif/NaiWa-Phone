// SPDX-License-Identifier: Apache-2.0
//! One native Ctrl+C or Ctrl+V per gesture. No clipboard content is stored here.
use crate::HostResult;
use std::sync::Mutex;

#[derive(Default)]
struct Fence {
    last_event: Option<u32>,
    stale_version: Option<u32>,
}

impl Fence {
    fn begin(&mut self, event: u32, version: u32) -> HostResult<()> {
        if self.last_event.replace(event) == Some(event) {
            return Err("gesture_required".into());
        }
        if version == 0 {
            return Err("clipboard_unavailable".into());
        }
        Ok(())
    }
}

#[derive(Default)]
pub struct Clipboard(Mutex<Fence>);

impl Clipboard {
    pub fn copy(
        &self,
        gesture: HostResult<u32>,
        sequence: impl Fn() -> u32,
        transfer: impl FnOnce(u32) -> HostResult<()>,
    ) -> HostResult<()> {
        let mut fence = self.0.try_lock().map_err(|_| "clipboard_busy")?;
        let version = sequence();
        // Block an old desktop draft even when the request fails before a reply arrives.
        fence.stale_version = Some(version);
        fence.begin(gesture?, version)?;
        let result = transfer(version);
        fence.stale_version = result.is_err().then(sequence);
        result
    }

    pub fn paste(
        &self,
        event: u32,
        sequence: impl Fn() -> u32,
        read: impl FnOnce(u32) -> HostResult<String>,
        dispatch: impl FnOnce(String) -> HostResult<()>,
    ) -> HostResult<()> {
        let mut fence = self.0.try_lock().map_err(|_| "clipboard_busy")?;
        let version = sequence();
        fence.begin(event, version)?;
        if fence.stale_version == Some(version) {
            return Err("clipboard_stale".into());
        }
        let text = read(version)?;
        if text.is_empty() || text.contains('\0') || text.chars().count() > 4096 {
            return Err("invalid_arguments".into());
        }
        if version != sequence() {
            return Err("clipboard_changed".into());
        }
        dispatch(text)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    #[test]
    fn failed_copy_blocks_the_old_draft_until_the_next_local_copy() {
        let gate = Clipboard::default();
        let version = Cell::new(2);
        let read_old = |_| -> HostResult<String> { panic!("old draft read") };
        let send_old = |_| -> HostResult<()> { panic!("old draft dispatched") };
        let error = gate.copy(
            Ok(10),
            || version.get(),
            |v| {
                assert_eq!(v, 2);
                let result = gate.paste(11, || version.get(), read_old, send_old);
                assert_eq!(result.unwrap_err(), "clipboard_busy");
                version.set(3);
                Err("clipboard_changed".into())
            },
        );
        assert_eq!(error.unwrap_err(), "clipboard_changed");
        let result = gate.paste(12, || version.get(), read_old, send_old);
        assert_eq!(result.unwrap_err(), "clipboard_stale");
        version.set(4);
        gate.paste(
            13,
            || version.get(),
            |_| Ok("fresh".into()),
            |text| {
                assert_eq!(text, "fresh");
                Ok(())
            },
        )
        .unwrap();
        assert!(gate
            .paste(13, || version.get(), read_old, send_old)
            .is_err());
    }

    #[test]
    fn changing_version_and_invalid_text_never_dispatch() {
        let gate = Clipboard::default();
        let version = Cell::new(20);
        let send = |_| -> HostResult<()> { panic!("invalid text dispatched") };
        let result = gate.paste(
            1,
            || version.get(),
            |_| {
                version.set(21);
                Ok("draft".into())
            },
            send,
        );
        assert_eq!(result.unwrap_err(), "clipboard_changed");
        for (n, text) in [String::new(), "a\0b".into(), "x".repeat(4097)]
            .into_iter()
            .enumerate()
        {
            assert!(gate
                .paste(2 + n as u32, || version.get(), |_| Ok(text), send)
                .is_err());
        }
    }

    #[test]
    fn no_clipboard_read_after_unverified_copy() {
        let gate = Clipboard::default();
        assert!(gate
            .copy(Err("copy_gesture_required".into()), || 3, |_| panic!())
            .is_err());
        assert!(gate.paste(14, || 3, |_| panic!(), |_| panic!()).is_err());
        gate.copy(Ok(15), || 3, |_| Ok(())).unwrap();
        gate.paste(16, || 4, |_| Ok("新内容".into()), |_| Ok(()))
            .unwrap();
    }
}
