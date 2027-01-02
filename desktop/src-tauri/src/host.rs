// SPDX-License-Identifier: Apache-2.0
//! IPC boundary. The daemon independently checks leases, screen epochs, policy and approvals.
use serde_json::{json, Value};
use std::{
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    time::{Duration, Instant},
};
use tauri::{Manager, State, Url, WebviewWindow};

use crate::{
    clipboard::Clipboard,
    commands::{Action, Arguments, Mode, Request, TouchPhase, WirelessStop},
    confirmation::{ask, Confirmation},
    daemon::{nonce, Daemon},
    files::Selections,
    geometry::Layout,
    panes::{Pane, Registry},
    platform, projection, HostResult,
};

pub fn trusted_url(url: &Url) -> bool {
    let (scheme, host) = if cfg!(windows) {
        ("https", "tauri.localhost")
    } else {
        ("tauri", "localhost")
    };
    url.scheme() == scheme
        && url.host_str() == Some(host)
        && url.port().is_none()
        && url.username().is_empty()
        && url.password().is_none()
        && matches!(url.path(), "/" | "/index.html")
        && url.query().is_none()
        && url.fragment().is_none()
}

pub struct Host {
    pub daemon: Daemon,
    pub layout: Mutex<Layout>,
    pub selections: Selections,
    windows: Registry,
    clipboard: Clipboard,
    closed: AtomicBool,
    pub confirmation: Confirmation,
    // Never replay a queued command behind an in-app confirmation.
    dialog: Mutex<()>,
    invitation: Mutex<(u64, Option<String>)>,
}

/// The renderer supplies the binding of its painted frame. Verify it against
/// the main window's current inventory before the daemon's atomic ownership check.
fn stop_wireless(
    windows: &Registry,
    stop: &WirelessStop,
    mut status: impl FnMut() -> HostResult<Value>,
    dispatch: impl FnOnce() -> HostResult<Value>,
) -> HostResult<Value> {
    stop.verify(&windows.visible("main", status()?)?)?;
    match dispatch() {
        Ok(receipt) => {
            // Both true and false stopping receipts confirm local closure.
            windows.close(&stop.pane)?;
            Ok(receipt)
        }
        Err(error)
            if matches!(
                error.as_str(),
                "dispatch_outcome_unknown" | "invalid_daemon_response"
            ) =>
        {
            // Read-only reconciliation. Losing a reply never authorizes a
            // second stop, a fallback close or a claim that wireless stopped.
            windows.unconfirmed(&stop.pane)?;
            if windows.refresh("main", status).is_ok_and(|snapshot| {
                snapshot["panes"]
                    .as_array()
                    .is_some_and(|rows| rows.iter().all(|p| p["pane"] != stop.pane))
            }) {
                Ok(json!({"closed":true,"stopping":false}))
            } else {
                Err("dispatch_outcome_unknown".into())
            }
        }
        Err(error) => Err(error),
    }
}

impl Host {
    pub fn new(daemon: Daemon) -> Self {
        Self {
            daemon,
            layout: Mutex::default(),
            selections: Selections::default(),
            windows: Registry::default(),
            clipboard: Clipboard::default(),
            closed: AtomicBool::new(false),
            confirmation: Confirmation::default(),
            dialog: Mutex::new(()),
            invitation: Mutex::default(),
        }
    }

    pub fn cancel_invitation(self: &Arc<Self>, window: &WebviewWindow) {
        if window.label() != "main" {
            return;
        }
        let session = self.invitation.lock().ok().and_then(|mut guard| {
            guard.0 += 1;
            guard.1.take()
        });
        if let Some(session) = session {
            let host = self.clone();
            let _ = window.set_content_protected(false);
            std::thread::spawn(move || {
                let _ = host.daemon.post(&json!({"op":"enroll_companion",
                    "request":{"action":"cancel","session":session}}));
            });
        }
    }

    pub fn stop(&self) {
        self.closed.store(true, Ordering::Release);
        self.selections.clear();
        self.daemon.close();
    }

    pub(crate) fn trusted(&self, window: &WebviewWindow) -> HostResult<()> {
        if self.closed.load(Ordering::Acquire)
            || !self.windows.known(window.label())
            || !window.url().is_ok_and(|url| trusted_url(&url))
        {
            return Err("bad_window".into());
        }
        Ok(())
    }

