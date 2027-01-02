// SPDX-License-Identifier: Apache-2.0
//! Explicit projections keep future daemon-only fields out of the WebView.
use serde_json::{json, Value};

use crate::{commands::Request, HostResult};

const BAD: &str = "invalid_daemon_response";

fn fields(source: &Value, keys: &str) -> HostResult<Value> {
    let row = source.as_object().ok_or(BAD)?;
    let mut projected = json!({});
    for name in keys.split_ascii_whitespace() {
        if let Some(v) = row.get(name) {
            if v.is_array() || v.is_object() {
                return Err(BAD.into());
            }
            projected[name] = v.clone();
        }
    }
    Ok(projected)
}

fn strings(source: &Value) -> HostResult<Value> {
    let rows = source.as_array().ok_or(BAD)?;
    if rows.iter().all(Value::is_string) {
        Ok(source.clone())
    } else {
        Err(BAD.into())
    }
}

fn rows(source: &Value, keys: &str) -> HostResult<Value> {
    source
        .as_array()
        .ok_or(BAD)?
        .iter()
        .map(|v| fields(v, keys))
        .collect::<HostResult<Vec<_>>>()
        .map(Value::Array)
}

fn book_run(source: &Value) -> HostResult<Value> {
    let mut out = fields(source, "id book device virtual index revision state error")?;
    out["apps"] = strings(&source["apps"])?;
    Ok(out)
}

fn book(source: &Value) -> HostResult<Value> {
    let mut out = fields(source, "id version goal official")?;
    let scope = &source["permissions"];
    out["permissions"] = fields(scope, "screen confirmation")?;
    out["permissions"]["apps"] = strings(&scope["apps"])?;
    out["steps"] = rows(
        &source["steps"],
        "action app success checkpoint parameter selector note",
    )?;
    out["parameters"] = json!({});
    for (key, param) in source["parameters"].as_object().ok_or(BAD)? {
        out["parameters"][key] = fields(param, "type label default")?;
    }
    Ok(out)
}

fn guide(source: &Value) -> HostResult<Value> {
    let mut g = fields(
        source,
        "name developer_options troubleshooting usb wireless",
    )?;
    if let Some(steps) = source.get("steps") {
        g["steps"] = strings(steps)?;
    }
    Ok(g)
}

const PANE: &str = "pane device virtual";
const DEVICE: &str = "device physical route state api brand";

fn demo_view(source: &Value) -> HostResult<Value> {
    let v = fields(source, "package readout focused count")?;
    let package = v["package"].as_str().ok_or(BAD)?;
    let readout = v["readout"].as_str().ok_or(BAD)?;
    if package.is_empty() && readout.is_empty() && v["focused"] == false && v["count"] == 0 {
        // A deliberately unavailable demo surface may coexist with other
        // active screens. Keep its blank state and block approval matching.
        return Ok(v);
    }
    if !matches!(
        package,
        "org.example.notes" | "org.example.reader" | "org.example.calculator"
    ) || !v["focused"].is_boolean()
        || !v["count"].is_u64()
        || (!readout.is_empty() && package != "org.example.calculator")
        || readout.chars().count() > 24
        || (readout != "Error"
            && !readout
                .chars()
                .all(|c| c.is_ascii_digit() || ". -+E/×÷−".contains(c)))
    {
        return Err(BAD.into());
    }
    Ok(v)
}

pub fn status(v: &Value, demo: bool) -> HostResult<Value> {
    let mut surfaces = Vec::new();
    for s in v["surfaces"].as_array().ok_or(BAD)? {
        let mut surface = fields(
            s,
            "device virtual display human epoch takeover_seq online owners profile route codec fps busy",
        )?;
        if s["virtual"] == true && s["waiting_for_app"] == true {
            surface["waiting_for_app"] = json!(true);
        }
        surface["video"] = fields(
            &s["video"],
            "stream codec width height generation frame age_ms lag_ms subscribers dropped",
        )?;
        surface["capabilities"] = fields(
            &s["capabilities"],
            "files power shortcuts copy touch control",
        )?;
        if demo && !s["demo_view"].is_null() {
            surface["demo_view"] = demo_view(&s["demo_view"])?;
        }
        surfaces.push(surface);
    }
    let mut out = json!({
        "panes": rows(&v["panes"],PANE)?,
        "surfaces": surfaces,
        "pending": rows(&v["pending"],"device display operation target detail intent intent_source package task id reason expires_in virtual current")?,
        "tasks": rows(&v["tasks"],"task steps storage_failed device brand client time phase")?,
        "agents": rows(&v["agents"],"client phase task device virtual action steps")?,
        "handoffs": strings(&v["handoffs"])?,
    });
    if let Some(controls) = v.get("handoff_controls") {
        out["handoff_controls"] = rows(controls, "device takeover_seq")?;
    }
    if let Some(mode) = v.get("approval_mode") {
        if !matches!(mode.as_str(), Some("payments-only" | "strict")) {
            return Err(BAD.into());
        }
        out["approval_mode"] = mode.clone();
    }
    if let Some(remote) = v.get("remote") {
        let info = fields(remote, "enabled port verified")?;
        if !info["enabled"].is_boolean()
            || !info["verified"].is_boolean()
            || !(info["port"].is_null()
                || info["port"]
                    .as_u64()
                    .is_some_and(|n| (1..=65535).contains(&n)))
        {
            return Err(BAD.into());
        }
        out["remote"] = info;
    }
    if let Some(disabled) = v.get("disabled_tools") {
        out["disabled_tools"] = strings(disabled)?;
    }
    Ok(out)
}

