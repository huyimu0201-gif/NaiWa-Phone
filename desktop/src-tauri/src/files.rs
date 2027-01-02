// SPDX-License-Identifier: Apache-2.0
//! Native pickers, drop events and fixed local destinations. The WebView never
//! supplies a host filesystem path.
pub mod books;
mod config;
pub mod enrollment;
mod gif;
mod mcp;
mod staging;
pub const MAX_GIF: usize = gif::LIMIT;
use std::{
    fs,
    io::{Read, Write},
    path::{Component, Path, PathBuf},
    sync::Mutex,
    time::{Duration, Instant},
};

use serde_json::{json, Value};
use tauri::{DragDropEvent, WebviewWindow};
use tempfile::NamedTempFile;

use crate::{
    commands::{Bound, Client, Request},
    confirmation::ask,
    daemon::{nonce, Daemon},
    platform::{self, FileDialog},
    projection, HostResult,
};

fn plain(meta: &fs::Metadata) -> bool {
    if meta.file_type().is_symlink() {
        return false;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if meta.file_attributes() & 0x400 != 0 {
            return false;
        } // FILE_ATTRIBUTE_REPARSE_POINT
    }
    true
}

fn check_path(path: &Path, save: bool) -> HostResult<()> {
    let invalid = "invalid_file";
    if !path.is_absolute() || path.components().any(|c| matches!(c, Component::ParentDir)) {
        return Err(invalid.into());
    }
    #[cfg(windows)]
    {
        use std::path::Prefix;
        if !matches!(path.components().next(),Some(Component::Prefix(p)) if matches!(p.kind(),Prefix::Disk(_)))
        {
            return Err(invalid.into());
        }
        for part in path.components() {
            if let Component::Normal(s) = part {
                let name = s.to_str().ok_or(invalid)?;
                if name.contains(':') || name.ends_with([' ', '.']) {
                    return Err(invalid.into());
                }
            }
        }
    }
    // Inspect each parent before traversing it. A junction higher up must
    // not cause even metadata probes inside a redirected profile.
    for p in path
        .ancestors()
        .skip(1)
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
    {
        let meta = p.symlink_metadata().map_err(|_| invalid)?;
        if !meta.is_dir() || !plain(&meta) {
            return Err(invalid.into());
        }
    }
    match path.symlink_metadata() {
        Ok(meta) if !save && meta.is_file() && plain(&meta) => Ok(()),
        Ok(_) if save => Err("destination_exists".into()),
        Err(e) if save && e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        _ => Err(invalid.into()),
    }
}

fn read_copy(path: &Path) -> HostResult<String> {
    check_path(path, false)?;
    let mut data = String::new();
    fs::File::open(path)
        .map_err(|_| "invalid_file")?
        .take(131073)
        .read_to_string(&mut data)
        .map_err(|_| "invalid_file")?;
    if data.len() > 131072 {
        return Err("request_too_large".into());
    }
    Ok(data)
}

fn save_new(path: &Path, merged: &str) -> HostResult<()> {
    save_bytes_new(path, merged.as_bytes())
}

fn save_bytes_new(path: &Path, bytes: &[u8]) -> HostResult<()> {
    check_path(path, true)?;
    let dir = path.parent().ok_or("invalid_file")?;
    let fail = "copy_write_failed";
    let mut temp = NamedTempFile::new_in(dir).map_err(|_| fail)?;
    temp.write_all(bytes).map_err(|_| fail)?;
    temp.as_file().sync_all().map_err(|_| fail)?;
    // Never replace even if the destination appeared after the picker returned.
    temp.persist_noclobber(path)
        .map_err(|_| "destination_exists")?;
    if fs::read(path).map_err(|_| fail)? != bytes {
        return Err(fail.into());
    }
    Ok(())
}

struct Grant<T> {
    id: String,
    until: Instant,
    value: T,
}

impl<T> Grant<T> {
    fn new(value: T, seconds: u64) -> HostResult<Self> {
        Ok(Self {
            id: nonce()?,
            until: Instant::now() + Duration::from_secs(seconds),
            value,
        })
    }
}

fn forget_expired<T>(slot: &Mutex<Option<Grant<T>>>) {
    if let Ok(mut slot) = slot.lock() {
        slot.take_if(|grant| Instant::now() >= grant.until);
    }
}

