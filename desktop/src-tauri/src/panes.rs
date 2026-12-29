// SPDX-License-Identifier: Apache-2.0
//! Native ownership is positive: a visible daemon surface or an Agent's lease
//! never authorizes a webview to receive video, send input or close that pane.
use crate::{
    commands::{Action, Arguments, Request, WindowAction},
    geometry::Layout,
    HostResult,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::{HashMap, HashSet},
    sync::{Arc, Mutex},
};

const BAD: &str = "bad_window";

#[derive(Clone, Deserialize, Serialize)]
pub struct Pane {
    pub pane: String,
    pub device: String,
    #[serde(rename = "virtual")]
    pub isolated: bool,
}

impl Pane {
    pub fn read(value: &Value) -> HostResult<Self> {
        let item: Self =
            serde_json::from_value(value.clone()).map_err(|_| "invalid_daemon_response")?;
        if [&item.pane, &item.device].into_iter().any(|s| {
            s.is_empty()
                || s.len() > 128
                || !s
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
        }) {
            return Err("invalid_daemon_response".into());
        }
        Ok(item)
    }

    fn matches(&self, device: &str, isolated: bool) -> bool {
        self.device == device && self.isolated == isolated
    }

    fn row(&self, row: &Value) -> bool {
        self.device == row["device"] && self.isolated == row["virtual"]
    }

    fn grants(&self, req: &Request) -> bool {
        use Request::*;
        match req {
            VideoTicket(t) => self.matches(&t.device, t.isolated),
            Input {
                device,
                isolated,
                arguments,
                ..
            } => {
                self.matches(device, *isolated)
                    && !matches!(arguments, Arguments::Touch {pane,..} if pane != &self.pane)
            }
            Copy(b) | Paste(b) | Intercept(b) | InstallCompanion(b) => {
                self.matches(&b.device, b.isolated)
            }
            PlaybookStart {
                device, isolated, ..
            }
            | PlaybookAdvance {
                device, isolated, ..
            }
            | Apps {
                device, isolated, ..
            }
            | OpenApp {
                device, isolated, ..
            }
            | FileList {
                device, isolated, ..
            }
            | FilePush {
                device, isolated, ..
            }
            | FileDrag {
                device, isolated, ..
            } => self.matches(device, *isolated),
            FilePull(f) | FileStage(f) => self.matches(&f.device, f.isolated),
            Close { pane } => pane == &self.pane,
            StopWireless(stop) => {
                self.pane == stop.pane && self.matches(&stop.device, stop.isolated)
            }
            _ => false,
        }
    }
}

pub struct Child {
    pub pane: Pane,
    package: String,
    pub layout: Mutex<Layout>,
    // A child only gets the one-shot IDs delivered for its exact pane.
    reviews: Mutex<HashSet<String>>,
}

impl Child {
    pub fn describe(&self) -> Value {
        let mut item = json!(self.pane);
        item["package"] = json!(self.package);
        item
    }

    fn allows(&self, request: &Request) -> bool {
        use Request::*;
        match request {
            Host {} | Status {} => true,
            Window { action, .. } => {
                !matches!(action, WindowAction::Studio | WindowAction::Compact)
            }
            Takeover { device } | Resume { device, .. } => self.pane.device == *device,
            Decide { device, id, .. } => {
                self.pane.device == *device && self.reviews.lock().is_ok_and(|ids| ids.contains(id))
            }
            Input {
                action: Action::Power | Action::Launch,
                ..
            } => false,
            Input { .. } | VideoTicket(_) | Copy(_) | Paste(_) | Intercept(_) => {
                self.pane.grants(request)
            }
            _ => false,
        }
    }

