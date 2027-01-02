// SPDX-License-Identifier: Apache-2.0
use super::*;

const LOCATIONS: [&str; 7] = [
    ".codex/config.toml",
    ".claude.json",
    "Roaming/Claude/claude_desktop_config.json",
    ".cursor/mcp.json",
    ".gemini/config/mcp_config.json",
    ".config/muse/settings.json",
    ".dsh/profiles/web/cordis.patch.yml",
];

// Same trusted launcher as the WebView2 integration suite. The private
// rendezvous and every client profile in this test are temporary.
#[cfg(all(windows, feature = "webview-test"))]
#[test]
fn isolated_stdio_roundtrip() {
    use crate::daemon::Launch;
    let python = std::env::var_os("NAIWA_PYTHON").expect("Set NAIWA_PYTHON for the native suite");
    let script = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .join("run.py");
    let launch = Launch::read(
        [
            "--python".into(),
            python,
            "--source".into(),
            script.into_os_string(),
            "--demo".into(),
            "--isolated-demo".into(),
        ]
        .into_iter(),
    )
    .unwrap();
    let daemon = Daemon::start(launch).unwrap();
    let (temp, profiles, _) = fixture();
    let state = Connections::default();
    for (client, rel) in CLIENTS.into_iter().zip(LOCATIONS) {
        let path = temp.path().join(rel);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        let original = match client {
            Client::Codex => "# retained",
            Client::Dsh => "[]",
            _ => r#"{"extra":1,"mcpServers":{}}"#,
        };
        fs::write(&path, original).unwrap();
        let template = daemon
            .post(&json!({"op":"config_preview","client":client,
            "name":"naiwa_phone","source":true}))
            .unwrap();
        let review = state
            .preview(&profiles, &daemon.stdio, client, template)
            .unwrap();
        assert!(review["diff"].as_str().unwrap().contains("<Python>"));
        let receipt = state
            .write(review["id"].as_str().unwrap(), |client| {
                profiles.verify(client, &daemon.stdio, || {
                    daemon.stdio.verify_demo(daemon.demo_runtime())
                })
            })
            .unwrap();
        assert_eq!(receipt["verified"], true);
        let addition = review["addition"].as_str().unwrap();
        assert!(!addition.contains("<Python>"));
        assert!(fs::read_to_string(&path).unwrap().contains(addition));
        state.undo(receipt["backup"].as_str().unwrap()).unwrap();
        assert_eq!(fs::read_to_string(path).unwrap(), original);
    }
    assert_eq!(
        daemon.post(&json!({"op":"status"})).unwrap()["tasks"],
        json!([])
    );
}

fn fixture() -> (tempfile::TempDir, Profiles, StdioProbe) {
    let dir = tempfile::tempdir().unwrap();
    let profiles = Profiles {
        home: Some(dir.path().to_owned()),
        roaming: Some(dir.path().join("Roaming")),
        local: Some(dir.path().to_owned()),
    };
    (dir, profiles, StdioProbe::new("naiwa-phone".into(), None))
}

fn template(client: Client) -> Value {
    let spec = json!({"command":"naiwa-phone","args":["stdio","--name","naiwa_phone"]});
    let text = match client {
        Client::Codex => "[mcp_servers.naiwa_phone]\ncommand = \"naiwa-phone\"\nargs = [\"stdio\", \"--name\", \"naiwa_phone\"]\n".to_owned(),
        Client::Dsh => concat!("# BEGIN NaiWa Phone naiwa_phone\n- insert:\n    - id: naiwa-naiwa_phone\n",
            "      name: '@deepseek-ai/dsh-mcp-client'\n      config:\n        serverName: naiwa_phone\n",
            "        transport: stdio\n        command: \"naiwa-phone\"\n        args: [\"stdio\", \"--name\", \"naiwa_phone\"]\n",
            "        env:\n          PATH: !!js process.env.PATH\n# END NaiWa Phone naiwa_phone\n").to_owned(),
        _ => {
            let table = if matches!(client, Client::MuseCode) {"mcp_servers"} else {"mcpServers"};
            serde_json::to_string_pretty(&json!({table:{"naiwa_phone":spec}})).unwrap()+"\n"
        }
    };
    json!({"client":client,"name":"naiwa_phone","merged":text,"preview":text})
}