fn redeem<T>(slot: &Mutex<Option<Grant<T>>>, id: &str) -> HostResult<T> {
    let mut slot = slot.lock().map_err(|_| "expired_selection")?;
    if slot
        .as_ref()
        .is_some_and(|g| g.id == id && Instant::now() < g.until)
    {
        return Ok(slot.take().unwrap().value);
    }
    Err("expired_selection".into())
}

struct Preview {
    client: Client,
    source: Option<(PathBuf, String)>,
    merged: String,
}

const MAX_DROP: usize = 64;

#[derive(Default)]
struct Drops {
    armed: bool,
    batches: Vec<DropBatch>,
}

struct DropBatch {
    files: Vec<Grant<PathBuf>>,
    // Bind a batch to the first daemon request without the local path. This
    // includes the device, screen incarnation, generation and destination.
    destination: Option<Value>,
}

impl Drops {
    fn expire(&mut self) {
        let now = Instant::now();
        self.batches.retain_mut(|b| {
            b.files.retain(|f| f.until > now);
            !b.files.is_empty()
        });
    }

    fn issue(&mut self, paths: &[PathBuf]) -> HostResult<Vec<String>> {
        // Some platforms report a drop on both the top-level window and the
        // WebView. Only the first drop after an Enter may issue file handles.
        if !std::mem::take(&mut self.armed) || !(1..=MAX_DROP).contains(&paths.len()) {
            return Err("invalid_file".into());
        }
        self.expire();
        // A second Drop can arrive while the preceding IPC is still writing.
        // It cannot revoke the first batch's outstanding single-use handles.
        if self.batches.len() >= 4 {
            let index = self
                .batches
                .iter()
                .position(|b| b.destination.is_none())
                .ok_or("client_busy")?;
            self.batches.remove(index);
        }
        let files: Vec<_> = paths
            .iter()
            .map(|path| Grant::new(path.clone(), 300))
            .collect::<HostResult<_>>()?;
        let ids = files.iter().map(|g| g.id.clone()).collect();
        self.batches.push(DropBatch {
            files,
            destination: None,
        });
        Ok(ids)
    }

    fn take(&mut self, id: &str, destination: &Value) -> HostResult<PathBuf> {
        self.expire();
        for batch in &mut self.batches {
            if let Some(index) = batch.files.iter().position(|g| g.id == id) {
                if batch.destination.get_or_insert_with(|| destination.clone()) != destination {
                    batch.files.clear();
                    return Err("display_changed".into());
                }
                return Ok(batch.files.swap_remove(index).value);
            }
        }
        Err("expired_selection".into())
    }
}

fn receive_path(path: PathBuf) -> HostResult<PathBuf> {
    let stem = path
        .file_stem()
        .and_then(|s| s.to_str())
        .ok_or("invalid_file")?;
    let suffix = path
        .extension()
        .and_then(|s| s.to_str())
        .map(|s| format!(".{s}"))
        .unwrap_or_default();
    for n in 0..=1000 {
        let candidate = if n == 0 {
            path.clone()
        } else {
            // Follow the daemon's 180-byte limit for a shared filename.
            // Truncate only at UTF-8 character boundaries, preserving extension.
            let mut tail = format!(" ({n}){suffix}");
            let mut start = stem;
            if tail.len() >= 180 {
                start = path
                    .file_name()
                    .and_then(|s| s.to_str())
                    .ok_or("invalid_file")?;
                tail = format!(" ({n})");
            }
            let keep = start.floor_char_boundary((180 - tail.len()).min(start.len()));
            path.with_file_name(format!("{}{tail}", start[..keep].trim_end()))
        };
        match check_path(&candidate, true) {
            Ok(()) => return Ok(candidate),
            Err(e) if e == "destination_exists" => continue,
            Err(e) => return Err(e),
        }
    }
    Err("destination_exists".into())
}

#[derive(Default)]
pub struct Selections {
    mcp: mcp::Connections,
    preview: Mutex<Option<Grant<Preview>>>,
    undo: Mutex<Option<Grant<config::Undo>>>,
    dropped: Mutex<Drops>,
    staging: staging::Staging,
}

impl Selections {
    pub fn expire(&self) {
        self.mcp.expire();
        forget_expired(&self.preview);
        forget_expired(&self.undo);
        if let Ok(mut dropped) = self.dropped.lock() {
            dropped.expire()
        }
    }