    fn filter(&self, snapshot: &mut Value) -> HostResult<()> {
        let pane = &self.pane;
        let retain = |snapshot: &mut Value,
                      key: &str,
                      predicate: &dyn Fn(&Value) -> bool|
         -> HostResult<()> {
            snapshot[key].as_array_mut().ok_or(BAD)?.retain(predicate);
            Ok(())
        };
        retain(snapshot, "panes", &|p| {
            pane.row(p) && p["pane"] == pane.pane
        })?;
        retain(snapshot, "surfaces", &|s| pane.row(s))?;
        retain(snapshot, "agents", &|a| a["device"] == pane.device)?;
        retain(snapshot, "handoffs", &|id| id == &pane.device)?;
        if snapshot.get("handoff_controls").is_some() {
            retain(snapshot, "handoff_controls", &|c| {
                c["device"] == pane.device
            })?;
        }
        let display = snapshot["surfaces"][0]["display"].as_u64();
        let attached = snapshot["panes"][0]["pane"] == pane.pane;
        retain(snapshot, "pending", &|p| {
            attached && pane.row(p) && display.is_some_and(|d| d > 0 && p["display"] == d)
        })?;
        *self.reviews.lock().map_err(|_| BAD)? = snapshot["pending"]
            .as_array()
            .ok_or(BAD)?
            .iter()
            .filter_map(|p| p["id"].as_str().map(String::from))
            .collect();
        snapshot["tasks"] = json!([]);
        Ok(())
    }
}

#[derive(Default)]
struct Active {
    main: HashMap<String, Pane>,
    // A lost receipt can mean the daemon is still releasing this pane. Only
    // a later inventory or an explicit local close may retire the reservation.
    unconfirmed: HashSet<String>,
    children: HashMap<String, Arc<Child>>,
    // Invalidate IPC as soon as close is requested. Keep the reservation
    // until the renderer has stopped and the daemon has released its pane.
    releasing: HashSet<String>,
}

impl Active {
    fn virtual_taken(&self, device: &str) -> bool {
        self.children
            .values()
            .map(|c| &c.pane)
            .chain(self.main.values())
            .any(|p| p.isolated && (device.is_empty() || p.device == device))
    }

    fn child(&self, label: &str) -> Option<&Arc<Child>> {
        self.children
            .get(label)
            .filter(|_| !self.releasing.contains(label))
    }
}

#[derive(Default)]
pub struct Registry {
    active: Mutex<Active>,
    // Serialize only creation/release. Never hold the active map's lock over
    // a daemon round trip or a WebView2 event.
    pub changing: Mutex<()>,
}

impl Registry {
    pub fn known(&self, label: &str) -> bool {
        label == "main"
            || self
                .active
                .lock()
                .is_ok_and(|state| state.child(label).is_some())
    }

    pub fn authorize(&self, label: &str, req: &Request) -> HostResult<Option<Arc<Child>>> {
        use Request::*;
        let state = self.active.lock().map_err(|_| BAD)?;
        if label != "main" {
            let owner = state.child(label).ok_or(BAD)?;
            return if owner.allows(req) {
                Ok(Some(owner.clone()))
            } else {
                Err(BAD.into())
            };
        }
        match req {
            Open { options } if options.isolated && state.virtual_taken(&options.device) => {
                return Err("virtual_display_busy".into())
            }
            OpenApp { device, .. } if state.virtual_taken(device) => {
                return Err("virtual_display_busy".into())
            }
            Close { .. }
            | StopWireless(_)
            | PlaybookStart { .. }
            | PlaybookAdvance { .. }
            | InstallCompanion(_)
            | VideoTicket(_)
            | Intercept(_)
            | Input { .. }
            | Copy(_)
            | Paste(_)
            | Apps { .. }
            | OpenApp { .. }
            | FileList { .. }
            | FilePush { .. }
            | FilePull(_)
            | FileStage(_)
            | FileDrag { .. }
                if !state.main.values().any(|p| p.grants(req)) =>
            {
                return Err("display_unavailable".into())
            }
            StopWireless(stop) if state.unconfirmed.contains(&stop.pane) => {
                return Err("wireless_stop_unverified".into())
            }
            _ => {}
        }
        Ok(None)
    }

    pub fn open(&self, pane: Pane) -> HostResult<()> {
        let mut state = self.active.lock().map_err(|_| BAD)?;
        if pane.isolated && state.virtual_taken(&pane.device) {
            return Err("virtual_display_busy".into());
        }
        state.main.insert(pane.pane.clone(), pane);
        Ok(())
    }