#[test]
fn seven_fixed_paths_opaque_credentials_independent_backups_and_undo() {
    let (temp, profiles, probe) = fixture();
    let state = Connections::default();
    let unknown = temp.path().join("unrelated.json");
    fs::write(&unknown, "not a profile").unwrap();
    let missing = profiles.scan(&probe);
    assert_eq!(missing["clients"].as_array().unwrap().len(), 7);
    assert!(missing["clients"]
        .as_array()
        .unwrap()
        .iter()
        .all(|row| row["status"] == "missing"));
    let mut rollback = Vec::new();
    for (index, (client, rel)) in CLIENTS.into_iter().zip(LOCATIONS).enumerate() {
        let file = temp.path().join(rel);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        let content = match client {
            Client::Codex => {
                "# [mcp_servers.naiwa_phone]\n[mcp_servers.other.env]\nTOKEN='private-marker'"
            }
            Client::Dsh => "# private-marker\n[ ] # keep",
            Client::Cursor => {
                r#"{"mcpServers":{/*private-marker*/ "other":{"env":{"TOKEN":"keep"}} ,},}"#
            }
            Client::MuseCode => r#"{"mcpServers":{"other":{"env":{"TOKEN":"private-marker"}}}}"#,
            _ => {
                r#"{"notes":"private-marker // \"stuff\"","env":{"mcpServers":{"naiwa_phone":{}}}}"#
            }
        };
        let original = format!("\u{feff}{}\r\n", content.replace('\n', "\r\n"));
        fs::write(&file, &original).unwrap();
        let status = profiles.scan(&probe);
        assert_eq!(
            status["clients"][index],
            json!({"client":client,"status":"detected","blocked":false})
        );
        let review = state
            .preview(&profiles, &probe, client, template(client))
            .unwrap();
        assert!(review["diff"].as_str().unwrap().contains("naiwa_phone"));
        assert!(review["diff"].as_str().unwrap().contains("UTF-8 · CRLF"));
        assert!(review["addition"].as_str().unwrap().contains("\r\n"));
        if matches!(client, Client::Dsh) {
            assert!(review["diff"].as_str().unwrap().contains("- [ ]"));
        }
        for projected in [&status, &review] {
            let text = projected.to_string();
            for forbidden in [
                "private-marker",
                "TOKEN",
                "original",
                "merged",
                "keep",
                "unrelated.json",
            ] {
                assert!(!text.contains(forbidden));
            }
        }
        let backup = file.with_file_name(format!(
            "{}.bak",
            file.file_name().unwrap().to_str().unwrap()
        ));
        assert!(!backup.exists());
        assert_eq!(fs::read_to_string(&file).unwrap(), original);
        let id = review["id"].as_str().unwrap();
        assert!(state.write("invalid", |_| panic!()).is_err());
        let receipt = state
            .write(id, |client| {
                assert_eq!(fs::read_to_string(&backup).unwrap(), original);
                let text = fs::read_to_string(&file).unwrap();
                assert!(text.starts_with('\u{feff}') && text.contains("private-marker"));
                assert!(!text.replace("\r\n", "").contains('\n'));
                assert_eq!(
                    profiles.scan(&probe)["clients"][index]["status"],
                    "registered"
                );
                profiles.verify(client, &probe, || {
                    if index % 2 == 0 {
                        Ok(())
                    } else {
                        Err("tools_list")
                    }
                })
            })
            .unwrap();
        assert_eq!(receipt["verified"], index % 2 == 0);
        assert!(state.write(id, |_| panic!()).is_err());
        let scan = profiles.scan(&probe);
        let row = &scan["clients"][index];
        assert_eq!(row["bridge_verified"], index % 2 == 0);
        assert_eq!(
            row["verification"]["stage"],
            if index % 2 == 0 { "ok" } else { "tools_list" }
        );
        assert!(!scan.to_string().contains("private-marker"));
        assert!(!fs::read_to_string(profiles.receipt(client).unwrap())
            .unwrap()
            .contains("private-marker"));
        assert!(state
            .preview(&profiles, &probe, client, template(client))
            .is_err());
        rollback.push((index, file, receipt, original));
    }
    for (index, file, receipt, original) in rollback {
        let id = receipt["backup"].as_str().unwrap();
        assert_eq!(state.undo(id).unwrap(), json!({"restored":true}));
        assert_eq!(fs::read_to_string(&file).unwrap(), original);
        assert_eq!(
            profiles.scan(&probe)["clients"][index],
            json!({"client":CLIENTS[index],"status":"detected","blocked":false})
        );
        assert!(state.undo(id).is_err());
    }
    assert_eq!(fs::read_to_string(unknown).unwrap(), "not a profile");
}