    pub fn clear(&self) {
        self.mcp.clear();
        self.staging.close();
        if let Ok(mut preview) = self.preview.lock() {
            *preview = None;
        }
        if let Ok(mut undo) = self.undo.lock() {
            *undo = None;
        }
        if let Ok(mut dropped) = self.dropped.lock() {
            *dropped = Drops::default();
        }
    }

    pub fn drag(&self, window: &WebviewWindow, event: &DragDropEvent) {
        // An outgoing Shell drag can cross back into its source window. Do
        // not turn a staged copy into a fresh upload to that same device.
        if self.staging.outgoing() {
            if let Ok(mut slot) = self.dropped.lock() {
                slot.armed = false;
            }
            return;
        }
        let hovering = match event {
            DragDropEvent::Enter { paths, .. } => (1..=MAX_DROP).contains(&paths.len()),
            DragDropEvent::Drop { .. } | DragDropEvent::Leave => false,
            _ => return,
        };
        let _ = window.eval(format!(
            "window.dispatchEvent(new CustomEvent('naiwa-drag',{{detail:{hovering}}}))"
        ));
        let Ok(mut slot) = self.dropped.lock() else {
            return;
        };
        if let DragDropEvent::Drop { paths, .. } = event {
            if let Ok(ids) = slot.issue(paths) {
                // No path is interpolated. Nonces contain only hexadecimal digits.
                let detail = json!({"id":ids[0],"ids":ids});
                drop(slot);
                let _ = window.eval(format!(
                    "window.dispatchEvent(new CustomEvent('naiwa-drop',{{detail:{detail}}}))"
                ));
            }
        } else {
            slot.armed = hovering;
        }
    }