    // Never exchange pane handles, frames or approval tickets across windows.
    // Push the device-wide authority change before resolving the original IPC.
    fn notify_peers(&self, from: &WebviewWindow, device: &str, result: Option<&Value>) {
        let detail = json!({"device":device,"authority":result});
        for (label, peer) in from.app_handle().webview_windows() {
            if label != from.label()
                && self.windows.peer(&label, device)
                && self.trusted(&peer).is_ok()
            {
                let _ = peer.eval(format!(
                    "window.dispatchEvent(new CustomEvent('naiwa-peer',{{detail:{detail}}}))"
                ));
            }
        }
    }

    fn execute(&self, window: &WebviewWindow, request: Request) -> HostResult<Value> {
        use Request::*;
        self.trusted(window)?;
        let _change = if matches!(
            request,
            Open { .. } | OpenApp { .. } | Close { .. } | StopWireless(_)
        ) {
            Some(
                self.windows
                    .changing
                    .try_lock()
                    .map_err(|_| "client_busy")?,
            )
        } else {
            None
        };
        let child = self.windows.authorize(window.label(), &request)?;
        let demo = self.daemon.demo;
        let foreground = || {
            if platform::recent_input(window) {
                Ok(())
            } else {
                Err("gesture_required")
            }
        };
        match &request {
            ConfirmLocal { id, allow } => {
                if *allow {
                    foreground()?;
                }
                self.confirmation.answer(id, *allow)?;
                return Ok(json!({"accepted":true}));
            }
            InstallCompanion(binding) => {
                foreground()?;
                let _exclusive = self.dialog.try_lock().map_err(|_| "client_busy")?;
                let live = self
                    .windows
                    .visible(window.label(), self.daemon.post(&json!({"op":"status"}))?)?;
                if !binding.live(&live)
                    || !live["surfaces"].as_array().is_some_and(|rows| {
                        rows.iter().any(|row| {
                            row["device"] == binding.device
                                && row["virtual"] == false
                                && row["route"] == "usb"
                        })
                    })
                {
                    return Err("companion_usb_required".into());
                }
                let reply = self.daemon.post(&request.wire()?)?;
                return projection::public(&request, &reply, self.daemon.port);
            }
            ShowReview { device, id } => {
                if !demo {
                    foreground()?;
                }
                let snapshot = self.daemon.post(&json!({"op":"status"}))?;
                let label = self.windows.for_review(&snapshot, device, id)?;
                let peer = window
                    .app_handle()
                    .get_webview_window(&label)
                    .ok_or("bad_window")?;
                self.trusted(&peer)?;
                crate::tray::restore(&peer).map_err(|_| "bad_window")?;
                let _ = peer.eval("window.dispatchEvent(new CustomEvent('naiwa-peer'))");
                return Ok(json!({"shown":true}));
            }
            Status {} => {
                self.selections.expire();
                return self.windows.refresh(window.label(), || {
                    projection::status(&self.daemon.post(&request.wire()?)?, demo)
                });
            }
            StopWireless(stop) => {
                let _exclusive = self.dialog.try_lock().map_err(|_| "client_busy")?;
                let result = stop_wireless(
                    &self.windows,
                    stop,
                    || projection::status(&self.daemon.post(&json!({"op":"status"}))?, demo),
                    || {
                        self.trusted(window)?;
                        if !demo {
                            foreground()?;
                        }
                        let reply = self.daemon.post(&request.wire()?)?;
                        projection::public(&request, &reply, self.daemon.port)
                    },
                );
                self.notify_peers(window, &stop.device, None);
                return result;
            }
            VideoTicket(target) => {
                // An MCP lease alone cannot start a desktop stream. A matching native
                // open must already have created a pane for this exact surface.
                let live = self
                    .windows
                    .visible(window.label(), self.daemon.post(&json!({"op":"status"}))?)?;
                if !live["panes"].as_array().is_some_and(|rows| {
                    rows.iter()
                        .any(|p| p["device"] == target.device && p["virtual"] == target.isolated)
                }) {
                    return Err("display_unavailable".into());
                }
            }
            Host {} | Window { .. } => {
                let owner = child.as_ref().map_or(&self.layout, |child| &child.layout);
                let mut layout = owner.lock().map_err(|_| "bad_window")?;
                if let Window {
                    action,
                    edge,
                    aspect,
                    theme,
                } = request
                {
                    layout.apply(window, action, edge, aspect, theme)?;
                }
                let mut info = layout.state(demo);
                if let Some(child) = &child {
                    info["child"] = child.describe()
                }
                return Ok(info);
            }
            EnrollCompanion { request } => {
                use crate::files::enrollment::{self, Enrollment::*};
                if matches!(request, Poll { .. } | Cancel { .. } | Probe { .. }) {
                    if matches!(request, Poll { .. } | Probe { .. })
                        && (!window.is_visible().unwrap_or(false)
                            || window.is_minimized().unwrap_or(true))
                    {
                        return Err("bad_window".into());
                    }
                    let result = enrollment::run(window, &self.daemon, request)?;
                    if matches!(request, Cancel { .. }) {
                        let mut state = self.invitation.lock().map_err(|_| "bad_window")?;
                        if state.1.as_deref() == result["session"].as_str() {
                            state.1 = None;
                            drop(state);
                            let _ = window.set_content_protected(false);
                        }
                    }
                    return Ok(result);
                }
                if !matches!(request, Networks { .. }) {
                    foreground()?;
                }
                let _exclusive = self.dialog.try_lock().map_err(|_| "client_busy")?;
                let epoch = self.invitation.lock().map_err(|_| "bad_window")?.0;
                let reply = enrollment::run(window, &self.daemon, request)?;
                if matches!(request, Invite { .. } | Resume { .. }) {
                    let mut state = self.invitation.lock().map_err(|_| "bad_window")?;
                    if state.0 != epoch {
                        drop(state);
                        let _ = self.daemon.post(&json!({"op":"enroll_companion",
                            "request":{"action":"cancel","session":reply["session"]}}));
                        let _ = window.set_content_protected(false);
                        return Err("native_cancelled".into());
                    }
                    state.1 = reply["session"].as_str().map(str::to_owned);
                }
                return Ok(reply);
            }
            PlaybookImport {} | PlaybookExport { .. } => {
                foreground()?;
                let _exclusive = self.dialog.try_lock().map_err(|_| "client_busy")?;
                return crate::files::books::exchange(window, &self.daemon, &request);
            }
            McpScan {} => return self.selections.execute(window, &self.daemon, &request),
            McpVerify { .. }
            | McpPreview { .. }
            | McpWrite { .. }
            | McpUndo { .. }
            | ConfigPreview { .. }
            | ConfigApply { .. }
            | ConfigWrite { .. }
            | ConfigRollback { .. }
            | GifSave { .. }
            | FilePush { .. }
            | FilePull(_)
            | FileStage(_)
            | FileDrag { .. } => {
                let _exclusive = self.dialog.try_lock().map_err(|_| "client_busy")?;
                return self.selections.execute(window, &self.daemon, &request);
            }
            Copy(binding) => {
                let started = Instant::now();
                self.clipboard.copy(
                    platform::clipboard_event(window, false),
                    platform::clipboard_sequence,
                    |version| {
                        let _exclusive = self.dialog.try_lock().map_err(|_| "client_busy")?;
                        let reply = self.daemon.post(&request.wire()?)?;
                        let live = self.daemon.post(&json!({"op":"status"}))?;
                        if !binding.live(&live) || started.elapsed() > Duration::from_secs(3) {
                            return Err("copy_cancelled".into());
                        }
                        self.trusted(window)?;
                        platform::copy_finished(
                            window,
                            version,
                            reply["text"].as_str().ok_or("selection_unverified")?,
                        )
                    },
                )?;
                return Ok(json!({"copied":true}));
            }
            Paste(binding) => {
                let started = Instant::now();
                let _exclusive = self.dialog.try_lock().map_err(|_| "clipboard_busy")?;
                self.clipboard.paste(
                    platform::clipboard_event(window, true)?,
                    platform::clipboard_sequence,
                    |version| {
                        let text = platform::clipboard_read(window, version)?;
                        self.trusted(window)?;
                        foreground()?;
                        if started.elapsed() > Duration::from_millis(1200) {
                            return Err("gesture_required".into());
                        }
                        Ok(text)
                    },
                    |text| {
                        let input = Input {
                            device: binding.device.clone(),
                            isolated: binding.isolated,
                            stream: binding.stream.clone(),
                            generation: binding.generation,
                            epoch: binding.epoch,
                            action: Action::Text,
                            after_touch: None,
                            arguments: Arguments::Text {
                                text,
                                mode: Mode::Insert,
                            },
                        };
                        let reply = self.daemon.post(&input.wire()?)?;
                        if reply["dispatched"] != true {
                            return Err("dispatch_outcome_unknown".into());
                        }
                        Ok(())
                    },
                )?;
                return Ok(json!({"dispatched":true}));
            }
            // Touch cancellation must also work upon focus loss.
            Input {
                arguments:
                    Arguments::Touch {
                        phase: TouchPhase::Cancel,
                        ..
                    },
                ..
            } => {}
            Input { .. }
            | PlaybookSave { .. }
            | PlaybookStart { .. }
            | PlaybookAdvance { .. }
            | Takeover { .. }
            | Intercept(_)
            | Apps { .. }
            | Devices {}
            | Open { .. }
            | Checkup(_)
            | PairQr {}
            | PairCode { .. }
            | PairConnect { .. }
            | OpenApp { .. }
            | Resume { .. }
            | Decide { .. }
            | ApprovalMode { .. }
                if !demo =>
            {
                foreground()?
            }
            _ => {}
        }
        let prompt = match &request {
            Decide { device, id, allow } => {
                // Denial cannot dispatch. The gate checks the one-shot ID and
                // expiry directly, without waiting for a fresh device read.
                if *allow {
                    let state = self
                        .windows
                        .visible(window.label(), self.daemon.post(&json!({"op":"status"}))?)?;
                    projection::verify_review(&state, device, id, true)?;
                    let review = state["pending"]
                        .as_array()
                        .and_then(|rows| {
                            rows.iter()
                                .find(|r| r["id"] == *id && r["device"] == *device)
                        })
                        .ok_or("expired_review")?;
                    if !state["panes"].as_array().is_some_and(|rows| {
                        rows.iter()
                            .any(|p| p["device"] == *device && p["virtual"] == review["virtual"])
                    }) {
                        return Err("display_unavailable".into());
                    }
                }
                None
            }
            PlaybookStart { device, isolated, .. } if !demo => Some((
                "授权本次剧本",
                format!("仅限 {device} 的{}。请核对已预览的应用和参数。每一步需手动推进，F8 会冻结新派发并作废旧租约。", if *isolated {"独立屏"} else {"主屏"}),
                "授权运行",
            )),
            PairQr {} if !demo => Some((
                "创建配对二维码",
                "请确认电脑与手机位于同一可信局域网。单次二维码仅供本机配对，请勿分享。".to_owned(),
                "生成二维码",
            )),
            PairCode {
                address, connect, ..
            } if !demo => {
                let suffix = connect
                    .as_ref()
                    .map(|c| format!("\n随后连接 {c}"))
                    .unwrap_or_default();
                Some((
                    "无线配对",
                    format!("请在手机上核对配对地址 {address}。{suffix}"),
                    "确认配对",
                ))
            }
            PairConnect { address } if !demo => Some((
                "无线连接",
                format!("将连接已配对的无线调试设备 {address}。"),
                "连接设备",
            )),
            _ => None,
        };
        let _exclusive = if let Some((title, text, action)) = prompt {
            let lock = self.dialog.try_lock().map_err(|_| "client_busy")?;
            ask(window, title, &text, action)?;
            Some(lock)
        } else {
            None
        };
        let label = if matches!(request, OpenApp { .. }) {
            Some(format!("app-{}", nonce()?))
        } else {
            None
        };
        let reply = self.daemon.post(&request.wire()?).inspect_err(|e| {
            if let Input { device, .. } = &request {
                if e == "auto_takeover" {
                    self.notify_peers(window, device, None);
                }
            }
        })?;
        let result = projection::public(&request, &reply, self.daemon.port)?;
        match &request {
            Takeover { device } | Resume { device, .. } => {
                self.notify_peers(window, device, Some(&result))
            }
            Intercept(binding) => self.notify_peers(window, &binding.device, Some(&result)),
            Decide { device, .. } => self.notify_peers(window, device, None),
            Open { .. } => {
                let pane = Pane::read(&result)?;
                if let Err(reason) = self.windows.open(pane.clone()) {
                    let _ = self.daemon.post(&json!({"op":"close","pane":pane.pane}));
                    return Err(reason);
                }
            }
            Close { pane } if result["closed"] == true => self.windows.close(pane)?,
            OpenApp {
                device, package, ..
            } => {
                let pane = Pane::read(&result)?;
                let label = label.ok_or("bad_window")?;
                let created = (|| {
                    self.trusted(window)?;
                    let child = self.windows.attach(&label, pane.clone(), device, package)?;
                    crate::show_child(window, &label, &child)
                })();
                if let Err(reason) = created {
                    self.windows.detach(&label);
                    // An application window owns only its own isolated pane.
                    // Neither dispatch nor fallback is sent to the parent display.
                    let _ = self.daemon.post(&json!({"op":"close","pane":pane.pane}));
                    return Err(reason);
                }
            }
            _ => {}
        }
        Ok(result)
    }
}

