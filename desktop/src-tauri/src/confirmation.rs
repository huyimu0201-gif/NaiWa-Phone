// SPDX-License-Identifier: Apache-2.0
//! The trusted main window draws local confirmations. Only one exact, live
//! action may receive an answer. No paths, file contents or secrets cross IPC.
use crate::{daemon::nonce, host::Host, platform, HostResult};
use serde_json::json;
use std::{
    sync::{mpsc, Arc, Mutex},
    time::Duration,
};
use tauri::{Manager, WebviewWindow};

struct Pending {
    id: String,
    sender: mpsc::Sender<bool>,
}

#[derive(Default)]
pub struct Confirmation(Mutex<Option<Pending>>);

impl Confirmation {
    pub fn cancel(&self) {
        self.0.lock().unwrap_or_else(|e| e.into_inner()).take();
    }

    fn begin(&self) -> HostResult<(String, mpsc::Receiver<bool>)> {
        let mut slot = self.0.lock().map_err(|_| "client_busy")?;
        if slot.is_some() {
            return Err("client_busy".into());
        }
        let id = nonce()?;
        let (sender, receiver) = mpsc::channel();
        *slot = Some(Pending {
            id: id.clone(),
            sender,
        });
        Ok((id, receiver))
    }

    pub fn answer(&self, id: &str, allow: bool) -> HostResult<()> {
        let mut slot = self.0.lock().map_err(|_| "client_busy")?;
        if slot.as_ref().is_none_or(|p| p.id != id) {
            return Err("expired_review".into());
        }
        let pending = slot.take().ok_or("expired_review")?;
        pending
            .sender
            .send(allow)
            .map_err(|_| "expired_review".into())
    }
}

// Called only inside a blocking worker, with Host.dialog held. The answer
// command, status and takeover paths never wait for that lock.
pub fn ask(window: &WebviewWindow, title: &str, detail: &str, action: &str) -> HostResult<()> {
    let host = window.state::<Arc<Host>>();
    host.trusted(window)?;
    if window.label() != "main" {
        return Err("bad_window".into());
    }
    let (id, receiver) = host.confirmation.begin()?;
    let data = json!({"id":id,"title":title,"detail":detail,"action":action});
    let shown = host.trusted(window).is_ok()
        && window
            .eval(format!(
                "window.dispatchEvent(new CustomEvent('naiwa-confirm',{{detail:{data}}}))"
            ))
            .is_ok();
    let accepted = shown && receiver.recv_timeout(Duration::from_secs(60)) == Ok(true);
    // Expiration or a torn-down renderer cannot authorize a future operation.
    let _ = host.confirmation.answer(&id, false);
    let _ = window.eval(format!(
        "window.dispatchEvent(new CustomEvent('naiwa-dismiss',{{detail:'{id}'}}))"
    ));
    if !accepted {
        return Err("native_cancelled".into());
    }
    host.trusted(window)?;
    if !platform::recent_input(window) {
        return Err("gesture_required".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn explicit_quit_releases_a_waiting_confirmation_without_approval() {
        let prompts = Confirmation::default();
        let (id, rx) = prompts.begin().unwrap();
        prompts.cancel();
        assert_eq!(rx.try_recv(), Err(mpsc::TryRecvError::Disconnected));
        assert!(prompts.answer(&id, true).is_err());
    }

    #[test]
    fn receipt_cannot_be_reused_or_answer_a_different_prompt() {
        let prompts = Confirmation::default();
        let (id, rx) = prompts.begin().unwrap();
        assert!(prompts.begin().is_err());
        assert!(prompts.answer("invalid", true).is_err());
        prompts.answer(&id, false).unwrap();
        assert!(!rx.recv().unwrap());
        assert!(prompts.answer(&id, true).is_err());
        let (other, next) = prompts.begin().unwrap();
        assert!(prompts.answer(&id, true).is_err());
        prompts.answer(&other, true).unwrap();
        assert!(next.recv().unwrap());
    }
}
