// SPDX-License-Identifier: Apache-2.0
//! A staged transfer is a single, native-owned copy of a file authorized on the phone.
//! Keep successful drags alive briefly for asynchronous copy targets. Never move, execute,
//! publish the path to a webview, or retain a file after exit.
use super::*;
use crate::commands::Bound;
use std::{
    fs::File,
    sync::atomic::{AtomicBool, Ordering},
    sync::{Arc, Condvar},
};

const NAME: &str = "NaiWa-received.bin";
const DRAG_SECS: u64 = 60;
const COPY_SECS: u64 = 30;

struct Staged {
    // Drop the shared-read-only file handle before removing its directory.
    _file: File,
    directory: tempfile::TempDir,
    name: String,
    owner: Bound,
}

fn staging_name(name: Option<&str>) -> HostResult<&str> {
    let Some(name) = name else { return Ok(NAME) };
    if !crate::commands::portable_name(name) {
        return Err("invalid_file".into());
    }
    // Shell link and namespace objects must not resolve a target during a drag.
    let extension = Path::new(name)
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or_default()
        .to_ascii_lowercase();
    if matches!(
        extension.as_str(),
        "lnk" | "url" | "scf" | "website" | "library-ms" | "search-ms"
    ) {
        return Ok(NAME);
    }
    Ok(name)
}

// An OLE source cannot inspect or reserve the receiving program's path.
// Give each outbound copy a distinct name before the Shell sees it. Keep a
// short extension and truncate the stem on a UTF-8 boundary when needed.
fn drag_name(source: Option<&str>) -> HostResult<String> {
    let path = Path::new(staging_name(source)?);
    let stem = path
        .file_stem()
        .and_then(|v| v.to_str())
        .ok_or("invalid_file")?;
    let ext = match path.extension().and_then(|v| v.to_str()) {
        Some(v) if v.len() <= 32 => format!(".{v}"),
        Some(_) => ".bin".to_string(),
        None => String::new(),
    };
    // Independent of the one-shot IPC grant. Never put a grant in a file name.
    let tag = nonce()?;
    let suffix = format!(" ({}){ext}", &tag[..16]);
    let keep = stem.floor_char_boundary((180 - suffix.len()).min(stem.len()));
    let name = format!("{}{suffix}", stem[..keep].trim_end());
    if !crate::commands::portable_name(&name) {
        return Err("invalid_file".into());
    }
    Ok(name)
}

#[derive(Default)]
struct Pending {
    // A phone-granted one-shot share cannot be recreated automatically.
    // Preparing an ordinary folder drag must not evict it.
    single: Option<Grant<Staged>>,
    folder: Option<Grant<Staged>>,
    copying: Vec<(Instant, Staged)>,
    closed: bool,
    armed: bool,
}

impl Pending {
    fn expire(&mut self, now: Instant) {
        self.single.take_if(|v| v.until <= now);
        self.folder.take_if(|v| v.until <= now);
        self.copying.retain(|(until, _)| *until > now);
    }

    fn next_deadline(&self) -> Option<Instant> {
        self.single
            .iter()
            .chain(self.folder.iter())
            .map(|g| g.until)
            .chain(self.copying.iter().map(|(until, _)| *until))
            .min()
    }
}

#[derive(Default)]
pub struct Staging {
    state: Arc<Mutex<Pending>>,
    changed: Arc<Condvar>,
    outgoing: AtomicBool,
}

struct Sending<'a>(&'a AtomicBool);

impl Drop for Sending<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::Release);
    }
}

impl Drop for Staging {
    fn drop(&mut self) {
        self.close();
    }
}

impl Staging {
    pub fn outgoing(&self) -> bool {
        self.outgoing.load(Ordering::Acquire)
    }

    pub fn close(&self) {
        let mut state = self.state.lock().unwrap_or_else(|e| e.into_inner());
        state.closed = true;
        state.single = None;
        state.folder = None;
        state.copying.clear();
        self.changed.notify_one();
    }

    fn arm(&self, pending: &mut Pending) -> HostResult<()> {
        // One deadline waiter covers a whole burst of transfers. It exits when
        // no files remain, even if the renderer is minimized and never polls.
        if pending.armed {
            self.changed.notify_one();
            return Ok(());
        }
        let shared = self.state.clone();
        let changed = self.changed.clone();
        std::thread::Builder::new()
            .name("file-expiry".to_owned())
            .spawn(move || {
                let mut state = shared.lock().unwrap_or_else(|e| e.into_inner());
                while !state.closed {
                    let now = Instant::now();
                    state.expire(now);
                    let Some(deadline) = state.next_deadline() else {
                        break;
                    };
                    (state, _) = changed
                        .wait_timeout(state, deadline.saturating_duration_since(now))
                        .unwrap_or_else(|e| e.into_inner());
                }
                state.armed = false;
            })
            .map_err(|_| "client_busy")?;
        pending.armed = true;
        Ok(())
    }