#[tauri::command]
pub async fn desktop(
    window: WebviewWindow,
    state: State<'_, Arc<Host>>,
    request: Value,
) -> HostResult<Value> {
    let host = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let request = Request::parse(request, host.daemon.demo)?;
        host.execute(&window, request)
    })
    .await
    .map_err(|_| "host_unavailable")?
}

fn finish_renderer(frame: &WebviewWindow) {
    let (tx, rx) = std::sync::mpsc::channel();
    let _ = frame.eval_with_callback(
        "window.dispatchEvent(new Event('naiwa-close'))",
        move |_| {
            let _ = tx.send(());
        },
    );
    let _ = rx.recv_timeout(Duration::from_millis(300));
}

pub fn child_closed(window: &WebviewWindow, destroyed: bool) {
    let host = window.state::<Arc<Host>>().inner().clone();
    let Some(owner) = host.windows.begin_close(window.label()) else {
        return;
    };
    let frame = window.clone();
    std::thread::spawn(move || {
        if !destroyed {
            finish_renderer(&frame);
            let _ = frame.hide();
        }
        let _ = host
            .daemon
            .post(&json!({"op":"close","pane":owner.pane.pane}));
        host.windows.detach(frame.label());
        if !destroyed {
            let _ = frame.destroy();
        }
    });
}