pub fn public(req: &Request, reply: &Value, port: u16) -> HostResult<Value> {
    use Request::*;
    match req {
        Status {} => status(reply, false),
        Devices {} => Ok(json!({"devices":rows(&reply["devices"],DEVICE)?})),
        Open { .. } | OpenApp { .. } => fields(reply, PANE),
        Close { .. } => fields(reply, "closed"),
        InstallCompanion(_) if reply["installed"] == true => Ok(json!({"installed":true})),
        InstallCompanion(_) => Err("companion_install_unknown".into()),
        StopWireless(_) => {
            if reply["closed"] != true || !reply["stopping"].is_boolean() {
                return Err(BAD.into());
            }
            fields(reply, "closed stopping")
        }
        VideoTicket(_) => {
            let ticket = reply["ticket"]
                .as_str()
                .filter(|s| {
                    s.len() == 32
                        && s.bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
                })
                .ok_or(BAD)?;
            if reply["path"] != "/v1/video" || port == 0 {
                return Err(BAD.into());
            }
            Ok(json!({"port":port,"ticket":ticket}))
        }
        Resume { .. } | Takeover { .. } | Intercept(_) => {
            fields(reply, "human epoch busy takeover_seq")
        }
        Decide { .. } => fields(reply, "accepted"),
        ApprovalMode { .. } => fields(reply, "approval_mode"),
        Input { .. } => fields(reply, "dispatched"),
        Apps { .. } => Ok(
            json!({"packages":strings(&reply["packages"])?,"apps":rows(&reply["apps"], "package name")?}),
        ),
        Checkup(_) => {
            let mut checked = fields(reply, "device virtual brand route")?;
            checked["guide"] = guide(&reply["guide"])?;
            checked["checks"] = rows(&reply["checks"], "name status detail")?;
            Ok(checked)
        }
        Guide { .. } => guide(reply),
        PairQr {}
        | PairCode { .. }
        | PairConnect { .. }
        | PairStatus { .. }
        | PairCancel { .. } => {
            let mut result = fields(reply, "id phase expires_in demo device error")?;
            if matches!(req, PairQr {}) && reply.get("matrix").is_some() {
                result["matrix"] = strings(&reply["matrix"])?;
            }
            Ok(result)
        }
        FileList { .. } => Ok(json!({"entries":rows(&reply["entries"],"name dir size")?})),
        FilePush { .. } | FilePull(_) => fields(reply, "bytes name"),
        PlaybookList {} => {
            let mut out = json!({"books":reply["books"].as_array().ok_or(BAD)?
                .iter().map(book).collect::<HostResult<Vec<_>>>()?});
            if let Some(run) = reply.get("run") {
                out["run"] = book_run(run)?;
            }
            Ok(out)
        }
        PlaybookStart { .. } | PlaybookAdvance { .. } | PlaybookStatus { .. } => book_run(reply),
        PlaybookCancel { .. } => fields(reply, "cancelled"),
        PlaybookSave { .. } => fields(reply, "id"),
        ConfigPreview { .. } => fields(reply, "client name changed preview diff"),
        Report { .. } => fields(reply, "html"),
        Rehearse { .. } => fields(reply, "started"),
        Copy(_)
        | ConfirmLocal { .. }
        | Paste(_)
        | Host {}
        | ShowReview { .. }
        | Window { .. }
        | ConfigApply { .. }
        | McpScan {}
        | McpVerify { .. }
        | McpPreview { .. }
        | McpWrite { .. }
        | McpUndo { .. }
        | EnrollCompanion { .. }
        | PlaybookImport {}
        | PlaybookExport { .. }
        | ConfigWrite { .. }
        | ConfigRollback { .. }
        | GifSave { .. }
        | FileStage(_)
        | FileDrag { .. } => Err("invalid_local_request".into()),
    }
}

// Reject ambiguous formatting controls in an approval. They must never prevent a refusal.
fn label(v: &Value, name: &str) -> HostResult<()> {
    let s = match v.get(name) {
        None if matches!(name, "target" | "detail" | "intent" | "intent_source") => "—",
        Some(Value::String(s)) => s,
        Some(Value::Number(n)) if name == "display" && n.is_u64() => return Ok(()),
        _ => return Err(BAD.into()),
    };
    if s.chars().count()>255 || s.chars().any(|c|c.is_control() ||
        matches!(c,'\u{200B}'..='\u{200F}'|'\u{2028}'..='\u{202E}'|'\u{2066}'..='\u{2069}'|'\u{FEFF}')){
        return Err("invalid_review".into())
    }
    Ok(())
}