    pub fn prepare(
        &self,
        owner: &Bound,
        source: Option<&str>,
        receive: impl FnOnce(&Path) -> HostResult<u64>,
    ) -> HostResult<Value> {
        let directory = tempfile::Builder::new()
            .prefix("naiwa-transfer-")
            .tempdir()
            .map_err(|_| "invalid_file")?;
        let name = drag_name(source)?;
        let path = directory.path().join(&name);
        check_path(&path, true)?;
        let count = receive(&path)?;
        check_path(&path, false)?;
        let mut options = File::options();
        options.read(true);
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            options.share_mode(1); // FILE_SHARE_READ, deny writers and replacement
        }
        let file = options.open(&path).map_err(|_| "invalid_file")?;
        if count == 0 || file.metadata().map_err(|_| "invalid_file")?.len() != count {
            return Err("invalid_file".into());
        }
        let grant = Grant::new(
            Staged {
                _file: file,
                directory,
                name: name.to_owned(),
                owner: owner.clone(),
            },
            DRAG_SECS,
        )?;
        let mut response = json!({"id":grant.id,"bytes":count});
        if source.is_some() {
            response["name"] = json!(name);
        }
        let mut state = self.state.lock().map_err(|_| "client_busy")?;
        if state.closed {
            return Err("bad_window".into());
        }
        self.arm(&mut state)?;
        if source.is_some() {
            state.folder = Some(grant);
        } else {
            state.single = Some(grant);
        }
        Ok(response)
    }

    pub fn drag(
        &self,
        id: &str,
        owner: &Bound,
        send: impl FnOnce(&Path) -> HostResult<bool>,
    ) -> HostResult<Value> {
        let file = {
            let mut state = self.state.lock().map_err(|_| "client_busy")?;
            state.expire(Instant::now());
            let file = state
                .single
                .take_if(|v| v.id == id)
                .or_else(|| state.folder.take_if(|v| v.id == id))
                .ok_or("expired_selection")?
                .value;
            self.changed.notify_one();
            file
        };
        if file.owner != *owner {
            return Err("display_changed".into());
        }
        let path = file.directory.path().join(&file.name);
        check_path(&path, false)?;
        let dropped = {
            if self.outgoing.swap(true, Ordering::AcqRel) {
                return Err("client_busy".into());
            }
            let _sending = Sending(&self.outgoing);
            send(&path)?
        };
        if dropped {
            let mut state = self.state.lock().map_err(|_| "client_busy")?;
            let deadline = Instant::now() + Duration::from_secs(COPY_SECS);
            if !state.closed && self.arm(&mut state).is_ok() {
                state.copying.push((deadline, file));
            }
        }
        Ok(json!({"dropped":dropped}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bound() -> Bound {
        Bound {
            device: "demo-a".into(),
            isolated: true,
            epoch: 4,
            stream: "screen".into(),
            generation: 9,
        }
    }

    fn staged(stage: &Staging) -> (String, PathBuf) {
        let mut path = PathBuf::new();
        let data = stage
            .prepare(&bound(), None, |p| {
                path = p.to_owned();
                fs::write(p, b"demo").unwrap();
                Ok(4)
            })
            .unwrap();
        let id = data["id"].as_str().unwrap().to_owned();
        assert_eq!(data, json!({"id":id,"bytes":4}));
        assert!(path.is_file());
        (id, path)
    }

    #[test]
    fn abort_or_switch_cleans_up_and_cannot_replay() {
        let stage = Staging::default();
        let (id, path) = staged(&stage);
        let mut different = bound();
        different.generation += 1;
        assert!(stage.drag(&id, &different, |_| panic!()).is_err());
        assert!(!path.exists());
        assert!(stage.drag(&id, &bound(), |_| panic!()).is_err());

        let (id, path) = staged(&stage);
        let result = stage
            .drag(&id, &bound(), |p| {
                assert_eq!(fs::read(p).unwrap(), b"demo");
                Ok(false)
            })
            .unwrap();
        assert_eq!(result, json!({"dropped":false}));
        assert!(!path.exists());
    }

    #[test]
    fn transfer_failure_expiry_and_exit_release_temporary_files() {
        let stage = Staging::default();
        let mut failed = PathBuf::new();
        assert!(stage
            .prepare(&bound(), None, |p| {
                failed = p.to_owned();
                fs::write(p, b"discard").unwrap();
                Err("transfer_cancelled".into())
            })
            .is_err());
        assert!(!failed.exists());
        let (id, path) = staged(&stage);
        stage
            .state
            .lock()
            .unwrap()
            .expire(Instant::now() + Duration::from_secs(DRAG_SECS + 1));
        assert!(!path.exists());
        assert!(stage.drag(&id, &bound(), |_| panic!()).is_err());

        let (id, path) = staged(&stage);
        let r = stage.drag(&id, &bound(), |_| Ok(true)).unwrap();
        assert_eq!(r, json!({"dropped":true}));
        assert!(path.is_file());
        assert!(stage.drag(&id, &bound(), |_| panic!()).is_err());
        let (_, pending) = staged(&stage);
        stage.close();
        assert!(!path.exists());
        assert!(!pending.exists());
    }

    #[test]
    fn drag_preserves_documents_without_resolving_shell_targets() {
        assert_eq!(staging_name(Some("操作清单.csv")).unwrap(), "操作清单.csv");
        assert_eq!(staging_name(Some("link.Lnk")).unwrap(), NAME);
        assert!(staging_name(Some("../x")).is_err());
        let stage = Staging::default();
        let (single, held) = staged(&stage);
        let value = stage
            .prepare(&bound(), Some("课堂笔记.txt"), |p| {
                fs::write(p, b"demo").unwrap();
                Ok(4)
            })
            .unwrap();
        let name = value["name"].as_str().unwrap();
        assert!(name.starts_with("课堂笔记 (") && name.ends_with(").txt"));
        assert_ne!(name, drag_name(Some("课堂笔记.txt")).unwrap());
        assert!(held.is_file());
        stage
            .drag(value["id"].as_str().unwrap(), &bound(), |p| {
                assert_eq!(p.file_name().unwrap(), name);
                assert!(stage.outgoing());
                Ok(false)
            })
            .unwrap();
        assert!(!stage.outgoing());
        stage
            .drag(&single, &bound(), |p| {
                assert_eq!(held, p);
                assert!(stage.outgoing());
                Err("native_cancelled".into())
            })
            .unwrap_err();
        assert!(!stage.outgoing());
        assert!(!held.exists());
    }

    #[test]
    fn outbound_names_are_bounded_distinct_and_safe() {
        let long = format!("{}.txt", "星".repeat(58));
        for source in [
            None,
            Some("无扩展名"),
            Some("memo.tar.gz"),
            Some("link.url"),
            Some(long.as_str()),
        ] {
            let name = drag_name(source).unwrap();
            assert!(crate::commands::portable_name(&name));
            assert_ne!(name, drag_name(source).unwrap());
            if source.is_none() || source == Some("link.url") {
                assert!(name.starts_with("NaiWa-received (") && name.ends_with(").bin"));
            }
        }
    }

    #[cfg(windows)]
    #[test]
    fn folder_drag_shell_recipient_can_copy_two_unicode_files_without_replacing_a_third() {
        let stage = Staging::default();
        let destination = tempfile::tempdir().unwrap();
        let original = "课堂笔记（课后）.txt";
        let existing = destination.path().join(original);
        fs::write(&existing, b"original").unwrap();
        let mut sources = Vec::new();
        for text in ["清晨 · 第一份\n", "夜间 · 第二份\n"] {
            let grant = stage
                .prepare(&bound(), Some(original), |p| {
                    fs::write(p, text.as_bytes()).unwrap();
                    Ok(text.len() as u64)
                })
                .unwrap();
            let id = grant["id"].as_str().unwrap();
            let result = stage
                .drag(id, &bound(), |p| {
                    let source = platform::read_shell_drop(p);
                    assert_eq!(
                        fs::canonicalize(&source).unwrap(),
                        fs::canonicalize(p).unwrap()
                    );
                    sources.push(source);
                    Ok(true)
                })
                .unwrap();
            assert_eq!(result, json!({"dropped":true}));
            assert!(stage.drag(id, &bound(), |_| panic!()).is_err());
            // A target may open the source after the drop call has returned.
            let source = sources.last().unwrap();
            let name = source.file_name().unwrap();
            assert!(name.to_str().unwrap().starts_with("课堂笔记（课后） ("));
            let copy = destination.path().join(name);
            assert!(!copy.exists());
            fs::copy(source, &copy).unwrap();
            assert_eq!(fs::read(copy).unwrap(), text.as_bytes());
        }
        assert_eq!(fs::read(&existing).unwrap(), b"original");
        assert_eq!(fs::read_dir(destination.path()).unwrap().count(), 3);
        stage.close();
        assert!(sources.iter().all(|p| !p.exists()));
    }
}