// Explicit tray Quit is final, even with a hidden window, a pending local
// confirmation or live Agent work. No renderer action is required to exit.
pub fn quit(window: &WebviewWindow) {
    let host = window.state::<Arc<Host>>().inner().clone();
    if host.closed.swap(true, Ordering::AcqRel) {
        return;
    }
    host.confirmation.cancel();
    let frame = window.clone();
    std::thread::spawn(move || {
        // Let the renderer close its decoder and zero the canvas before releasing the window.
        // Bound shutdown even when the renderer has already disappeared.
        for (label, child) in frame.app_handle().webview_windows() {
            if label != "main" && host.windows.detach(&label).is_some() {
                finish_renderer(&child);
                let _ = child.hide();
                let _ = child.destroy();
            }
        }
        finish_renderer(&frame);
        #[cfg(all(test, windows, feature = "webview-test"))]
        crate::smoke::verify_shutdown(&frame);
        let _ = frame.hide();
        host.stop();
        let _ = frame.destroy();
        frame.app_handle().exit(0);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn wireless(route: &str) -> (Registry, Request, Value) {
        let registry = Registry::default();
        let pane = json!({"pane":"owned","device":"demo-1","virtual":false});
        registry.open(Pane::read(&pane).unwrap()).unwrap();
        let request = Request::parse(
            json!({
                "op":"stop_wireless","device":"demo-1","virtual":false,"pane":"owned","route":route,
                "confirmed":true,"stream":"mirror","epoch":3,"generation":5
            }),
            false,
        )
        .unwrap();
        let status = json!({
            "panes":[pane],
            "surfaces":[{"device":"demo-1","virtual":false,"route":route,"epoch":3,
                "online":true,"busy":false,"human":false,
                "video":{"stream":"mirror","generation":5,"frame":8,"subscribers":1,"age_ms":25}}]
        });
        (registry, request, status)
    }

    #[test]
    fn stop_wireless_never_dispatches_against_a_changed_surface_or_unrendered_frame() {
        let (registry, request, status) = wireless("secure");
        let Request::StopWireless(stop) = &request else {
            unreachable!()
        };
        for (field, invalid) in [
            ("/panes/0/pane", json!("new")),
            ("/panes/0/virtual", json!(true)),
            ("/surfaces/0/device", json!("demo-2")),
            ("/surfaces/0/virtual", json!(true)),
            ("/surfaces/0/route", json!("wifi")),
            ("/surfaces/0/online", json!(false)),
            ("/surfaces/0/busy", json!(true)),
            ("/surfaces/0/epoch", json!(4)),
            ("/surfaces/0/video/stream", json!("replacement")),
            ("/surfaces/0/video/generation", json!(6)),
            ("/surfaces/0/video/frame", json!(0)),
            ("/surfaces/0/video/subscribers", json!(0)),
            ("/surfaces/0/video/age_ms", Value::Null),
        ] {
            let mut changed = status.clone();
            *changed.pointer_mut(field).unwrap() = invalid;
            assert!(stop_wireless(
                &registry,
                stop,
                || Ok(changed.clone()),
                || panic!("dispatched {field}")
            )
            .is_err());
            assert!(registry.authorize("main", &request).is_ok());
        }
    }

    #[test]
    fn stop_wireless_only_explicit_closure_releases_the_pane() {
        for stopping in [false, true] {
            let (registry, request, status) = wireless(if stopping { "secure" } else { "wifi" });
            let Request::StopWireless(stop) = &request else {
                unreachable!()
            };
            for error in [
                "wireless_stop_denied",
                "wireless_in_use",
                "transfer_busy",
                "display_changed",
            ] {
                assert_eq!(
                    stop_wireless(&registry, stop, || Ok(status.clone()), || Err(error.into()))
                        .unwrap_err(),
                    error
                );
                assert!(registry.authorize("main", &request).is_ok());
            }
            let receipt = json!({"closed":true,"stopping":stopping,"private":"hidden"});
            let result = stop_wireless(
                &registry,
                stop,
                || Ok(status.clone()),
                || projection::public(&request, &receipt, 0),
            )
            .unwrap();
            assert_eq!(result, json!({"closed":true,"stopping":stopping}));
            assert!(registry.authorize("main", &request).is_err());
        }
    }

    #[test]
    fn stop_wireless_lost_or_malformed_receipt_only_allows_read_only_reconciliation() {
        for missing in [false, true] {
            let (registry, request, status) = wireless("wifi");
            let Request::StopWireless(stop) = &request else {
                unreachable!()
            };
            let mut reads = 0;
            let mut sends = 0;
            let result = stop_wireless(
                &registry,
                stop,
                || {
                    reads += 1;
                    if reads == 1 || !missing {
                        Ok(status.clone())
                    } else {
                        Ok(json!({"panes":[],"surfaces":[]}))
                    }
                },
                || {
                    sends += 1;
                    if missing {
                        Err("dispatch_outcome_unknown".into())
                    } else {
                        projection::public(&request, &json!({"closed":true,"stopping":"yes"}), 0)
                    }
                },
            );
            assert_eq!((sends, reads), (1, 2));
            if missing {
                assert_eq!(result.unwrap(), json!({"closed":true,"stopping":false}));
                assert!(registry.visible("main", status).unwrap()["panes"]
                    .as_array()
                    .unwrap()
                    .is_empty());
            } else {
                assert_eq!(result.unwrap_err(), "dispatch_outcome_unknown");
                assert!(registry
                    .authorize(
                        "main",
                        &Request::Close {
                            pane: stop.pane.clone()
                        }
                    )
                    .is_ok());
            }
            assert!(registry.authorize("main", &request).is_err());
        }
    }

    #[test]
    fn origin_and_document_are_both_required() {
        let good = if cfg!(windows) {
            "https://tauri.localhost/"
        } else {
            "tauri://localhost/"
        };
        assert!(trusted_url(&good.parse().unwrap()));
        for bad in [
            format!("{good}a"),
            format!("{good}?redirect"),
            format!("{good}#user"),
            "https://tauri.localhost:8765/".into(),
            "https://local.invalid/".into(),
            "about:srcdoc".into(),
        ] {
            assert!(!trusted_url(&bad.parse().unwrap()))
        }
    }
}