pub fn verify_review(snapshot: &Value, device: &str, id: &str, allow: bool) -> HostResult<()> {
    let v = snapshot["pending"]
        .as_array()
        .ok_or(BAD)?
        .iter()
        .find(|row| {
            row["device"] == device
                && row["id"] == id
                && row["expires_in"].as_f64().is_some_and(|n| n > 0.)
        })
        .ok_or("expired_review")?;
    if allow {
        if v["current"] != true {
            return Err("target_changed".into());
        }
        for key in [
            "display",
            "package",
            "operation",
            "target",
            "detail",
            "intent",
            "intent_source",
            "reason",
        ] {
            label(v, key)?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn secrets_and_unknown_fields_do_not_cross_the_bridge() {
        let private = json!({
            "panes":[], "surfaces":[{"device":"test","private":"hidden","virtual":true,"waiting_for_app":true,"takeover_seq":8,
                "capabilities":{"power":true,"unknown":"hidden"},"video":{"stream":"frame","field":"hidden"}}],
            "pending":[{"binding":"hidden","id":"point"}],"handoffs":[],"tasks":[{"brand":"pixel","secret":"hidden"}],
            "agents":[{"client":"codex","session":"hidden"}],
            "handoff_controls":[{"device":"test","takeover_seq":8,"private":"hidden"}],
            "remote":{"enabled":true,"verified":true,"port":8787,"token":"hidden"},
            "disabled_tools":["phone_text"],
        });
        let safe = status(&private, false).unwrap();
        assert!(!safe.to_string().contains("hidden"));
        assert_eq!(safe["surfaces"][0]["waiting_for_app"], true);
        assert_eq!(safe["surfaces"][0]["takeover_seq"], 8);
        assert_eq!(safe["handoff_controls"][0]["takeover_seq"], 8);
        assert_eq!(safe["pending"][0]["id"], "point");
        assert_eq!(
            safe["remote"],
            json!({"enabled":true,"verified":true,"port":8787})
        );
        assert_eq!(safe["disabled_tools"], json!(["phone_text"]));
        assert_eq!(safe["tasks"][0]["brand"], "pixel");
        let config = Request::parse(
            json!({"op":"config_preview","client":"cursor","name":"naiwa_phone",
            "source":false,"replace":false,"pick":true}),
            true,
        )
        .unwrap();
        let safe = public(
            &config,
            &json!({"merged":"private","preview":"new entry"}),
            1,
        )
        .unwrap();
        assert_eq!(safe, json!({"preview":"new entry"}));
    }
    #[test]
    fn review_bound_to_exact_live_display_record() {
        let mut s = json!({"pending":[{"device":"A","id":"X","display":3,"operation":"click",
            "package":"example","expires_in":2,"reason":"send","target":"发送",
            "detail":"位置 (120,240) · 框 80,210-160,270","intent":"发送周报","intent_source":"playbook",
            "current":true}]});
        assert!(verify_review(&s, "A", "X", true).is_ok());
        assert!(verify_review(&s, "B", "X", true).is_err());
        assert!(verify_review(&s, "A", "Y", true).is_err());
        s["pending"][0]["target"] = json!("操作\n误导");
        assert!(verify_review(&s, "A", "X", true).is_err());
        assert!(verify_review(&s, "A", "X", false).is_ok());
        s["pending"][0]["target"] = json!("发送");
        s["pending"][0]["intent"] = json!("伪造\u{202E}意图");
        assert!(verify_review(&s, "A", "X", true).is_err());
        assert!(verify_review(&s, "A", "X", false).is_ok());
        s["pending"][0]["intent"] = json!("发送周报");
        s["pending"][0]["current"] = json!(false);
        assert_eq!(
            verify_review(&s, "A", "X", true).unwrap_err(),
            "target_changed"
        );
        assert!(verify_review(&s, "A", "X", false).is_ok());
        s["pending"][0]["current"] = json!(true);
        s["pending"][0]["expires_in"] = json!(0);
        assert!(verify_review(&s, "A", "X", true).is_err());
        assert!(verify_review(&s, "A", "X", false).is_err());
    }

    #[test]
    fn demo_only_readout_is_arithmetic_and_never_editor_text() {
        let mut snapshot = json!({
            "panes":[],"pending":[],"tasks":[],"agents":[],"handoffs":[],
            "approval_mode":"payments-only",
            "surfaces":[{"capabilities":{},"video":{},"busy":false,
                "demo_view":{"package":"org.example.calculator","readout":"−12.5 × 7","focused":false,"count":0,"text":"private"}}]
        });
        assert!(status(&snapshot, false).unwrap()["surfaces"][0]
            .get("demo_view")
            .is_none());
        let shown = status(&snapshot, true).unwrap();
        assert_eq!(shown["surfaces"][0]["demo_view"]["readout"], "−12.5 × 7");
        assert!(!shown.to_string().contains("private"));
        snapshot["surfaces"][0]["demo_view"]["readout"] = json!("not a number");
        assert!(status(&snapshot, true).is_err());
        snapshot["surfaces"][0]["demo_view"] =
            json!({"package":"","readout":"","focused":false,"count":0});
        assert!(status(&snapshot, true).is_ok());
    }
}
