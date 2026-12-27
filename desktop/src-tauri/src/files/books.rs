// SPDX-License-Identifier: Apache-2.0
//! The native picker is the only source of a path. Only the daemon emits export bytes.
use super::{config::read_local, save_new};
use crate::{
    commands::Request,
    daemon::Daemon,
    platform::{self, FileDialog},
    HostResult,
};
use serde_json::{json, Value};
use std::path::Path;
use tauri::WebviewWindow;

fn check(path: &Path) -> HostResult<()> {
    if !path
        .extension()
        .is_some_and(|ext| ext.eq_ignore_ascii_case("json"))
    {
        return Err("invalid_playbook".into());
    }
    Ok(())
}

fn size(content: &str) -> HostResult<()> {
    if content.is_empty() || content.len() > 48 * 1024 {
        return Err("invalid_playbook".into());
    }
    Ok(())
}

pub fn exchange(window: &WebviewWindow, daemon: &Daemon, request: &Request) -> HostResult<Value> {
    match request {
        Request::PlaybookImport {} => {
            let path = platform::select(window, FileDialog::OpenBook, "")?;
            check(&path)?;
            let content = read_local(&path)?;
            size(&content)?;
            let reply = daemon.post(&json!({"op":"playbook_import","content":content}))?;
            let id = reply["id"].as_str().ok_or("invalid_playbook")?;
            Ok(json!({"id":id}))
        }
        Request::PlaybookExport { id } => {
            let reply = daemon.post(&json!({"op":"playbook_export","id":id}))?;
            let content = reply["content"].as_str().ok_or("invalid_playbook")?;
            let path = platform::select(window, FileDialog::SaveBook, "NaiWa-playbook.json")?;
            check(&path)?;
            size(content)?;
            save_new(&path, content)?;
            Ok(json!({"created":true}))
        }
        _ => Err("invalid_local_request".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn starts_require_a_fresh_binding_and_explicit_consent() {
        let req = json!({"op":"playbook_start","device":"demo-1","virtual":true,
            "generation":1,"epoch":0,"stream":"current","id":"demo","confirm":true,
            "values":{"amount":42},"mappings":{}});
        assert_eq!(
            Request::parse(req.clone(), false).unwrap().wire().unwrap(),
            req
        );
        for (name, value) in [
            ("values", json!({"amount":true})),
            ("generation", json!(0)),
            ("confirm", json!(false)),
            ("steps", json!([])),
            ("path", json!("foo.json")),
            ("skip", json!(true)),
        ] {
            let mut changed = req.clone();
            changed[name] = value;
            assert!(Request::parse(changed, false).is_err());
        }
    }

    #[test]
    fn exchange_rejects_script_extensions_oversized_inputs_and_client_paths() {
        assert!(check(Path::new("notes.json.cmd")).is_err());
        assert!(size(&"a".repeat(49153)).is_err());
        assert!(check(Path::new("notes.JSON")).is_ok());
        for op in ["playbook_import", "playbook_export"] {
            assert!(Request::parse(json!({"op":op,"path":"foo.json"}), false).is_err());
        }
        let request = Request::parse(json!({"op":"playbook_import"}), false).unwrap();
        assert!(request.wire().is_err());
    }
}