#[test]
fn recheck_is_bound_to_current_launcher_and_config_not_the_undo_clock() {
    let (temp, profiles, probe) = fixture();
    let moved = StdioProbe::new("new/python.exe".into(), Some("new/run.py".into()));
    let state = Connections::default();
    for (i, client) in CLIENTS.into_iter().enumerate() {
        let path = temp.path().join(LOCATIONS[i]);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        let original = match client {
            Client::Codex => "",
            Client::Dsh => "[]",
            _ => "{}",
        };
        fs::write(&path, original).unwrap();
        let review = state
            .preview(&profiles, &probe, client, template(client))
            .unwrap();
        let receipt = state
            .write(review["id"].as_str().unwrap(), |c| {
                profiles.verify(c, &probe, || Err("initialize"))
            })
            .unwrap();
        state.undo.lock().unwrap().last_mut().unwrap().until = Instant::now();
        state.expire();
        assert!(state.undo(receipt["backup"].as_str().unwrap()).is_err());
        let scan = || profiles.scan(&probe)["clients"][i].clone();
        assert_eq!(scan()["bridge_verified"], false);
        assert_eq!(scan()["verification"]["stage"], "initialize");
        assert!(profiles.verify(client, &probe, || Ok(())).unwrap());
        assert_eq!(scan()["bridge_verified"], true);
        assert_eq!(scan()["verification"]["version"], VERSION);
        assert!(scan()["verification"]["checked_at"].as_u64().unwrap() > 0);
        let old = &profiles.scan(&moved)["clients"][i];
        assert_eq!(old["status"], "registered");
        assert_eq!(old["current"], false);
        assert_eq!(old["bridge_verified"], false);
        assert!(profiles.verify(client, &moved, || panic!()).is_err());
        let text = fs::read_to_string(&path).unwrap();
        fs::write(&path, format!("{text}\n")).unwrap();
        assert_eq!(scan()["bridge_verified"], false);
        assert!(!profiles.verify(client, &probe, || Err("timeout")).unwrap());
        assert_eq!(scan()["verification"]["stage"], "timeout");
    }
}

