// SPDX-License-Identifier: Apache-2.0
//! Own the long-lived daemon, its support channel and isolated demo directory.
//! No daemon discovery, generic HTTP client, proxies, redirects, request retries or shell.
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    env,
    ffi::OsString,
    io::{BufRead, BufReader, Read, Write},
    net::{Ipv4Addr, Shutdown, SocketAddr, TcpStream},
    path::PathBuf,
    process::{Command, Stdio},
    sync::{mpsc, Mutex},
    thread,
    time::{Duration, Instant},
};
use tempfile::TempDir;

use crate::HostResult;

mod process;
mod stdio;
use process::Process;
pub(crate) use stdio::StdioProbe;

pub fn nonce() -> HostResult<String> {
    let mut bytes = [0; 32];
    getrandom::fill(&mut bytes).map_err(|_| "random_unavailable")?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

pub struct Launch {
    pub demo: bool,
    pub isolated_demo: bool,
    executable: PathBuf,
    entry: Option<PathBuf>,
    args: Vec<OsString>,
}

fn trusted_file(path: OsString) -> HostResult<PathBuf> {
    let path = PathBuf::from(path);
    if !path.is_absolute() || !path.is_file() {
        return Err("invalid_launcher_path".into());
    }
    Ok(path)
}

impl Launch {
    // A packaged installation has its own interpreter and device tools. Resolve everything
    // beside the host even from a shortcut, without consulting PATH or the working directory.
    pub fn desktop(
        root: &std::path::Path,
        raw: impl Iterator<Item = OsString>,
    ) -> HostResult<Self> {
        if !root.join("runtime").exists() && !root.join("app/run.py").exists() {
            return Self::read(raw);
        }
        let mut args = vec![
            "--python".into(),
            root.join("runtime/python.exe").into_os_string(),
            "--source".into(),
            root.join("app/run.py").into_os_string(),
        ];
        let options: Vec<_> = raw.collect();
        if options.iter().any(|a| {
            matches!(
                a.to_str(),
                Some("--python" | "--source" | "--adb" | "--server")
            )
        }) {
            return Err("invalid_launcher_argument".into());
        }
        if !options.iter().any(|v| v == "--demo") {
            args.extend([
                "--real".into(),
                "--adb".into(),
                root.join("usb/adb.exe").into_os_string(),
                "--server".into(),
                root.join("usb/scrcpy-server-v5.2").into_os_string(),
            ]);
        }
        Self::read(args.into_iter().chain(options))
    }

    pub fn read(raw: impl Iterator<Item = OsString>) -> HostResult<Self> {
        let mut demo = true;
        let mut explicit_demo = false;
        let mut demo_flag = false;
        let mut isolated_demo = false;
        let mut python = None;
        let mut entry = None;
        let mut remote_port = false;
        let mut remote_host = false;
        let mut args = vec![];
        let mut raw = raw.peekable();
        while let Some(arg) = raw.next() {
            let mut next = || raw.next().ok_or("missing_argument");
            match arg.to_str() {
                Some("--python") if python.is_none() => python = Some(trusted_file(next()?)?),
                Some("--source") if entry.is_none() => {
                    let file = trusted_file(next()?)?;
                    if file.file_name().is_none_or(|s| s != "run.py")
                        || !file.with_file_name("naiwa").join("cli.py").is_file()
                    {
                        return Err("invalid_launcher_path".into());
                    }
                    entry = Some(file);
                }
                Some("--demo") => {
                    demo_flag = true;
                    explicit_demo = true;
                }
                Some("--demo-motion") => explicit_demo = true,
                Some("--isolated-demo") if !isolated_demo => isolated_demo = true,
                Some("--real") => demo = false,
                Some("--server" | "--companion" | "--adb") => {
                    args.push(arg);
                    args.push(trusted_file(next()?)?.into_os_string());
                }
                Some("--companion-only") => args.push(arg),
                Some("--remote-port") if !remote_port => {
                    let value = next()?;
                    if value
                        .to_str()
                        .and_then(|v| v.parse::<u16>().ok())
                        .is_none_or(|p| p < 1024)
                    {
                        return Err("invalid_launcher_argument".into());
                    }
                    remote_port = true;
                    args.extend([arg, value]);
                }
                Some("--remote-host") if !remote_host => {
                    let value = next()?;
                    if !value.to_str().is_some_and(|v| {
                        v.len() <= 253
                            && v.contains('.')
                            && v.split('.').all(|part| {
                                (1..=63).contains(&part.len())
                                    && !part.starts_with('-')
                                    && !part.ends_with('-')
                                    && part.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
                            })
                    }) {
                        return Err("invalid_launcher_argument".into());
                    }
                    remote_host = true;
                    args.extend([arg, value]);
                }
                Some("--disable-tool") => {
                    let value = next()?;
                    if !value.to_str().is_some_and(|v| {
                        v.starts_with("phone_")
                            && v.len() <= 80
                            && v.bytes().all(|b| b.is_ascii_lowercase() || b == b'_')
                    }) {
                        return Err("invalid_launcher_argument".into());
                    }
                    args.extend([arg, value]);
                }
                _ => return Err("invalid_launcher_argument".into()),
            }
        }
        if python.is_some() != entry.is_some()
            || (remote_host && !remote_port)
            || (demo && !args.is_empty())
            || (!demo && explicit_demo)
            || (isolated_demo && (!demo || !demo_flag))
        {
            return Err("conflicting_arguments".into());
        }
        if demo {
            args.extend(["--demo", "--demo-count", "4", "--demo-motion"].map(OsString::from));
        }
        let executable = match python {
            Some(path) => path,
            None => {
                let env_path = env::var_os("PATH").ok_or("launcher_required")?;
                env::split_paths(&env_path)
                    .filter(|p| p.is_absolute())
                    .map(|p| {
                        p.join(if cfg!(windows) {
                            "naiwa-phone.exe"
                        } else {
                            "naiwa-phone"
                        })
                    })
                    .find(|p| p.is_file())
                    .ok_or("launcher_required")?
            }
        };
        Ok(Self {
            demo,
            isolated_demo,
            executable,
            entry,
            args,
        })
    }
}

fn announced_port(line: &str, demo: bool) -> Option<u16> {
    let mode = if demo {
        "offline demo"
    } else {
        "local devices"
    };
    let port = line
        .trim_end_matches(['\r', '\n'])
        .strip_prefix("NaiWa Phone · http://127.0.0.1:")?
        .strip_suffix(&format!("/mcp · {mode}"))?;
    if !port.bytes().all(|c| c.is_ascii_digit()) {
        return None;
    }
    port.parse().ok().filter(|p| *p > 0)
}

// One private pipe remains open for the lifetime of the parent. EOF is a graceful shutdown.
// Fallback is restricted to the exact process object we created, never a PID search.
fn shutdown(mut task: Process) {
    let child = &mut task.child;
    drop(child.stdin.take());
    let end = Instant::now() + Duration::from_secs(5);
    while Instant::now() < end {
        if let Ok(Some(_)) = child.try_wait() {
            return;
        }
        thread::sleep(Duration::from_millis(25));
    }
    let _ = child.kill();
    let _ = child.wait();
}

// A dedicated, one-way wake-up signal. This channel cannot select a device,
// carry a decision or issue commands. The renderer refreshes trusted status.
fn review_signals(mut pipe: impl Read, mut wake: impl FnMut()) {
    let mut signal = [0];
    while pipe.read_exact(&mut signal).is_ok() {
        if signal == [b'R'] {
            wake();
        }
    }
}

struct Owner {
    child: Option<Process>,
    active: HashMap<u64, TcpStream>,
    revocations: HashMap<u64, TcpStream>,
    runtime: Option<TempDir>,
    next: u64,
}

impl Owner {
    fn register(&mut self, op: &str, socket: &TcpStream) -> HostResult<u64> {
        // Neither status, resume, approvals nor ordinary input can consume
        // the two slots reserved for simultaneous F8s from sibling windows.
        let (requests, limit) = if op == "takeover" {
            (&mut self.revocations, 2)
        } else {
            (&mut self.active, 16)
        };
        if requests.len() >= limit {
            return Err("client_busy".into());
        }
        self.next = self.next.wrapping_add(1);
        requests.insert(
            self.next,
            socket.try_clone().map_err(|_| "lost_connection")?,
        );
        Ok(self.next)
    }

    fn finish(&mut self, tag: u64) {
        self.active.remove(&tag);
        self.revocations.remove(&tag);
    }
}

pub struct Daemon {
    pub demo: bool,
    pub port: u16,
    pub(crate) stdio: StdioProbe,
    token: String,
    owner: Mutex<Owner>,
}

impl Daemon {
    // Called once on the single-threaded startup path, before any webview is created.
    pub fn start(settings: Launch) -> HostResult<Self> {
        let demo = settings.demo;
        let mut command = Command::new(&settings.executable);
        if let Some(entry) = &settings.entry {
            command.args(["-I", "-B", "-X", "utf8"]).arg(entry);
        }
        command.args(["serve", "--parent-stdin", "--no-console", "--port", "0"]);
        command.args(&settings.args);
        let runtime = if demo {
            let dir = tempfile::Builder::new()
                .prefix("naiwa-demo-")
                .tempdir()
                .map_err(|_| "runtime_unavailable")?;
            command.arg("--runtime-dir").arg(dir.path());
            Some(dir)
        } else {
            None
        };
        // Remove inherited authority before creating WebView2. Only the daemon receives
        // a fresh desktop capability and any explicitly supplied companion keys.
        let remote = !demo && settings.args.iter().any(|v| v == "--remote-port");
        for (name, value) in env::vars_os() {
            let key = name.to_string_lossy().to_ascii_uppercase();
            if (key.starts_with("NAIWA_KEY_") && !demo) || (remote && key == "NAIWA_REMOTE_TOKEN") {
                command.env(&name, value);
            }
            if key.starts_with("NAIWA_KEY_")
                || key == "NAIWA_REMOTE_TOKEN"
                || key == "NAIWA_DESKTOP_TOKEN"
                || key == "NAIWA_MCP_TOKEN"
                // Ignore inherited WebView2 launch, debugger, browser and profile overrides.
                || key.starts_with("WEBVIEW2_")
            {
                env::remove_var(name);
            }
        }
        let token = nonce()?;
        command
            .env("NAIWA_DESKTOP_TOKEN", &token)
            .env_remove("NAIWA_MCP_TOKEN")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000); // CREATE_NO_WINDOW
        }
        let mut task = Process::spawn(&mut command).map_err(|_| "daemon_start_failed")?;
        let stderr = task.child.stderr.take().expect("piped stderr");
        let (tx, rx) = mpsc::sync_channel(1);
        thread::spawn(move || {
            let mut reader = BufReader::new(stderr);
            let mut first = String::new();
            let port = (&mut reader)
                .take(512)
                .read_line(&mut first)
                .ok()
                .and_then(|_| announced_port(&first, demo));
            let _ = tx.send(port);
            // Do not log arbitrary paths, device data or stderr text.
            let _ = std::io::copy(&mut reader, &mut std::io::sink());
        });
        let Some(port) = rx.recv_timeout(Duration::from_secs(20)).ok().flatten() else {
            shutdown(task);
            return Err("daemon_not_ready".into());
        };
        let daemon = Self {
            demo,
            port,
            stdio: StdioProbe::new(settings.executable, settings.entry),
            token,
            owner: Mutex::new(Owner {
                child: Some(task),
                active: HashMap::new(),
                revocations: HashMap::new(),
                runtime,
                next: 0,
            }),
        };
        daemon.post(&json!({"op":"status"}))?;
        Ok(daemon)
    }

    pub fn watch_reviews(&self, wake: impl FnMut() + Send + 'static) -> HostResult<()> {
        let pipe = self
            .owner
            .lock()
            .map_err(|_| "lost_connection")?
            .child
            .as_mut()
            .and_then(|task| task.child.stdout.take())
            .ok_or("lost_connection")?;
        thread::Builder::new()
            .name("naiwa-review".into())
            .spawn(move || review_signals(pipe, wake))
            .map_err(|_| "runtime_unavailable")?;
        Ok(())
    }

    pub fn close(&self) {
        let (child, runtime) = {
            let mut owner = self.owner.lock().unwrap_or_else(|e| e.into_inner());
            for (_, tcp) in owner.active.drain() {
                let _ = tcp.shutdown(Shutdown::Both);
            }
            for (_, tcp) in owner.revocations.drain() {
                let _ = tcp.shutdown(Shutdown::Both);
            }
            (owner.child.take(), owner.runtime.take())
        };
        if let Some(child) = child {
            shutdown(child)
        }
        drop(runtime);
    }

    #[cfg(all(test, windows, feature = "webview-test"))]
    pub fn demo_runtime(&self) -> PathBuf {
        self.owner
            .lock()
            .unwrap()
            .runtime
            .as_ref()
            .unwrap()
            .path()
            .to_owned()
    }

    pub fn post(&self, data: &Value) -> HostResult<Value> {
        let body = serde_json::to_vec(data).map_err(|_| "invalid_arguments")?;
        if body.len() > 131072 {
            return Err("request_too_large".into());
        }
        let address = SocketAddr::from((Ipv4Addr::LOCALHOST, self.port));
        let mut socket = TcpStream::connect_timeout(&address, Duration::from_secs(2))
            .map_err(|_| "lost_connection")?;
        let op = data["op"].as_str().unwrap_or_default();
        let tag = {
            // Check ownership after connecting. A reused port must never receive a capability.
            let mut owner = self.owner.lock().map_err(|_| "lost_connection")?;
            let task = owner.child.as_mut().ok_or("lost_connection")?;
            if task
                .child
                .try_wait()
                .map_err(|_| "lost_connection")?
                .is_some()
            {
                return Err("lost_connection".into());
            }
            owner.register(op, &socket)?
        };
        let result = self.exchange(&mut socket, &body, op);
        if let Ok(mut owner) = self.owner.lock() {
            owner.finish(tag);
        }
        result
    }

    fn exchange(&self, socket: &mut TcpStream, body: &[u8], op: &str) -> HostResult<Value> {
        let timeout = match op {
            "file_pull" | "file_push" => 180,
            "install_companion" => 90,
            "open" | "open_app" | "checkup" | "devices" | "file_list" | "apps"
            | "stop_wireless" | "playbook_start" => 40,
            "status" => 5,
            _ => 15,
        };
        socket.set_nodelay(true).map_err(|_| "lost_connection")?;
        socket
            .set_write_timeout(Some(Duration::from_secs(5)))
            .map_err(|_| "lost_connection")?;
        socket
            .set_read_timeout(Some(Duration::from_secs(timeout)))
            .map_err(|_| "lost_connection")?;
        let mut request = format!(
            "POST /v1/desktop HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nAuthorization: Bearer {}\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: {}\r\n\r\n",
            self.port, self.token, body.len()
        ).into_bytes();
        request.extend_from_slice(body);
        let uncertain = match op {
            "install_companion" => "companion_install_unknown",
            "input" | "open_app" | "file_push" | "file_pull" | "stop_wireless" => {
                "dispatch_outcome_unknown"
            }
            _ => "lost_connection",
        };
        socket.write_all(&request).map_err(|_| uncertain)?;
        let mut reply = Vec::with_capacity(4096);
        socket
            .take(MAX_REPLY + 1)
            .read_to_end(&mut reply)
            .map_err(|_| uncertain)?;
        decode_http(&reply).map_err(|error| {
            if op == "stop_wireless"
                && matches!(
                    error.as_str(),
                    "invalid_daemon_response" | "lost_connection"
                )
            {
                uncertain.into()
            } else {
                error
            }
        })
    }
}