    pub fn execute(
        &self,
        window: &WebviewWindow,
        daemon: &Daemon,
        req: &Request,
    ) -> HostResult<Value> {
        use Request::*;
        match req {
            McpScan {}
            | McpVerify { .. }
            | McpPreview { .. }
            | McpWrite { .. }
            | McpUndo { .. } => self.mcp.execute(window, daemon, req),
            ConfigPreview { client, pick, .. } => {
                self.preview.lock().map_err(|_| "client_busy")?.take();
                let mut body = req.wire()?;
                let source = if *pick {
                    let path = platform::select(window, FileDialog::OpenCopy, "")?;
                    if !config::matches_client(*client, &path) {
                        return Err("invalid_file".into());
                    }
                    let original = read_copy(&path)?;
                    body["original"] = Value::String(original.clone());
                    Some((path, original))
                } else {
                    None
                };
                let mut reply = daemon.post(&body)?;
                let merged = match reply["merged"].take() {
                    Value::String(s) => s,
                    _ => return Err("invalid_daemon_response".into()),
                };
                let mut safe = projection::public(req, &reply, daemon.port)?;
                let expected = source
                    .as_ref()
                    .map_or("", |(_, original)| original.as_str());
                let changed = expected != merged;
                if safe["client"] != body["client"]
                    || safe["name"] != body["name"]
                    || safe["changed"] != changed
                    || !safe["diff"]
                        .as_str()
                        .is_some_and(|diff| diff.is_empty() != changed)
                {
                    return Err("invalid_daemon_response".into());
                }
                let grant = Grant::new(
                    Preview {
                        client: *client,
                        source,
                        merged,
                    },
                    300,
                )?;
                safe["id"] = json!(grant.id);
                safe["writable"] = json!(grant.value.writable());
                *self.preview.lock().map_err(|_| "client_busy")? = Some(grant);
                Ok(safe)
            }
            ConfigWrite { id, confirm: true } => {
                if !platform::recent_input(window) {
                    return Err("gesture_required".into());
                }
                let selected = redeem(&self.preview, id)?;
                let mut undo = self.undo.lock().map_err(|_| "client_busy")?;
                let grant = Grant {
                    id: nonce()?,
                    value: config::write(selected)?,
                    until: Instant::now() + Duration::from_secs(300),
                };
                let reply = json!({"backup":grant.id});
                *undo = Some(grant);
                Ok(reply)
            }
            ConfigRollback {
                backup,
                confirm: true,
            } => {
                if !platform::recent_input(window) {
                    return Err("gesture_required".into());
                }
                let undo = redeem(&self.undo, backup)?;
                config::rollback(undo)?;
                Ok(json!({"restored":true}))
            }
            GifSave { data } => gif::save(window, data),
            ConfigApply { id } => {
                let selected = redeem(&self.preview, id)?;
                let filename = match selected.client {
                    Client::Codex => "naiwa-codex-copy.toml",
                    Client::ClaudeCode => "naiwa-claude-code-copy.json",
                    Client::ClaudeDesktop => "naiwa-claude-desktop-copy.json",
                    Client::MuseCode => "naiwa-muse-code-copy.json",
                    Client::Cursor => "naiwa-cursor-copy.json",
                    Client::Dsh => "naiwa-dsh-copy.yaml",
                    Client::Agy => "naiwa-agy-copy.json",
                };
                let path = platform::select(window, FileDialog::SaveCopy, filename)?;
                let extension = path
                    .extension()
                    .and_then(|e| e.to_str())
                    .unwrap_or_default()
                    .to_ascii_lowercase();
                if !matches!(
                    extension.as_str(),
                    "json" | "jsonc" | "toml" | "yaml" | "yml"
                ) {
                    return Err("invalid_file".into());
                }
                check_path(&path, true)?;
                ask(
                    window,
                    "保存配置副本",
                    "新副本会保留原有设置和敏感内容。请妥善保存，已有文件不会被覆盖。",
                    "保存副本",
                )?;
                if let Some((original, source)) = selected.source {
                    if read_copy(&original)? != source {
                        return Err("source_changed".into());
                    }
                }
                save_new(&path, &selected.merged)?;
                Ok(json!({"created":true}))
            }
            FileStage(source) => {
                if !platform::recent_input(window) {
                    return Err("gesture_required".into());
                }
                if source.directory.is_none() {
                    ask(
                        window,
                        "准备拖出文件",
                        &format!(
                            "从 {} 取回已授权文件，暂存为 .bin 副本。请在 60 秒内拖到目标文件夹。",
                            source.device
                        ),
                        "取回文件",
                    )?;
                } else if !platform::primary_pressed(window) {
                    return Err("gesture_required".into());
                }
                let mut body = FilePull(source.clone()).wire()?;
                self.staging
                    .prepare(&source.bound(), source.name.as_deref(), |path| {
                        body["path"] =
                            Value::String(path.to_str().ok_or("invalid_file")?.to_owned());
                        let reply = daemon.post(&body)?;
                        if source.directory.is_some() && !platform::primary_pressed(window) {
                            return Err("native_cancelled".into());
                        }
                        reply["bytes"]
                            .as_u64()
                            .ok_or_else(|| "invalid_daemon_response".into())
                    })
            }
            FileDrag {
                id,
                device,
                isolated,
                epoch,
                stream,
                generation,
            } => {
                let bound = Bound {
                    device: device.clone(),
                    isolated: *isolated,
                    epoch: *epoch,
                    stream: stream.clone(),
                    generation: *generation,
                };
                self.staging.drag(id, &bound, |path| {
                    if !platform::primary_pressed(window) {
                        return Err("gesture_required".into());
                    }
                    if !bound.live(&daemon.post(&json!({"op":"status"}))?) {
                        return Err("display_changed".into());
                    }
                    platform::drag_copy(window, path.to_owned())
                })
            }
            FilePush { .. } | FilePull(_) => {
                let save = matches!(req, FilePull(_));
                let mut body = req.wire()?;
                let path = match req {
                    FilePush { id: Some(id), .. } => self
                        .dropped
                        .lock()
                        .map_err(|_| "client_busy")?
                        .take(id, &body)?,
                    FilePush { .. } => platform::select(window, FileDialog::Send, "")?,
                    FilePull(source) => receive_path(platform::select(
                        window,
                        FileDialog::Receive,
                        source.name.as_deref().unwrap_or_default(),
                    )?)?,
                    _ => return Err("invalid_local_request".into()),
                };
                check_path(&path, save)?;
                if body.get("directory").is_none() {
                    let verb = if save { "接收" } else { "发送" };
                    let mode = if daemon.demo {
                        "离线演示"
                    } else {
                        "已授权文件"
                    };
                    let device = body["device"].as_str().ok_or("invalid_arguments")?;
                    ask(
                        window,
                        &format!("{verb}单个文件"),
                        &format!("{mode} · {device}\n仅传输这次选择的文件，已有文件不会被覆盖。"),
                        verb,
                    )?;
                }
                body["path"] = Value::String(path.to_str().ok_or("invalid_file")?.to_string());
                let reply = daemon.post(&body)?;
                projection::public(req, &reply, daemon.port)
            }
            _ => Err("invalid_local_request".into()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn grants_are_single_use_and_expire() {
        let grant = Grant::new("test", 10).unwrap();
        let id = grant.id.clone();
        let slot = Mutex::new(Some(grant));
        assert!(redeem(&slot, "other").is_err());
        assert_eq!(redeem(&slot, &id).unwrap(), "test");
        assert!(redeem(&slot, &id).is_err());
        let old = Grant::new("test", 0).unwrap();
        let id = old.id.clone();
        assert!(redeem(&Mutex::new(Some(old)), &id).is_err());
    }
    #[test]
    fn local_offline_copy_preserves_bytes_and_rejects_overwrite() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("copy.toml");
        let text = "\u{FEFF}# local\r\nkeep=true\r\n";
        save_new(&path, text).unwrap();
        assert_eq!(read_copy(&path).unwrap(), text);
        assert!(save_new(&path, "replacement").is_err());
        assert_eq!(read_copy(&path).unwrap(), text);
        assert!(read_copy(&dir.path().join("nonexistent/../copy.toml")).is_err());
    }

    #[test]
    fn batch_drop_is_ordered_single_use_and_repeated_platform_events_are_ignored() {
        let mut batch = Drops {
            armed: true,
            ..Default::default()
        };
        let paths = [PathBuf::from("a"), PathBuf::from("b")];
        let ids = batch.issue(&paths).unwrap();
        assert_eq!(ids.len(), 2);
        assert!(batch.issue(&paths).is_err());
        let dest = json!({"device":"demo-1","directory":"/sdcard/Download","generation":2});
        assert_eq!(batch.take(&ids[0], &dest).unwrap(), paths[0]);
        assert!(batch.take(&ids[0], &dest).is_err());
        assert_eq!(batch.take(&ids[1], &dest).unwrap(), paths[1]);
        batch.armed = true;
        let ids = batch.issue(&paths).unwrap();
        batch.batches[0].files[0].until = Instant::now();
        assert!(batch.take(&ids[0], &dest).is_err());
        batch.armed = true;
        let ids = batch.issue(&paths).unwrap();
        assert_eq!(batch.take(&ids[0], &dest).unwrap(), paths[0]);
        let mut changed = dest.clone();
        changed["directory"] = json!("/sdcard/DCIM");
        assert_eq!(
            batch.take(&ids[1], &changed).unwrap_err(),
            "display_changed"
        );
        assert!(batch.take(&ids[1], &dest).is_err());
    }

    #[test]
    fn another_drop_during_large_send_cannot_redirect_or_interrupt_active_batch() {
        let mut d = Drops {
            armed: true,
            ..Default::default()
        };
        let paths = [PathBuf::from("a"), PathBuf::from("b")];
        let first = d.issue(&paths).unwrap();
        let dest = json!({"device":"demo-1","directory":"/sdcard/DCIM","generation":1});
        assert_eq!(d.take(&first[0], &dest).unwrap(), paths[0]);
        for _ in 0..12 {
            d.armed = true;
            d.issue(&paths).unwrap();
        }
        assert_eq!(d.batches.len(), 4);
        assert_eq!(d.take(&first[1], &dest).unwrap(), paths[1]);
        assert!(d.take(&first[1], &dest).is_err());
    }

    #[test]
    fn pulls_pick_the_next_unused_local_name() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("笔记.txt");
        fs::write(&path, "existing").unwrap();
        fs::write(dir.path().join("笔记 (1).txt"), "older").unwrap();
        assert_eq!(
            receive_path(path.clone()).unwrap(),
            dir.path().join("笔记 (2).txt")
        );
        assert_eq!(fs::read(path).unwrap(), b"existing");
        let long = dir.path().join(format!("{}.txt", "叶".repeat(58)));
        fs::write(&long, "existing").unwrap();
        assert_eq!(
            receive_path(long).unwrap(),
            dir.path().join(format!("{} (1).txt", "叶".repeat(57)))
        );
    }
}