#[test]
fn block_foreign_duplicate_disabled_ambiguous_and_invalid_inputs() {
    let (_temp, _profiles, probe) = fixture();
    for (client, src) in [
        (
            Client::Cursor,
            r#"{"mcpServers":{"naiwa_phone":{"command":"foreign","args":[]}}}"#,
        ),
        (
            Client::Cursor,
            r#"{"mcpServers":{"naiwa_phone":{"command":"naiwa-phone","args":["stdio"],"disabled":true}}}"#,
        ),
        (
            Client::Cursor,
            r#"{"mcpServers":{"naiwa_phone":{"command":"naiwa-phone","args":["stdio"],"url":"private"}}}"#,
        ),
        (Client::Cursor, r#"{"mcpServers":null}"#),
        (Client::Cursor, r#"{"mcpServers":{"naiwa_phone":null}}"#),
        (Client::Cursor, r#"{"mcpServers":{}, "mcp\u0053ervers":{}}"#),
        (Client::Cursor, r#"{"x":1, "x":2}"#),
        (Client::Cursor, r#"{"x":[{"y":"before","y":"after"}]}"#),
        (Client::Cursor, r#"{"mcpServers":{,}}"#),
        (Client::Cursor, r#"{"mcpServers":{}}/*"#),
        (Client::MuseCode, r#"{"mcp_servers":{}, "mcpServers":{}}"#),
        (
            Client::Codex,
            "[mcp_servers.naiwa_phone]\ncommand='foreign'",
        ),
        (
            Client::Codex,
            "[mcp_servers.naiwa_phone]\ncommand='naiwa-phone'\nargs=['stdio']\nenabled=false",
        ),
        (Client::Dsh, "[]\n- insert:"),
        (
            Client::Dsh,
            "- insert:\n    serverName: naiwa_phone\n    transport: http",
        ),
        (Client::Dsh, "- insert:\n---\n- insert:"),
        (Client::Dsh, "- insert:\n    - id: naiwa-naiwa_phone"),
    ] {
        assert!(inspect(client, src, &probe).is_err());
    }
}

#[test]
fn fixed_launcher_is_checked_and_only_the_new_fragment_can_expand() {
    let (temp, profiles, _) = fixture();
    let file = temp.path().join(".claude.json");
    fs::write(&file, "{}").unwrap();
    let state = Connections::default();
    let probe = StdioProbe::new("runtime/python.exe".into(), Some("app/run.py".into()));
    let mut data = template(Client::ClaudeCode);
    data["merged"] = json!(serde_json::to_string_pretty(&json!({"mcpServers":{"naiwa_phone":{
        "command":"runtime/python.exe","args":["-I","-B","-X","utf8","app/run.py","stdio","--name","naiwa_phone"]
    }}})).unwrap());
    assert!(state
        .preview(
            &profiles,
            &probe,
            Client::ClaudeCode,
            template(Client::ClaudeCode)
        )
        .is_err());
    let review = state
        .preview(&profiles, &probe, Client::ClaudeCode, data)
        .unwrap();
    assert!(!review["diff"]
        .as_str()
        .unwrap()
        .contains("runtime/python.exe"));
    assert!(review["addition"]
        .as_str()
        .unwrap()
        .contains("runtime/python.exe"));
    fs::write(&file, "changed").unwrap();
    assert_eq!(
        state
            .write(review["id"].as_str().unwrap(), |_| panic!())
            .unwrap_err(),
        "source_changed"
    );
    assert!(!temp.path().join(".claude.json.bak").exists());
    assert_eq!(fs::read(&file).unwrap(), b"changed");
    let content = review["addition"].as_str().unwrap();
    fs::write(&file, format!("{{{content}}}")).unwrap();
    assert!(profiles
        .verify(Client::ClaudeCode, &probe, || Ok(()))
        .unwrap());
    let moved = StdioProbe::new("new/python.exe".into(), Some("new/run.py".into()));
    let row = &profiles.scan(&moved)["clients"][1];
    assert_eq!(row["status"], "registered");
    assert_eq!(row["bridge_verified"], false);
    assert_eq!(row["current"], false);
    assert!(profiles
        .verify(Client::ClaudeCode, &moved, || panic!())
        .is_err());
}

#[test]
fn reject_redirected_or_large_files_and_untrusted_ipc_fields() {
    let (temp, profiles, probe) = fixture();
    let target = temp.path().join(".claude.json");
    let file = temp.path().join("outside");
    fs::write(&file, "{}").unwrap();
    fs::hard_link(&file, &target).unwrap();
    assert!(config::read_local(&target).is_err());
    assert_eq!(profiles.scan(&probe)["clients"][1]["blocked"], true);
    assert!(Connections::default()
        .preview(
            &profiles,
            &probe,
            Client::ClaudeCode,
            template(Client::ClaudeCode)
        )
        .is_err());
    let large = temp.path().join("large");
    fs::write(&large, " ".repeat(131073)).unwrap();
    assert!(config::read_local(&large).is_err());
    for invalid in [
        json!({"op":"mcp_scan","home":"elsewhere"}),
        json!({"op":"mcp_verify","client":"codex","command":"elsewhere"}),
        json!({"op":"mcp_preview","client":"custom"}),
        json!({"op":"mcp_preview","client":"codex","path":"elsewhere"}),
        json!({"op":"mcp_write","confirm":false,"id":"a".repeat(64)}),
        json!({"op":"mcp_write","confirm":true,"id":"guess"}),
        json!({"op":"mcp_undo","confirm":false,"backup":"a".repeat(64)}),
    ] {
        assert!(Request::parse(invalid, false).is_err());
    }
    for req in [
        json!({"op":"mcp_scan"}),
        json!({"op":"mcp_verify","client":"codex"}),
        json!({"op":"mcp_preview","client":"codex"}),
        json!({"op":"mcp_write","confirm":true,"id":"a".repeat(64)}),
        json!({"op":"mcp_undo","confirm":true,"backup":"b".repeat(64)}),
    ] {
        assert!(Request::parse(req, false).unwrap().wire().is_err());
    }
}