    pub fn close(&self, id: &str) -> HostResult<()> {
        let mut state = self.active.lock().map_err(|_| BAD)?;
        state.main.remove(id);
        state.unconfirmed.remove(id);
        Ok(())
    }

    pub fn unconfirmed(&self, id: &str) -> HostResult<()> {
        let mut state = self.active.lock().map_err(|_| BAD)?;
        if state.main.contains_key(id) {
            state.unconfirmed.insert(id.to_owned());
        }
        Ok(())
    }

    pub fn refresh(
        &self,
        label: &str,
        read: impl FnOnce() -> HostResult<Value>,
    ) -> HostResult<Value> {
        // Capture candidates before the read. An older status reply racing a
        // new stop must never release that pane. Do not lock across the IPC.
        let mut missing = if label == "main" {
            self.active.lock().map_err(|_| BAD)?.unconfirmed.clone()
        } else {
            HashSet::new()
        };
        let snapshot = read()?;
        if !missing.is_empty() {
            for row in snapshot["panes"].as_array().ok_or(BAD)? {
                missing.remove(&Pane::read(row)?.pane);
            }
            let mut state = self.active.lock().map_err(|_| BAD)?;
            for id in missing {
                if state.unconfirmed.remove(&id) {
                    state.main.remove(&id);
                }
            }
        }
        self.visible(label, snapshot)
    }

    pub fn attach(
        &self,
        label: &str,
        pane: Pane,
        device: &str,
        package: &str,
    ) -> HostResult<Arc<Child>> {
        if !pane.matches(device, true) || label == "main" {
            return Err("virtual_display_unavailable".into());
        }
        let mut state = self.active.lock().map_err(|_| BAD)?;
        if state.children.contains_key(label)
            || state.virtual_taken(device)
            || state.main.contains_key(&pane.pane)
        {
            return Err("virtual_display_busy".into());
        }
        let child = Arc::new(Child {
            pane,
            package: package.to_owned(),
            layout: Mutex::default(),
            reviews: Mutex::default(),
        });
        state.children.insert(label.into(), child.clone());
        Ok(child)
    }

    pub fn begin_close(&self, label: &str) -> Option<Arc<Child>> {
        let mut state = self.active.lock().ok()?;
        let child = state.child(label)?.clone();
        state.releasing.insert(label.to_owned());
        Some(child)
    }

    pub fn detach(&self, label: &str) -> Option<Arc<Child>> {
        let mut state = self.active.lock().ok()?;
        state.releasing.remove(label);
        state.children.remove(label)
    }

    pub fn for_review(&self, status: &Value, device: &str, id: &str) -> HostResult<String> {
        let state = self.active.lock().map_err(|_| BAD)?;
        let review = status["pending"]
            .as_array()
            .ok_or(BAD)?
            .iter()
            .find(|p| {
                p["id"] == id
                    && p["device"] == device
                    && p["virtual"] == true
                    && p["expires_in"].as_f64().is_some_and(|t| t > 0.)
            })
            .ok_or("expired_review")?;
        for (label, child) in &state.children {
            if !state.releasing.contains(label)
                && child.pane.row(review)
                && status["panes"].as_array().is_some_and(|rows| {
                    rows.iter()
                        .any(|p| p["pane"] == child.pane.pane && child.pane.row(p))
                })
                && status["surfaces"].as_array().is_some_and(|rows| {
                    rows.iter().any(|s| {
                        child.pane.row(s)
                            && s["display"]
                                .as_u64()
                                .is_some_and(|d| d > 0 && review["display"] == d)
                    })
                })
            {
                return Ok(label.clone());
            }
        }
        Err("display_unavailable".into())
    }

    pub fn peer(&self, label: &str, device: &str) -> bool {
        label == "main"
            || self.active.lock().is_ok_and(|state| {
                state
                    .child(label)
                    .is_some_and(|child| child.pane.device == device)
            })
    }

