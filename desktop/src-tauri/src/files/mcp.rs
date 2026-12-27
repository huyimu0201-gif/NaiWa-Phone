// SPDX-License-Identifier: Apache-2.0
//! Fixed-path MCP onboarding. No directory traversal, project discovery,
//! client process, shell or user-provided path. Demo never probes real files.
mod format;
use super::*;
use crate::daemon::StdioProbe;
use format::{inspect, Plan};

const CLIENTS: [Client; 7] = [
    Client::Codex,
    Client::ClaudeCode,
    Client::ClaudeDesktop,
    Client::Cursor,
    Client::Agy,
    Client::MuseCode,
    Client::Dsh,
];

struct Profiles {
    home: Option<PathBuf>,
    roaming: Option<PathBuf>,
}

impl Profiles {
    fn local() -> Self {
        Self {
            home: std::env::var_os("USERPROFILE").map(PathBuf::from),
            roaming: std::env::var_os("APPDATA").map(PathBuf::from),
        }
    }

    fn target(&self, client: Client) -> HostResult<(PathBuf, String)> {
        let rel = match client {
            Client::Codex => ".codex/config.toml",
            Client::ClaudeCode => ".claude.json",
            Client::ClaudeDesktop => "Claude/claude_desktop_config.json",
            Client::Cursor => ".cursor/mcp.json",
            Client::Agy => ".gemini/config/mcp_config.json",
            Client::MuseCode => ".config/muse/settings.json",
            Client::Dsh => ".dsh/profiles/web/cordis.patch.yml",
        };
        let (base, prefix) = if matches!(client, Client::ClaudeDesktop) {
            (&self.roaming, "%APPDATA%")
        } else {
            (&self.home, "%USERPROFILE%")
        };
        let folder = base.as_ref().ok_or("invalid_file")?;
        #[cfg(windows)]
        {
            use std::path::Prefix;
            use windows_sys::Win32::Storage::FileSystem::GetDriveTypeW;
            let Some(Component::Prefix(p)) = folder.components().next() else {
                return Err("invalid_file".into());
            };
            let Prefix::Disk(drive) = p.kind() else {
                return Err("invalid_file".into());
            };
            let root = [drive as u16, 58, 92, 0];
            // Never follow UNC shares, mapped network drives or remote profiles.
            if unsafe { GetDriveTypeW(root.as_ptr()) } != 3 {
                return Err("invalid_file".into());
            }
        }
        let path = folder.join(rel);
        check_path(&path, false)?;
        Ok((path, format!("{prefix}\\{}", rel.replace('/', "\\"))))
    }

    fn scan(&self, probe: &StdioProbe) -> Value {
        let rows = CLIENTS.map(|client| {
            let (status, blocked) = match self.target(client) {
                Err(_) => ("missing", false),
                Ok((path, _)) => {
                    match config::read_local(&path).and_then(|text| inspect(client, &text, probe)) {
                        Ok(Plan::Registered { .. }) => ("connected", false),
                        Ok(_) => ("detected", false),
                        Err(_) => ("detected", true),
                    }
                }
            };
            json!({"client":client,"status":status,"blocked":blocked})
        });
        json!({"clients":rows})
    }
}

#[derive(Default)]
pub(super) struct Connections {
    preview: Mutex<Option<Grant<Preview>>>,
    // One independent rollback per client. Connecting a second client must
    // not revoke an earlier undo, and no grant survives the desktop session.
    undo: Mutex<Vec<Grant<config::Undo>>>,
}

impl Connections {
    pub(super) fn expire(&self) {
        forget_expired(&self.preview);
        if let Ok(mut grants) = self.undo.lock() {
            grants.retain(|g| Instant::now() < g.until);
        }
    }

    pub(super) fn clear(&self) {
        if let Ok(mut preview) = self.preview.lock() {
            *preview = None;
        }
        if let Ok(mut grants) = self.undo.lock() {
            grants.clear();
        }
    }

    fn preview(
        &self,
        profiles: &Profiles,
        probe: &StdioProbe,
        client: Client,
        template: Value,
    ) -> HostResult<Value> {
        let mut slot = self.preview.lock().map_err(|_| "client_busy")?;
        *slot = None;
        let (target, path) = profiles.target(client)?;
        let original = config::read_local(&target)?;
        let plan = inspect(client, &original, probe)?;
        let bad = "invalid_daemon_response";
        if template["client"] != json!(client) || template["name"] != "naiwa_phone" {
            return Err(bad.into());
        }
        let (merged, diff, addition) = plan.merge(
            &original,
            template["merged"].as_str().ok_or(bad)?,
            template["preview"].as_str().ok_or(bad)?,
        )?;
        if !matches!(
            inspect(client, &merged, probe)?,
            Plan::Registered { current: true }
        ) {
            return Err(bad.into());
        }
        let selected = Preview {
            client,
            source: Some((target, original)),
            merged,
        };
        if !selected.writable() {
            return Err("config_not_writable".into());
        }
        let grant = Grant::new(selected, 300)?;
        let reply =
            json!({"client":client,"path":path,"id":grant.id,"diff":diff,"addition":addition});
        *slot = Some(grant);
        Ok(reply)
    }

    fn write(&self, id: &str, verify: impl FnOnce() -> bool) -> HostResult<Value> {
        let preview = redeem(&self.preview, id)?;
        let mut grants = self.undo.lock().map_err(|_| "client_busy")?;
        let backup = nonce()?;
        let value = config::write(preview)?;
        grants.retain(|g| !g.value.same_target(&value) && Instant::now() < g.until);
        grants.push(Grant {
            id: backup.clone(),
            value,
            until: Instant::now() + Duration::from_secs(300),
        });
        drop(grants);
        // Verification failure must never hide a successful write or its undo.
        Ok(json!({"backup":backup,"verified":verify()}))
    }

    fn undo(&self, backup: &str) -> HostResult<Value> {
        let mut grants = self.undo.lock().map_err(|_| "client_busy")?;
        let pos = grants
            .iter()
            .position(|g| g.id == backup && Instant::now() < g.until)
            .ok_or("expired_selection")?;
        config::rollback(grants.swap_remove(pos).value)?;
        Ok(json!({"restored":true}))
    }

    pub(super) fn execute(
        &self,
        window: &WebviewWindow,
        daemon: &Daemon,
        req: &Request,
    ) -> HostResult<Value> {
        if window.label() != "main" || daemon.demo {
            return Err("operation_denied".into());
        }
        if matches!(req, Request::McpScan {}) {
            return Ok(Profiles::local().scan(&daemon.stdio));
        }
        if !platform::recent_input(window) {
            return Err("gesture_required".into());
        }
        match req {
            Request::McpPreview { client } => {
                // Only request an empty template. No config bytes, path or
                // unknown key ever reaches Python, the renderer, or a log.
                let template = daemon.post(&json!({"op":"config_preview","client":client,
                    "name":"naiwa_phone","source":daemon.stdio.source()}))?;
                self.preview(&Profiles::local(), &daemon.stdio, *client, template)
            }
            Request::McpWrite { id, confirm: true } => self.write(id, || daemon.stdio.verify()),
            Request::McpUndo {
                backup,
                confirm: true,
            } => self.undo(backup),
            _ => Err("invalid_local_request".into()),
        }
    }
}

#[cfg(test)]
mod tests;
