// SPDX-License-Identifier: Apache-2.0
//! Complete, closed IPC vocabulary. Deserialize before deciding whether a prompt is needed.
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::HostResult;

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum WindowAction {
    Drag,
    Minimize,
    Close,
    Pin,
    Studio,
    Compact,
    Painted,
    ZoomIn,
    ZoomOut,
    ZoomReset,
    DockLeft,
    DockRight,
    Aspect,
    Resize,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum StudioTheme {
    Obsidian,
    Clay,
    Crystal,
    Parchment,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Edge {
    N,
    S,
    E,
    W,
    Ne,
    Nw,
    Se,
    Sw,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Scenario {
    Team,
    Review,
    Handoff,
    Stop,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum Client {
    Codex,
    ClaudeCode,
    ClaudeDesktop,
    MuseCode,
    Cursor,
    Dsh,
    Agy,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ServiceName {
    NaiwaPhone,
    NovaPhone,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum PolicyMode {
    PaymentsOnly,
    Strict,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Brand {
    Generic,
    Pixel,
    Samsung,
    Xiaomi,
    Oplus,
    Vivo,
    Honor,
    Huawei,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Route {
    Auto,
    Usb,
    Wifi,
    Secure,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Profile {
    Lite,
    Quick,
    Balanced,
    Detail,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Codec {
    H264,
    H265,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Options {
    pub device: String,
    #[serde(rename = "virtual")]
    pub isolated: bool,
    pub route: Route,
    pub profile: Profile,
    pub codec: Codec,
    pub fps: u8,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Target {
    pub device: String,
    #[serde(rename = "virtual")]
    pub isolated: bool,
}

#[derive(Deserialize, Serialize, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Bound {
    pub device: String,
    #[serde(rename = "virtual")]
    pub isolated: bool,
    pub epoch: u64,
    pub stream: String,
    pub generation: u32,
}

impl Bound {
    pub fn valid(&self) -> bool {
        valid_word(&self.device, 96) && valid_word(&self.stream, 128) && self.generation > 0
    }

    pub fn live(&self, status: &Value) -> bool {
        status["surfaces"].as_array().is_some_and(|rows| {
            rows.iter().any(|row| {
                row["device"] == self.device
                    && row["virtual"] == self.isolated
                    && row["online"] == true
                    && (row["human"] == true || row["busy"] == false)
                    && row["epoch"] == self.epoch
                    && row["video"]["stream"] == self.stream
                    && row["video"]["generation"] == self.generation
            })
        }) && status["panes"].as_array().is_some_and(|rows| {
            rows.iter()
                .any(|row| row["device"] == self.device && row["virtual"] == self.isolated)
        })
    }
}

/// A local confirmation applies to one owned pane and one live wireless route.
/// Keep the wire fields explicit so unknown keys are rejected before any I/O.
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct WirelessStop {
    pub pane: String,
    pub device: String,
    #[serde(rename = "virtual")]
    pub isolated: bool,
    stream: String,
    generation: u32,
    epoch: u64,
    route: Route,
    confirmed: bool,
}

impl WirelessStop {
    fn valid(&self) -> bool {
        self.confirmed
            && matches!(self.route, Route::Wifi | Route::Secure)
            && valid_word(&self.pane, 128)
            && valid_word(&self.device, 96)
            && valid_word(&self.stream, 128)
            && self.generation > 0
    }

    pub fn verify(&self, status: &Value) -> HostResult<()> {
        let route = match self.route {
            Route::Wifi => "wifi",
            Route::Secure => "secure",
            _ => return Err("invalid_arguments".into()),
        };
        let target = |row: &Value| row["device"] == self.device && row["virtual"] == self.isolated;
        if !status["panes"]
            .as_array()
            .is_some_and(|rows| rows.iter().any(|p| p["pane"] == self.pane && target(p)))
        {
            return Err("display_unavailable".into());
        }
        let row = status["surfaces"]
            .as_array()
            .and_then(|rows| rows.iter().find(|s| target(s)))
            .ok_or("display_unavailable")?;
        let video = &row["video"];
        if row["online"] != true
            || row["route"] != route
            || row["epoch"] != self.epoch
            || video["stream"] != self.stream
            || video["generation"] != self.generation
            || video["subscribers"].as_u64().unwrap_or_default() == 0
            || video["frame"].as_u64().unwrap_or_default() == 0
            || !video["age_ms"].is_u64()
        {
            return Err("display_changed".into());
        }
        if row["human"] != true && row["busy"] != false {
            return Err("wireless_in_use".into());
        }
        Ok(())
    }
}

// An Android source can be one authorized legacy document, or one *name* within
// an approved directory. No request ever accepts a path on the PC.
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct FileSource {
    pub device: String,
    #[serde(rename = "virtual")]
    pub isolated: bool,
    pub epoch: u64,
    pub stream: String,
    pub generation: u32,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub directory: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
}

impl FileSource {
    pub fn bound(&self) -> Bound {
        Bound {
            device: self.device.clone(),
            isolated: self.isolated,
            epoch: self.epoch,
            stream: self.stream.clone(),
            generation: self.generation,
        }
    }

    fn valid(&self) -> bool {
        self.bound().valid()
            && match (&self.directory, &self.name) {
                (None, None) => true,
                (Some(dir), Some(name)) => valid_directory(dir) && portable_name(name),
                _ => false,
            }
    }
}

// Reject path syntax before native pickers or staging. The daemon separately
// requires a canonical Unicode form and checks the live directory on the peer.
pub fn portable_name(name: &str) -> bool {
    if name.is_empty() || name.len() > 180 || name.trim() != name
        || name.starts_with('.') || name.ends_with('.')
        || name.chars().any(|c| c.is_control() || "\\/:*?\"<>|".contains(c)
            || matches!(c, '\u{200B}'..='\u{200F}' | '\u{2028}'..='\u{202E}' | '\u{2060}'..='\u{206F}' | '\u{FEFF}'))
    {
        return false;
    }
    let stem = name
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end()
        .to_ascii_lowercase();
    !matches!(stem.as_str(), "con" | "aux" | "prn" | "nul")
        && !matches!(
            stem.as_bytes(),
            [b'c', b'o', b'm', b'1'..=b'9'] | [b'l', b'p', b't', b'1'..=b'9']
        )
}

fn valid_directory(directory: &str) -> bool {
    let Some(rest) = directory.strip_prefix("/sdcard/") else {
        return false;
    };
    let mut parts = rest.split('/');
    directory.len() <= 1024
        && matches!(
            parts.next(),
            Some("Download" | "Pictures" | "Documents" | "DCIM")
        )
        && parts
            .enumerate()
            .all(|(i, part)| i < 16 && portable_name(part) && !part.eq_ignore_ascii_case("Android"))
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Action {
    Key,
    Text,
    Swipe,
    Tap,
    Launch,
    Power,
    Shortcut,
    Touch,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TouchPhase {
    Down,
    Move,
    Up,
    Cancel,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    Insert,
    Replace,
    Clear,
}

#[derive(Deserialize, Serialize)]
#[serde(untagged, deny_unknown_fields)]
pub enum Arguments {
    Named {
        name: String,
    },
    Text {
        text: String,
        mode: Mode,
    },
    Tap {
        width: u16,
        height: u16,
        x: u16,
        y: u16,
        ms: u16,
    },
    Swipe {
        width: u16,
        height: u16,
        x: u16,
        y: u16,
        x2: u16,
        y2: u16,
        ms: u16,
    },
    Touch {
        phase: TouchPhase,
        pane: String,
        id: String,
        width: u16,
        height: u16,
        x: u16,
        y: u16,
        #[serde(skip_serializing_if = "Option::is_none")]
        x2: Option<u16>,
        #[serde(skip_serializing_if = "Option::is_none")]
        y2: Option<u16>,
    },
    Launch {
        package: String,
    },
    Power {
        on: bool,
    },
}

fn ok_point(w: u16, h: u16, x: u16, y: u16, ms: u16) -> bool {
    x < w && y < h && w <= 16384 && h <= 16384 && (10..=5000).contains(&ms)
}

fn valid_word(word: &str, max: usize) -> bool {
    !word.is_empty()
        && word.len() <= max
        && word
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"-_.".contains(&c))
}

fn touch_id(id: &str) -> bool {
    valid_word(id, 64) && id.len() >= 8 && !id.contains('.')
}

fn valid_address(address: &str) -> bool {
    address.len() <= 80
        && address
            .parse::<std::net::SocketAddr>()
            .is_ok_and(|a| a.port() > 0)
}

impl Arguments {
    fn matches(&self, action: Action) -> bool {
        match (self, action) {
            (Self::Named { name }, Action::Key) => matches!(
                name.as_str(),
                "back"
                    | "home"
                    | "recent"
                    | "enter"
                    | "delete"
                    | "tab"
                    | "up"
                    | "down"
                    | "left"
                    | "right"
                    | "space"
                    | "escape"
            ),
            (Self::Named { name }, Action::Shortcut) => {
                matches!(name.as_str(), "select_all" | "newline")
            }
            (Self::Text { text, mode }, Action::Text) => {
                !text.contains('\0')
                    && text.chars().count() <= 4096
                    && (text.is_empty() == matches!(mode, Mode::Clear))
            }
            (
                Self::Tap {
                    width,
                    height,
                    x,
                    y,
                    ms,
                },
                Action::Tap,
            ) => ok_point(*width, *height, *x, *y, *ms),
            (
                Self::Swipe {
                    width,
                    height,
                    x,
                    y,
                    x2,
                    y2,
                    ms,
                },
                Action::Swipe,
            ) => ok_point(*width, *height, *x, *y, *ms) && x2 < width && y2 < height,
            (
                Self::Touch {
                    phase,
                    pane,
                    id,
                    width,
                    height,
                    x,
                    y,
                    x2,
                    y2,
                },
                Action::Touch,
            ) => {
                valid_word(pane, 128)
                    && touch_id(id)
                    && ok_point(*width, *height, *x, *y, 35)
                    && match (phase, x2, y2) {
                        (_, None, None) => true,
                        (TouchPhase::Down, Some(a), Some(b)) => {
                            a < width && b < height && (a, b) != (x, y)
                        }
                        _ => false,
                    }
            }
            (Self::Launch { package }, Action::Launch) => valid_word(package, 255),
            (Self::Power { .. }, Action::Power) => true,
            _ => false,
        }
    }
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Request {
    Host {},
    ConfirmLocal {
        id: String,
        allow: bool,
    },
    Window {
        action: WindowAction,
        edge: Option<Edge>,
        aspect: Option<f64>,
        theme: Option<StudioTheme>,
    },
    Status {},
    Devices {},
    Open {
        options: Options,
    },
    OpenApp {
        device: String,
        #[serde(rename = "virtual")]
        isolated: bool,
        epoch: u64,
        stream: String,
        generation: u32,
        package: String,
    },
    Close {
        pane: String,
    },
    StopWireless(WirelessStop),
    InstallCompanion(Bound),
    VideoTicket(Target),
    Takeover {
        device: String,
    },
    Intercept(Bound),
    Resume {
        device: String,
        takeover_seq: u64,
    },
    Decide {
        device: String,
        id: String,
        allow: bool,
    },
    ShowReview {
        device: String,
        id: String,
    },
    ApprovalMode {
        mode: PolicyMode,
    },
    Input {
        device: String,
        #[serde(rename = "virtual")]
        isolated: bool,
        epoch: u64,
        stream: String,
        generation: u32,
        action: Action,
        arguments: Arguments,
        #[serde(skip_serializing_if = "Option::is_none")]
        after_touch: Option<String>,
    },
    Copy(Bound),
    Paste(Bound),
    FileList {
        device: String,
        #[serde(rename = "virtual")]
        isolated: bool,
        epoch: u64,
        stream: String,
        generation: u32,
        directory: String,
    },
    FilePush {
        device: String,
        #[serde(rename = "virtual")]
        isolated: bool,
        epoch: u64,
        stream: String,
        generation: u32,
        #[serde(skip_serializing_if = "Option::is_none")]
        directory: Option<String>,
        #[serde(skip_serializing)]
        id: Option<String>,
    },
    FilePull(FileSource),
    FileStage(FileSource),
    FileDrag {
        device: String,
        #[serde(rename = "virtual")]
        isolated: bool,
        epoch: u64,
        stream: String,
        generation: u32,
        id: String,
    },
    Apps {
        device: String,
        #[serde(rename = "virtual")]
        isolated: bool,
        query: String,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        refresh: bool,
    },
    Report {
        task: String,
    },
    GifSave {
        data: String,
    },
    Checkup(Target),
    Guide {
        brand: Brand,
        #[serde(skip_serializing_if = "Option::is_none")]
        api: Option<u16>,
    },
    PairQr {},
    PairCode {
        address: String,
        code: String,
        #[serde(skip_serializing_if = "Option::is_none")]
        connect: Option<String>,
    },
    PairConnect {
        address: String,
    },
    PairStatus {
        id: String,
    },
    PairCancel {
        id: String,
    },
    EnrollCompanion {
        request: crate::files::enrollment::Enrollment,
    },
    McpScan {},
    McpVerify {
        client: Client,
    },
    McpPreview {
        client: Client,
    },
    McpWrite {
        id: String,
        confirm: bool,
    },
    McpUndo {
        backup: String,
        confirm: bool,
    },
    PlaybookList {},
    PlaybookImport {},
    PlaybookExport {
        id: String,
    },
    PlaybookSave {
        task: String,
    },
    PlaybookStatus {
        id: String,
    },
    PlaybookCancel {
        id: String,
    },
    PlaybookStart {
        id: String,
        device: String,
        #[serde(rename = "virtual")]
        isolated: bool,
        epoch: u64,
        stream: String,
        generation: u32,
        values: std::collections::BTreeMap<String, Value>,
        mappings: std::collections::BTreeMap<String, String>,
        confirm: bool,
    },
    PlaybookAdvance {
        id: String,
        device: String,
        #[serde(rename = "virtual")]
        isolated: bool,
        epoch: u64,
        stream: String,
        generation: u32,
        revision: u32,
        confirm: bool,
    },
    ConfigPreview {
        client: Client,
        name: ServiceName,
        source: bool,
        replace: bool,
        #[serde(skip_serializing)]
        pick: bool,
    },
    ConfigApply {
        id: String,
    },
    ConfigWrite {
        id: String,
        confirm: bool,
    },
    ConfigRollback {
        backup: String,
        confirm: bool,
    },
    Rehearse {
        scenario: Scenario,
        #[serde(skip_serializing_if = "Option::is_none")]
        device: Option<String>,
        #[serde(rename = "virtual", skip_serializing_if = "Option::is_none")]
        isolated: Option<bool>,
    },
}

impl Request {
    pub fn parse(request: Value, demo: bool) -> HostResult<Self> {
        if request
            .as_object()
            .is_some_and(|o| o.values().any(Value::is_null))
        {
            return Err("invalid_arguments".into());
        }
        let req: Self = serde_json::from_value(request).map_err(|_| "invalid_arguments")?;
        let ok = match &req {
            Self::Window {
                action,
                edge,
                aspect,
                theme,
            } => {
                (theme.is_none() || matches!(action, WindowAction::Studio))
                    && edge.is_some() == matches!(action, WindowAction::Resize)
                    && (!matches!(action, WindowAction::Aspect) || aspect.is_some())
                    && aspect.is_none_or(|a| a.is_finite() && (0.1..=10.).contains(&a))
            }
            Self::Open { options: o } => {
                (o.device.is_empty() || valid_word(&o.device, 96)) && matches!(o.fps, 60 | 90 | 120)
            }
            Self::OpenApp {
                device,
                isolated,
                stream,
                generation,
                package,
                ..
            } => {
                !isolated
                    && valid_word(device, 96)
                    && valid_word(stream, 128)
                    && *generation > 0
                    && package.len() <= 255
                    && package.contains('.')
                    && package.split('.').all(|word| {
                        !word.is_empty()
                            && word.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
                    })
            }
            Self::Checkup(t) | Self::VideoTicket(t) => valid_word(&t.device, 96),
            Self::Takeover { device } => valid_word(device, 96),
            Self::Resume {
                device,
                takeover_seq,
            } => valid_word(device, 96) && (1..=9_007_199_254_740_991).contains(takeover_seq),
            Self::Close { pane } => valid_word(pane, 128),
            Self::StopWireless(stop) => stop.valid(),
            Self::InstallCompanion(b) => !demo && !b.isolated && b.valid(),
            Self::Report { task } => valid_word(task, 128),
            Self::GifSave { data } => {
                !data.is_empty()
                    && data.len().is_multiple_of(4)
                    && data.len() <= crate::files::MAX_GIF.div_ceil(3) * 4
            }
            Self::Decide { device, id, .. } | Self::ShowReview { device, id } => {
                valid_word(device, 96) && valid_word(id, 128)
            }
            Self::Apps { device, query, .. } => {
                valid_word(device, 96)
                    && query.chars().count() <= 80
                    && !query.chars().any(|c| c.is_control() || c == '*')
            }
            Self::Input {
                device,
                stream,
                generation,
                arguments,
                action,
                after_touch,
                ..
            } => {
                valid_word(device, 96)
                    && valid_word(stream, 128)
                    && *generation > 0
                    && arguments.matches(*action)
                    && after_touch.as_deref().is_none_or(|id| {
                        touch_id(id)
                            && matches!(action, Action::Key | Action::Text | Action::Shortcut)
                    })
            }
            Self::FilePush {
                device,
                stream,
                generation,
                directory,
                id,
                ..
            } => {
                valid_word(device, 96)
                    && valid_word(stream, 128)
                    && *generation > 0
                    && directory.as_deref().is_none_or(valid_directory)
                    && id.as_deref().is_none_or(|s| valid_word(s, 128))
            }
            Self::FileList {
                device,
                stream,
                generation,
                directory,
                ..
            } => {
                valid_word(device, 96)
                    && valid_word(stream, 128)
                    && *generation > 0
                    && valid_directory(directory)
            }
            Self::FileDrag {
                device,
                stream,
                generation,
                id,
                ..
            } => {
                valid_word(device, 96)
                    && valid_word(stream, 128)
                    && *generation > 0
                    && id.len() == 64
                    && id.bytes().all(|c| c.is_ascii_hexdigit())
            }
            Self::Copy(b) | Self::Paste(b) | Self::Intercept(b) => b.valid(),
            Self::FilePull(source) | Self::FileStage(source) => source.valid(),
            Self::PairCode {
                address,
                code,
                connect,
            } => {
                valid_address(address)
                    && code.len() == 6
                    && code.bytes().all(|n| n.is_ascii_digit())
                    && connect.as_deref().is_none_or(valid_address)
            }
            Self::PairConnect { address } => valid_address(address),
            Self::PairStatus { id } | Self::PairCancel { id } | Self::ConfigApply { id } => {
                valid_word(id, 128)
            }
            Self::ConfirmLocal { id, .. } => {
                id.len() == 64 && id.bytes().all(|b| b.is_ascii_hexdigit())
            }
            Self::EnrollCompanion { request } => !demo && request.valid(),
            Self::PlaybookStart {
                device,
                stream,
                generation,
                id,
                values,
                mappings,
                confirm,
                ..
            } => {
                *confirm
                    && valid_word(id, 64)
                    && valid_word(device, 96)
                    && valid_word(stream, 128)
                    && *generation > 0
                    && values.len() <= 16
                    && mappings.len() <= 3
                    && values.iter().all(|(k, v)| {
                        valid_word(k, 32)
                            && (v.as_u64().is_some_and(|x| x <= 999)
                                || v.as_str().is_some_and(|s| {
                                    !s.trim().is_empty()
                                        && s.chars().count() <= 256
                                        && !s.chars().any(char::is_control)
                                }))
                    })
                    && mappings
                        .iter()
                        .all(|(k, v)| valid_word(k, 255) && valid_word(v, 255))
            }
            Self::PlaybookAdvance {
                device,
                stream,
                generation,
                id,
                ..
            } => {
                valid_word(id, 64)
                    && valid_word(device, 96)
                    && valid_word(stream, 128)
                    && *generation > 0
            }
            Self::PlaybookStatus { id }
            | Self::PlaybookCancel { id }
            | Self::PlaybookExport { id }
            | Self::PlaybookSave { task: id } => valid_word(id, 64),
            Self::McpWrite { id, confirm }
            | Self::McpUndo {
                backup: id,
                confirm,
            }
            | Self::ConfigWrite { id, confirm }
            | Self::ConfigRollback {
                backup: id,
                confirm,
            } => *confirm && id.len() == 64 && id.bytes().all(|b| b.is_ascii_hexdigit()),
            Self::Rehearse { .. } if !demo => return Err("demo_only".into()),
            Self::Rehearse {
                device, isolated, ..
            } => {
                device.is_some() == isolated.is_some()
                    && device.as_deref().is_none_or(|value| valid_word(value, 96))
            }
            _ => true,
        };
        if !ok {
            return Err("invalid_arguments".into());
        }
        Ok(req)
    }

    pub fn wire(&self) -> HostResult<Value> {
        if matches!(
            self,
            Self::Host {}
                | Self::ConfirmLocal { .. }
                | Self::ShowReview { .. }
                | Self::Window { .. }
                | Self::Paste(_)
                | Self::FileDrag { .. }
                | Self::FileStage(_)
                | Self::McpScan {}
                | Self::McpVerify { .. }
                | Self::McpPreview { .. }
                | Self::McpWrite { .. }
                | Self::McpUndo { .. }
                | Self::EnrollCompanion { .. }
                | Self::PlaybookImport {}
                | Self::PlaybookExport { .. }
                | Self::ConfigApply { .. }
                | Self::ConfigWrite { .. }
                | Self::ConfigRollback { .. }
                | Self::GifSave { .. }
        ) {
            return Err("invalid_local_request".into());
        }
        serde_json::to_value(self).map_err(|_| "invalid_arguments".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn install_takes_a_real_main_frame_and_no_client_path_or_package() {
        let req = json!({"op":"install_companion","device":"tablet","virtual":false,
            "stream":"current","generation":1,"epoch":2});
        assert_eq!(
            Request::parse(req.clone(), false).unwrap().wire().unwrap(),
            req
        );
        assert!(Request::parse(req.clone(), true).is_err());
        for (key, value) in [
            ("virtual", json!(true)),
            ("generation", json!(0)),
            ("path", json!("foo.apk")),
            ("package", json!("sample.app")),
        ] {
            let mut invalid = req.clone();
            invalid[key] = value;
            assert!(Request::parse(invalid, false).is_err());
        }
        let local = json!({"op":"confirm_local","id":"a".repeat(64),"allow":true});
        assert!(Request::parse(local, false).unwrap().wire().is_err());
    }

    #[test]
    fn stop_wireless_requires_an_explicit_confirmation_and_exact_bound_fields() {
        let mut req = json!({"op":"stop_wireless","device":"demo-1","virtual":false,
            "epoch":0,"generation":2,"stream":"current","route":"wifi","pane":"one","confirmed":true});
        for route in ["wifi", "secure"] {
            req["route"] = json!(route);
            assert_eq!(
                Request::parse(req.clone(), false).unwrap().wire().unwrap(),
                req
            );
        }
        for key in req.as_object().unwrap().keys() {
            let mut bad = req.clone();
            bad.as_object_mut().unwrap().remove(key);
            assert!(Request::parse(bad, false).is_err());
        }
        for (key, value) in [
            ("confirmed", json!(false)),
            ("confirmed", json!(1)),
            ("confirmed", json!("true")),
            ("route", json!("auto")),
            ("route", json!("usb")),
            ("route", json!("other")),
            ("generation", json!(0)),
            ("epoch", json!(true)),
            ("stream", json!("")),
            ("pane", json!("other pane")),
            ("device", json!("")),
            ("extra", json!(true)),
        ] {
            let mut bad = req.clone();
            bad[key] = value;
            assert!(Request::parse(bad, true).is_err());
        }
    }

    #[test]
    fn theme_is_optional_and_scoped_to_studio_expansion() {
        let parse = |value| Request::parse(value, false).is_ok();
        assert!(parse(json!({"op":"window","action":"studio"})));
        for theme in ["obsidian", "clay", "crystal", "parchment"] {
            assert!(parse(
                json!({"op":"window","action":"studio","theme":theme})
            ));
            assert!(!parse(
                json!({"op":"window","action":"compact","theme":theme})
            ));
        }
        assert!(!parse(
            json!({"op":"window","action":"studio","theme":"#ffffff"})
        ));
    }

    #[test]
    fn resume_requires_the_observed_takeover_sequence_on_the_wire() {
        let mut req = json!({"op":"resume","device":"demo-1"});
        assert!(Request::parse(req.clone(), false).is_err());
        for bad in [
            json!(false),
            json!(0),
            json!(-1),
            json!(9007199254740992u64),
        ] {
            req["takeover_seq"] = bad;
            assert!(Request::parse(req.clone(), false).is_err());
        }
        req["takeover_seq"] = json!(7);
        assert_eq!(
            Request::parse(req.clone(), false).unwrap().wire().unwrap(),
            req
        );
    }

    #[test]
    fn forbid_free_form_requests_and_fields() {
        let bad = [
            json!({"op":"http","url":"anything"}),
            json!({"op":"status","path":"file"}),
            json!({"op":"decide","device":"demo-1","allow":true,"id":"a","remember":true}),
            json!({"op":"decide","device":"demo-1","allow":1,"id":"a"}),
            json!({"op":"config_apply","id":"a","path":"ignored"}),
            json!({"op":"video_ticket","device":"x","virtual":true,"other":"y"}),
            json!({"op":"config_preview","source":false,"name":"naiwa_phone","client":"codex","pick":false,"replace":false,"original":"abc"}),
            json!({"op":"pair_code","address":"localhost","code":"012345"}),
            json!({"op":"window","action":"resize"}),
            json!({"op":"window","action":"aspect","aspect":0}),
            json!({"op":"window","action":"close","edge":null}),
            json!({"op":"rehearse","scenario":"review"}),
            json!([{"op":"decide"}]),
        ];
        for request in bad {
            assert!(Request::parse(request, false).is_err())
        }
    }

    #[test]
    fn reject_input_mismatch_and_unknown_keys() {
        let mut v = json!({"op":"input","device":"demo-1","virtual":true,"stream":"abc","generation":1,
            "epoch":1,"action":"tap","arguments":{"width":8,"height":9,"x":1,"y":7,"ms":35}});
        assert!(Request::parse(v.clone(), false).is_ok());
        v["arguments"]["x"] = json!(8);
        assert!(Request::parse(v.clone(), false).is_err());
        v["arguments"] = json!({"name":"home"});
        assert!(Request::parse(v.clone(), false).is_err());
        v["action"] = json!("key");
        assert!(Request::parse(v.clone(), false).is_ok());
        v["arguments"]["payload"] = json!("");
        assert!(Request::parse(v, false).is_err());
    }

    #[test]
    fn native_selection_stays_out_of_service_protocol() {
        let req = Request::parse(
            json!({"op":"config_preview","client":"claude-code","name":"naiwa_phone",
            "source":true,"replace":false,"pick":true}),
            false,
        )
        .unwrap();
        assert!(req.wire().unwrap().get("pick").is_none());
        assert!(Request::parse(json!({"op":"rehearse","scenario":"handoff"}), true).is_ok());
        for key in ["device", "virtual"] {
            let mut launch =
                json!({"op":"rehearse","scenario":"review","device":"demo-1","virtual":false});
            assert_eq!(
                Request::parse(launch.clone(), true)
                    .unwrap()
                    .wire()
                    .unwrap(),
                launch
            );
            launch.as_object_mut().unwrap().remove(key);
            assert!(Request::parse(launch, true).is_err());
        }
        let ticket = json!({"op":"video_ticket","device":"demo-1","virtual":true});
        assert_eq!(
            Request::parse(ticket.clone(), false)
                .unwrap()
                .wire()
                .unwrap(),
            ticket
        );
    }

    #[test]
    fn a_drag_can_only_start_with_two_distinct_in_bounds_points() {
        let mut request = json!({"op":"input","device":"phone","virtual":false,"epoch":1,
            "stream":"stream","generation":1,"action":"touch","arguments":{
                "phase":"down","pane":"one","id":"contact-A","x":1,"y":2,
                "x2":20,"y2":10,"width":32,"height":64}});
        let parsed = Request::parse(request.clone(), false).unwrap();
        assert_eq!(parsed.wire().unwrap(), request);
        for (name, value) in [
            ("phase", json!("move")),
            ("x2", json!(32)),
            ("y2", json!(64)),
        ] {
            let mut bad = request.clone();
            bad["arguments"][name] = value;
            assert!(Request::parse(bad, false).is_err());
        }
        request["arguments"]["x2"] = json!(1);
        request["arguments"]["y2"] = json!(2);
        assert!(Request::parse(request.clone(), false).is_err());
        request["arguments"].as_object_mut().unwrap().remove("x2");
        assert!(Request::parse(request, false).is_err());
    }

    #[test]
    fn touch_bound_keystrokes_keep_their_proof_across_ipc() {
        let mut input = json!({"op":"input","device":"demo-1","virtual":false,"epoch":1,
            "stream":"stream","generation":1,"action":"text","arguments":{"mode":"insert","text":"你"},
            "after_touch":"click-1234"});
        let parsed = Request::parse(input.clone(), false).unwrap();
        assert_eq!(parsed.wire().unwrap(), input);
        for bad in ["", "short", "not.an.id", "ctrl+key", &"a".repeat(65)] {
            input["after_touch"] = json!(bad);
            assert!(Request::parse(input.clone(), false).is_err());
        }
        input["after_touch"] = json!("click-1234");
        input["action"] = json!("launch");
        input["arguments"] = json!({"package":"org.example.notes"});
        assert!(Request::parse(input.clone(), false).is_err());
        input.as_object_mut().unwrap().remove("after_touch");
        assert_eq!(
            Request::parse(input.clone(), false)
                .unwrap()
                .wire()
                .unwrap(),
            input
        );
    }

    #[test]
    fn launcher_refresh_is_explicit_and_queries_are_literal() {
        let mut apps =
            json!({"op":"apps","device":"demo-1","virtual":false,"query":"日历+（办公）"});
        for flag in [None, Some(true)] {
            if let Some(value) = flag {
                apps["refresh"] = json!(value);
            }
            let msg = Request::parse(apps.clone(), false).unwrap();
            assert_eq!(msg.wire().unwrap(), apps);
        }
        for invalid in [json!("true"), json!(1), json!(null)] {
            apps["refresh"] = invalid;
            assert!(Request::parse(apps.clone(), false).is_err());
        }
        apps["refresh"] = json!(true);
        for query in ["*", "日历\r\n日程"] {
            apps["query"] = json!(query);
            assert!(Request::parse(apps.clone(), false).is_err());
        }
    }

    #[test]
    fn manual_binding_requires_idle_or_handoff_and_live_pane() {
        let bound = Bound {
            device: "demo-1".into(),
            isolated: false,
            epoch: 5,
            stream: "one".into(),
            generation: 2,
        };
        let mut s = json!({
            "panes":[{"device":"demo-1","virtual":false}],
            "surfaces":[{"device":"demo-1","virtual":false,"epoch":5,"online":true,
             "human":false,"video":{"generation":2,"stream":"one"}}]
        });
        assert!(!bound.live(&s));
        s["surfaces"][0]["busy"] = json!(false);
        assert!(bound.live(&s));
        s["surfaces"][0]["busy"] = json!(true);
        assert!(!bound.live(&s));
        s["surfaces"][0]["human"] = json!(true);
        assert!(bound.live(&s));
        s["surfaces"][0]["video"]["generation"] = json!(3);
        assert!(!bound.live(&s));
        s["surfaces"][0]["video"]["generation"] = json!(2);
        s["panes"] = json!([]);
        assert!(!bound.live(&s));
    }

    #[test]
    fn app_window_uses_only_main_screen_and_exact_package() {
        let mut v = json!({"op":"open_app","device":"demo-1","virtual":false,"epoch":0,
            "stream":"one","generation":2,"package":"org.example.calculator"});
        assert_eq!(Request::parse(v.clone(), false).unwrap().wire().unwrap(), v);
        for (k, bad) in [
            ("package", json!("../other")),
            ("package", json!("android..other")),
            ("virtual", json!(true)),
            ("generation", json!(0)),
            ("launch_target", json!(0)),
        ] {
            let mut other = v.clone();
            other[k] = bad;
            assert!(Request::parse(other, false).is_err());
        }
        v["op"] = json!("file_list");
        assert!(Request::parse(v, false).is_err());
        for mode in ["strict", "payments-only"] {
            assert!(Request::parse(json!({"op":"approval_mode","mode":mode}), false).is_ok());
        }
        assert!(Request::parse(json!({"op":"approval_mode","mode":"off"}), false).is_err());
    }

    #[test]
    fn files_require_explicit_allowlisted_path_component_pairs() {
        let mut req = json!({"op":"file_list","device":"demo-1","virtual":false,"epoch":0,
            "stream":"one","generation":2,"directory":"/sdcard/Download"});
        for dir in [
            "/sdcard/Download",
            "/sdcard/Documents/课堂",
            "/sdcard/DCIM/Camera",
            "/sdcard/Pictures",
        ] {
            req["directory"] = json!(dir);
            assert_eq!(
                Request::parse(req.clone(), false).unwrap().wire().unwrap(),
                req
            );
        }
        for dir in [
            "/sdcard/Android/data",
            "/sdcard/Documents/../DCIM",
            "/sdcard/DCIM//tmp",
            "/sdcard/Pictures/Android/data",
            "/sdcard/Downloads",
            "/sdcard/Download\\path",
            "/system",
        ] {
            req["directory"] = json!(dir);
            assert!(Request::parse(req.clone(), false).is_err());
        }
        req["directory"] = json!("/sdcard/Download");
        req["op"] = json!("file_stage");
        assert!(Request::parse(req.clone(), false).is_err());
        for name in [
            "../x",
            "bad\nname",
            "C:secret",
            "x:ads",
            "con.txt",
            "lPt1.",
            ".ini",
            " x",
            "a\u{202e}bc",
        ] {
            req["name"] = json!(name);
            assert!(Request::parse(req.clone(), false).is_err());
        }
        req["name"] = json!("测 试.txt");
        assert!(Request::parse(req.clone(), false).unwrap().wire().is_err());
        req["op"] = json!("file_pull");
        assert_eq!(
            Request::parse(req.clone(), false).unwrap().wire().unwrap(),
            req
        );
        req["path"] = json!("not a webview path");
        assert!(Request::parse(req, false).is_err());
    }

    #[test]
    fn config_restore_requires_confirmed_native_grant() {
        for (op, key) in [("config_write", "id"), ("config_rollback", "backup")] {
            let mut req = json!({"op":op,key:"a".repeat(64)});
            assert!(Request::parse(req.clone(), true).is_err());
            req["confirm"] = json!(false);
            assert!(Request::parse(req.clone(), true).is_err());
            req["confirm"] = json!(true);
            assert!(Request::parse(req.clone(), true).unwrap().wire().is_err());
            req["path"] = json!("unauthorized");
            assert!(Request::parse(req, true).is_err());
        }
    }
}