    pub fn visible(&self, label: &str, mut status: Value) -> HostResult<Value> {
        let state = self.active.lock().map_err(|_| BAD)?;
        if label == "main" {
            status["panes"].as_array_mut().ok_or(BAD)?.retain(|row| {
                row["pane"]
                    .as_str()
                    .and_then(|id| state.main.get(id))
                    .is_some_and(|p| p.row(row))
            });
            for row in status["surfaces"].as_array_mut().ok_or(BAD)? {
                if state.children.values().any(|c| c.pane.row(row)) {
                    row["child"] = json!(true);
                }
            }
        } else {
            state.child(label).ok_or(BAD)?.filter(&mut status)?;
        }
        Ok(status)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::Target;

    fn pane(id: &str, isolated: bool) -> Pane {
        Pane {
            pane: id.into(),
            device: "demo-1".into(),
            isolated,
        }
    }

    fn video(isolated: bool) -> Request {
        Request::VideoTicket(Target {
            device: "demo-1".into(),
            isolated,
        })
    }

    #[test]
    fn companion_install_requires_main_window_ownership_and_never_runs_in_a_child() {
        let entries = Registry::default();
        let req = Request::parse(
            json!({"op":"install_companion","device":"demo-1","virtual":false,
            "stream":"current","generation":1,"epoch":2}),
            false,
        )
        .unwrap();
        assert!(entries.authorize("main", &req).is_err());
        entries.open(pane("one", false)).unwrap();
        entries
            .attach(
                "child",
                pane("two", true),
                "demo-1",
                "org.example.calculator",
            )
            .unwrap();
        assert!(entries.authorize("main", &req).is_ok());
        assert!(entries.authorize("child", &req).is_err());
        let reply = Request::ConfirmLocal {
            id: "a".repeat(64),
            allow: true,
        };
        assert!(entries.authorize("child", &reply).is_err());
    }

    #[test]
    fn stop_wireless_requires_the_exact_main_window_pane_even_for_virtual_screens() {
        let entries = Registry::default();
        entries.open(pane("one", false)).unwrap();
        entries
            .attach("app", pane("two", true), "demo-1", "org.example.calculator")
            .unwrap();
        let stop = |pane: &str, device: &str, isolated| {
            Request::parse(
                json!({
                    "op":"stop_wireless","pane":pane,"device":device,"virtual":isolated,
                    "stream":"active","generation":2,"epoch":3,"route":"wifi","confirmed":true
                }),
                false,
            )
            .unwrap()
        };
        let local = stop("one", "demo-1", false);
        assert!(entries.authorize("main", &local).is_ok());
        assert!(entries.authorize("app", &local).is_err());
        for command in [
            stop("two", "demo-1", true),
            stop("two", "demo-1", false),
            stop("one", "demo-1", true),
            stop("one", "demo-2", false),
        ] {
            assert!(entries.authorize("main", &command).is_err());
            assert!(entries.authorize("app", &command).is_err());
        }
        entries.detach("app");
        entries.open(pane("three", true)).unwrap();
        let isolated = stop("three", "demo-1", true);
        assert!(entries.authorize("main", &isolated).is_ok());
        let empty = json!({"panes":[],"surfaces":[]});
        entries
            .refresh("main", || {
                entries.unconfirmed("three")?;
                Ok(empty.clone())
            })
            .unwrap(); // a status sent before the lost reply cannot retire the pane
        assert!(entries.authorize("main", &video(true)).is_ok());
        assert!(entries.authorize("main", &isolated).is_err());
        assert!(entries.open(pane("replacement", true)).is_err());
        entries.refresh("main", || Ok(empty)).unwrap();
        assert!(entries.authorize("main", &video(true)).is_err());
        entries.open(pane("replacement", true)).unwrap();
        assert!(entries.authorize("main", &local).is_ok());
    }

    #[test]
    fn child_only_controls_its_own_virtual_screen() {
        let entries = Registry::default();
        assert!(entries.authorize("main", &video(false)).is_err());
        entries.open(pane("one", false)).unwrap();
        assert!(entries
            .attach(
                "app",
                pane("two", false),
                "demo-1",
                "org.example.calculator"
            )
            .is_err());
        entries
            .attach("app", pane("two", true), "demo-1", "org.example.calculator")
            .unwrap();
        assert!(entries.authorize("main", &video(false)).is_ok());
        assert!(entries.authorize("main", &video(true)).is_err());
        assert!(entries.authorize("app", &video(true)).is_ok());
        assert!(entries.authorize("app", &video(false)).is_err());
        assert!(entries
            .authorize(
                "app",
                &Request::Resume {
                    device: "demo-2".into(),
                    takeover_seq: 1,
                }
            )
            .is_err());
        assert!(entries
            .authorize(
                "app",
                &Request::Takeover {
                    device: "demo-1".into()
                }
            )
            .is_ok());
        assert!(entries
            .authorize("main", &Request::Close { pane: "two".into() })
            .is_err());
        for raw in [
            json!({"op":"close","pane":"one"}),
            json!({"op":"window","action":"studio"}),
            json!({"op":"approval_mode","mode":"strict"}),
            json!({"op":"config_apply","id":"hidden"}),
            json!({"op":"rehearse","scenario":"team"}),
            json!({"op":"decide","device":"demo-1","id":"test","allow":true}),
            json!({"op":"devices"}),
            json!({"op":"input","device":"demo-1","virtual":true,"epoch":1,"stream":"s","generation":1,
                "action":"touch","arguments":{"width":1,"height":1,"x":0,"y":0,"id":"01234567","phase":"up","pane":"one"}}),
        ] {
            assert!(entries
                .authorize("app", &Request::parse(raw, true).unwrap())
                .is_err());
        }
        assert_eq!(entries.detach("app").unwrap().pane.pane, "two");
        assert!(entries.detach("app").is_none());
        assert!(entries.authorize("app", &video(true)).is_err());
        assert!(entries.authorize("main", &video(false)).is_ok());
    }

    #[test]
    fn reveal_switch_and_repeated_launch_cannot_subscribe_to_a_child() {
        let entries = Registry::default();
        entries.open(pane("one", false)).unwrap();
        entries
            .attach("app", pane("two", true), "demo-1", "org.example.calculator")
            .unwrap();
        let reveal = |device: &str| {
            Request::parse(json!({"op":"open","options":{
            "device":device,"virtual":true,"route":"usb","codec":"h264","profile":"quick","fps":60
        }}), true).unwrap()
        };
        let launch = Request::parse(
            json!({"op":"open_app","device":"demo-1","virtual":false,
            "stream":"screen","epoch":1,"generation":3,"package":"org.example.reader"}),
            true,
        )
        .unwrap();
        for closing in [false, true] {
            if closing {
                assert_eq!(entries.begin_close("app").unwrap().pane.pane, "two");
                assert!(entries.begin_close("app").is_none());
                assert!(!entries.known("app"));
                assert!(entries.authorize("app", &video(true)).is_err());
            }
            for request in [&reveal("demo-1"), &reveal(""), &launch] {
                assert!(
                    matches!(entries.authorize("main", request), Err(e) if e=="virtual_display_busy")
                );
            }
            assert!(entries.authorize("main", &reveal("demo-2")).is_ok());
            assert!(entries.authorize("main", &video(false)).is_ok());
            assert!(entries.authorize("main", &video(true)).is_err());
            assert_eq!(
                entries.open(pane("duplicate", true)).unwrap_err(),
                "virtual_display_busy"
            );
        }
        entries.detach("app");
        assert!(entries.authorize("main", &reveal("demo-1")).is_ok());
        assert!(entries.authorize("main", &launch).is_ok());
        entries.open(pane("three", true)).unwrap();
        assert!(entries.authorize("main", &video(true)).is_ok());
        assert!(matches!(entries.authorize("main", &launch), Err(e) if e=="virtual_display_busy"));
        entries.close("three").unwrap();
        assert!(entries.authorize("main", &video(false)).is_ok());
        assert!(entries.authorize("main", &video(true)).is_err());
    }

    #[test]
    fn review_belongs_to_real_child_display_and_only_for_the_current_request() {
        let r = Registry::default();
        r.open(pane("one", false)).unwrap();
        r.attach(
            "calc",
            pane("two", true),
            "demo-1",
            "org.example.calculator",
        )
        .unwrap();
        let mut state = json!({
            "panes":[pane("one",false),pane("two",true)],
            "surfaces":[{"device":"demo-1","virtual":false,"display":0},{"device":"demo-1","virtual":true,"display":5}],
            "pending":[{"device":"demo-1","virtual":true,"display":5,"id":"mine","expires_in":8},
                       {"device":"demo-1","virtual":true,"display":6,"id":"stale","expires_in":4},
                       {"device":"demo-1","virtual":false,"display":0,"id":"other","expires_in":5}],
            "handoffs":[],"agents":[],"tasks":[]
        });
        let decide = |id: &str, allow| {
            Request::parse(
                json!({"op":"decide","device":"demo-1","id":id,"allow":allow}),
                true,
            )
            .unwrap()
        };
        assert!(r.authorize("calc", &decide("mine", true)).is_err());
        assert_eq!(
            r.visible("calc", state.clone()).unwrap()["pending"],
            json!([state["pending"][0]])
        );
        for allow in [false, true] {
            assert!(r.authorize("calc", &decide("mine", allow)).is_ok());
            assert!(r.authorize("calc", &decide("other", allow)).is_err());
            assert!(r.authorize("calc", &decide("stale", allow)).is_err());
        }
        assert_eq!(r.for_review(&state, "demo-1", "mine").unwrap(), "calc");
        assert!(r.for_review(&state, "demo-1", "stale").is_err());
        assert!(r.for_review(&state, "demo-1", "other").is_err());
        assert!(r.for_review(&state, "demo-2", "mine").is_err());
        let focus = Request::parse(
            json!({"op":"show_review","device":"demo-1","id":"mine"}),
            true,
        )
        .unwrap();
        assert!(focus.wire().is_err() && r.authorize("calc", &focus).is_err());
        r.begin_close("calc").unwrap();
        assert!(r.for_review(&state, "demo-1", "mine").is_err());
        r.detach("calc");
        r.attach("new", pane("two", true), "demo-1", "org.example.calculator")
            .unwrap();
        r.visible("new", state.clone()).unwrap();
        state["pending"] = json!([]);
        r.visible("new", state).unwrap();
        assert!(r.authorize("new", &decide("mine", false)).is_err());
    }

    #[test]
    fn status_never_leaks_other_window_handles_or_tasks() {
        let entries = Registry::default();
        entries.open(pane("one", false)).unwrap();
        entries
            .attach("app", pane("two", true), "demo-1", "org.example.calculator")
            .unwrap();
        let state = json!({
            "panes":[pane("one",false),pane("two",true)],
            "surfaces":[{"device":"demo-1","virtual":false,"stream":"hidden"},{"device":"demo-1","virtual":true}],
            "agents":[{"device":"demo-1","phase":"working"},{"device":"demo-2","task":"hidden"}],
            "pending":[{"device":"demo-1","target":"hidden"}],
            "handoff_controls":[{"device":"hidden","takeover_seq":1},{"device":"demo-1","takeover_seq":2}],
            "handoffs":["demo-1","hidden"],"tasks":[{"task":"hidden"}]});
        let main = entries.visible("main", state.clone()).unwrap();
        assert_eq!(main["panes"], json!([pane("one", false)]));
        assert!(main["surfaces"][0].get("child").is_none());
        assert_eq!(main["surfaces"][1]["child"], true);
        let child = entries.visible("app", state).unwrap();
        assert_eq!(
            child["handoff_controls"],
            json!([{"device":"demo-1","takeover_seq":2}])
        );
        assert!(!child.to_string().contains("hidden"));
        assert_eq!(child["panes"], json!([pane("two", true)]));
        assert!(child["surfaces"][0].get("child").is_none());
    }
}