impl Drop for Daemon {
    fn drop(&mut self) {
        self.close()
    }
}

const MAX_REPLY: u64 = 4 * 1024 * 1024;

// The local daemon emits single, uncompressed, length-delimited JSON objects.
fn decode_http(raw: &[u8]) -> HostResult<Value> {
    let bad = "invalid_daemon_response";
    if raw.len() as u64 > MAX_REPLY {
        return Err(bad.into());
    }
    let split = raw
        .windows(4)
        .take(16_384)
        .position(|a| a == b"\r\n\r\n")
        .ok_or(bad)?;
    let mut headers = std::str::from_utf8(&raw[..split])
        .map_err(|_| bad)?
        .split("\r\n");
    let mut start = headers.next().ok_or(bad)?.split_whitespace();
    if start.next() != Some("HTTP/1.1") {
        return Err(bad.into());
    }
    let status = start.next().ok_or(bad)?;
    if !matches!(status, "200" | "400" | "409") {
        return Err("lost_connection".into());
    }
    let mut length: Option<usize> = None;
    let mut json = false;
    for header in headers {
        let (key, value) = header.split_once(':').ok_or(bad)?;
        match key.to_ascii_lowercase().as_str() {
            "content-type" if !json && value.trim().eq_ignore_ascii_case("application/json") => {
                json = true
            }
            "content-length" if length.is_none() => {
                length = Some(value.trim().parse().map_err(|_| bad)?)
            }
            "content-type" | "content-length" | "content-encoding" | "transfer-encoding" => {
                return Err(bad.into())
            }
            _ => {}
        }
    }
    let body = &raw[split + 4..];
    if !json || length != Some(body.len()) {
        return Err(bad.into());
    }
    let object: Value = serde_json::from_slice(body).map_err(|_| bad)?;
    if status != "200" {
        let code = object["error"]
            .as_str()
            .filter(|s| {
                !s.is_empty()
                    && s.len() <= 64
                    && s.bytes().all(|b| b == b'_' || b.is_ascii_lowercase())
            })
            .unwrap_or(bad);
        return Err(code.into());
    }
    if !object.is_object() {
        return Err(bad.into());
    }
    Ok(object)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saturated_normal_requests_leave_two_revocation_slots() {
        let listener = std::net::TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let socket = TcpStream::connect(listener.local_addr().unwrap()).unwrap();
        let _peer = listener.accept().unwrap();
        let owner = Mutex::new(Owner {
            child: None,
            active: HashMap::new(),
            revocations: HashMap::new(),
            runtime: None,
            next: 0,
        });
        let barrier = std::sync::Barrier::new(2);
        thread::scope(|scope| {
            scope.spawn(|| {
                for _ in 0..16 {
                    owner.lock().unwrap().register("status", &socket).unwrap();
                }
                barrier.wait();
            });
            barrier.wait();
            let mut guard = owner.lock().unwrap();
            assert_eq!(
                guard.register("resume", &socket).unwrap_err(),
                "client_busy"
            );
            let first = guard.register("takeover", &socket).unwrap();
            guard.register("takeover", &socket).unwrap();
            assert_eq!(
                guard.register("takeover", &socket).unwrap_err(),
                "client_busy"
            );
            guard.finish(first);
            guard.register("takeover", &socket).unwrap();
            assert_eq!(guard.active.len(), 16);
        });
    }

    #[test]
    fn only_review_markers_wake_the_window_and_eof_ends_the_listener() {
        let mut wakes = 0;
        review_signals(&b"approve\x00Rquit\nR"[..], || wakes += 1);
        assert_eq!(wakes, 2);
        review_signals(std::io::empty(), || wakes += 1);
        assert_eq!(wakes, 2);
    }

    #[test]
    fn check_child_and_loopback_identity_before_trust() {
        let hello = "NaiWa Phone · http://127.0.0.1:43812/mcp · offline demo\r\n";
        assert_eq!(announced_port(hello, true), Some(43812));
        for bad in [
            hello.replace("127.0.0.1", "localhost"),
            hello.replace("43812", "0"),
            hello.replace("43812", "999999"),
            hello.replace("43812", "400/?x"),
        ] {
            assert_eq!(announced_port(&bad, true), None);
        }
        assert_eq!(announced_port(hello, false), None);
        assert!(Launch::read(["--demo", "--real"].map(OsString::from).into_iter()).is_err());
        assert!(Launch::read(
            ["--isolated-demo", "--real"]
                .map(OsString::from)
                .into_iter()
        )
        .is_err());
        assert!(Launch::read(["--isolated-demo"].map(OsString::from).into_iter()).is_err());
        assert!(Launch::read(
            ["--isolated-demo", "--demo-motion"]
                .map(OsString::from)
                .into_iter()
        )
        .is_err());
        assert!(Launch::read(["--port", "29"].map(OsString::from).into_iter()).is_err());
    }

    #[test]
    fn packaged_paths_are_local_and_demos_never_use_adb() {
        let dir = tempfile::Builder::new()
            .prefix("NaiWa test ")
            .tempdir()
            .unwrap();
        let root = dir.path();
        for rel in [
            "app/run.py",
            "app/naiwa/cli.py",
            "runtime/python.exe",
            "usb/adb.exe",
            "usb/scrcpy-server-v5.2",
        ] {
            let path = root.join(rel);
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(path, []).unwrap();
        }
        let launch = Launch::desktop(root, std::iter::empty()).unwrap();
        assert!(!launch.demo);
        assert_eq!(launch.executable, root.join("runtime/python.exe"));
        assert_eq!(launch.entry.unwrap(), root.join("app/run.py"));
        assert_eq!(launch.args[1], root.join("usb/adb.exe"));
        assert_eq!(launch.args[3], root.join("usb/scrcpy-server-v5.2"));
        std::fs::remove_file(root.join("usb/adb.exe")).unwrap();
        assert!(Launch::desktop(root, std::iter::empty()).is_err());
        let demo = Launch::desktop(root, ["--demo".into()].into_iter()).unwrap();
        assert!(demo.demo && !demo.args.iter().any(|a| a == "--adb"));
        assert!(Launch::desktop(root, ["--adb".into(), "other".into()].into_iter()).is_err());
    }

    #[test]
    fn tunnel_flags_cannot_supply_a_secret_or_another_bind_address() {
        for invalid in [
            vec!["--real", "--remote-token", "secret"],
            vec!["--real", "--remote-port", "42"],
            vec![
                "--real",
                "--remote-port",
                "8787",
                "--remote-host",
                "evil/path",
            ],
            vec![
                "--real",
                "--remote-port",
                "8787",
                "--remote-host",
                "localhost:8080",
            ],
            vec!["--real", "--remote-host", "phone.example.com"],
            vec!["--real", "--disable-tool", "--admin"],
            vec!["--demo", "--remote-port", "8787"],
        ] {
            assert!(Launch::read(invalid.into_iter().map(OsString::from)).is_err());
        }
        let exe = std::env::current_exe().unwrap().into_os_string();
        let source = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../run.py")
            .into_os_string();
        let args = [
            "--remote-port",
            "8787",
            "--remote-host",
            "phone.example.com",
            "--disable-tool",
            "phone_tap",
            "--disable-tool",
            "phone_swipe",
        ]
        .map(OsString::from);
        let launch = Launch::read(
            [
                "--real".into(),
                "--python".into(),
                exe,
                "--source".into(),
                source,
            ]
            .into_iter()
            .chain(args.clone()),
        )
        .unwrap();
        assert_eq!(launch.args, args);
    }

    #[test]
    fn strict_framing_and_errors() {
        let raw =
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}";
        assert_eq!(decode_http(raw.as_bytes()).unwrap(), json!({}));
        for bad in [
            raw.replace("200", "302"),
            raw.replace("2\r\n", "3\r\n"),
            raw.replace("2\r\n", "2\r\nContent-Length: 2\r\n"),
            raw.replace("2\r\n", "2\r\nTransfer-Encoding: chunked\r\n"),
            raw.replace("json", "html"),
            raw.replace("{}", "[]"),
        ] {
            assert!(decode_http(bad.as_bytes()).is_err());
        }
        let error = |text: &str| {
            let body = json!({"error":text}).to_string();
            decode_http(format!("HTTP/1.1 409 Conflict\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{}",body.len(),body).as_bytes()).unwrap_err()
        };
        assert_eq!(error("stale_epoch"), "stale_epoch");
        assert_eq!(error("unsafe string"), "invalid_daemon_response");
    }

    #[test]
    fn unpredictable_and_independent_ids() {
        let a = nonce().unwrap();
        assert_eq!(a.len(), 64);
        assert_ne!(a, nonce().unwrap());
        assert!(a.bytes().all(|n| n.is_ascii_hexdigit()));
    }
}
