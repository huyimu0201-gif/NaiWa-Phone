// SPDX-License-Identifier: Apache-2.0
//! Check the installed stdio bridge. The command is built exclusively from
//! the launcher's trusted inputs. Client config is never a command source.
use super::*;

pub(crate) struct StdioProbe {
    executable: PathBuf,
    entry: Option<PathBuf>,
}

impl StdioProbe {
    pub(crate) fn new(executable: PathBuf, entry: Option<PathBuf>) -> Self {
        Self { executable, entry }
    }

    pub(crate) fn source(&self) -> bool {
        self.entry.is_some()
    }

    pub(crate) fn matches(&self, command: &str, args: &[String], name: &str) -> bool {
        let suffix = ["stdio", "--name", name];
        let tail_ok =
            |tail: &[String]| tail == suffix || (name == "naiwa_phone" && tail == ["stdio"]);
        if let Some(entry) = &self.entry {
            self.executable == std::path::Path::new(command)
                && args.len() >= 6
                && args[..4] == ["-I", "-B", "-X", "utf8"]
                && entry == std::path::Path::new(&args[4])
                && tail_ok(&args[5..])
        } else {
            command == "naiwa-phone" && tail_ok(args)
        }
    }

    pub(crate) fn binding(&self, config: &str) -> [u8; 32] {
        use sha2::{Digest, Sha256};
        let mut hash = Sha256::new();
        for path in std::iter::once(&self.executable).chain(self.entry.iter()) {
            hash.update(path.as_os_str().as_encoded_bytes());
            hash.update([0]);
        }
        hash.update(config.as_bytes());
        hash.finalize().into()
    }

    pub(crate) fn verify(&self) -> Result<(), &'static str> {
        run(self.command())
    }

    #[cfg(all(test, windows, feature = "webview-test"))]
    pub(crate) fn verify_demo(&self, directory: PathBuf) -> Result<(), &'static str> {
        let mut command = self.command();
        command.arg("--runtime-dir").arg(directory);
        run(command)
    }

    fn command(&self) -> Command {
        let mut command = Command::new(&self.executable);
        if let Some(entry) = &self.entry {
            command.args(["-I", "-B", "-X", "utf8"]).arg(entry);
        }
        command.args(["stdio", "--name", "naiwa_phone"]);
        command.env_clear();
        for key in [
            "LOCALAPPDATA",
            "USERPROFILE",
            "SystemRoot",
            "PATH",
            "HOME",
            "XDG_RUNTIME_DIR",
            "TEMP",
            "TMP",
        ] {
            if let Some(value) = env::var_os(key) {
                command.env(key, value);
            }
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000); // CREATE_NO_WINDOW
        }
        command
    }
}

fn exchange(mut input: impl Write, mut output: impl Read) -> Result<(), &'static str> {
    // EOF closes the temporary session. Never call an Android tool.
    for packet in [
        json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{
            "protocolVersion":"2025-11-25","capabilities":{},
            "clientInfo":{"name":"naiwa-check","version":env!("CARGO_PKG_VERSION")}}}),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
        json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}),
    ] {
        writeln!(input, "{packet}").map_err(|_| "transport")?;
    }
    drop(input);
    let mut bytes = Vec::new();
    (&mut output)
        .take(131073)
        .read_to_end(&mut bytes)
        .map_err(|_| "transport")?;
    if bytes.len() > 131072 {
        return Err("transport");
    }
    let mut lines = std::str::from_utf8(&bytes)
        .map_err(|_| "transport")?
        .lines();
    let hello: Value =
        serde_json::from_str(lines.next().ok_or("initialize")?).map_err(|_| "initialize")?;
    if hello["jsonrpc"] != "2.0"
        || hello["id"] != 1
        || hello.get("error").is_some()
        || hello["result"]["serverInfo"]["name"] != "naiwa_phone"
        || hello["result"]["serverInfo"]["version"] != env!("CARGO_PKG_VERSION")
        || hello["result"]["protocolVersion"] != "2025-11-25"
    {
        return Err("initialize");
    }
    let catalog: Value =
        serde_json::from_str(lines.next().ok_or("tools_list")?).map_err(|_| "tools_list")?;
    let tools = catalog["result"]["tools"].as_array().ok_or("tools_list")?;
    if lines.next().is_some()
        || catalog["jsonrpc"] != "2.0"
        || catalog["id"] != 2
        || catalog.get("error").is_some()
        || tools.is_empty()
        || !tools.iter().all(|tool| {
            tool["name"]
                .as_str()
                .is_some_and(|s| s.starts_with("phone_"))
        })
    {
        return Err("tools_list");
    }
    Ok(())
}

fn run(mut command: Command) -> Result<(), &'static str> {
    command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let Ok(mut task) = Process::spawn(&mut command) else {
        return Err("launch");
    };
    let process = &mut task.child;
    let input = process.stdin.take().expect("piped stdin");
    let output = process.stdout.take().expect("piped stdout");
    let (send, receive) = mpsc::sync_channel(1);
    thread::spawn(move || {
        let _ = send.send(exchange(input, output));
    });
    let end = Instant::now() + Duration::from_secs(12);
    let result = receive
        .recv_timeout(Duration::from_secs(12))
        .unwrap_or(Err("timeout"));
    if result.is_ok() {
        while Instant::now() < end {
            if let Ok(Some(status)) = process.try_wait() {
                return status.success().then_some(()).ok_or("exit");
            }
            thread::sleep(Duration::from_millis(20));
        }
    }
    let _ = process.kill();
    let _ = process.wait();
    result.and(Err("timeout"))
}

#[cfg(test)]
mod tests {
    use super::*;

    const PYTHON: &str = "runtime/python.exe";
    const ENTRY: &str = "app/run.py";

    fn source_args() -> Vec<String> {
        ["-I", "-B", "-X", "utf8", ENTRY, "stdio"]
            .into_iter()
            .map(String::from)
            .collect()
    }

    #[test]
    fn source_launcher_accepts_implicit_default_or_matching_explicit_name() {
        let probe = StdioProbe::new(PYTHON.into(), Some(ENTRY.into()));
        let mut args = source_args();
        assert!(probe.matches(PYTHON, &args, "naiwa_phone"));
        assert!(!probe.matches(PYTHON, &args, "nova_phone"));

        args.extend(["--name", "naiwa_phone"].map(String::from));
        assert!(probe.matches(PYTHON, &args, "naiwa_phone"));
        assert!(!probe.matches(PYTHON, &args, "nova_phone"));
        args[7] = "nova_phone".into();
        assert!(probe.matches(PYTHON, &args, "nova_phone"));
        assert!(!probe.matches(PYTHON, &args, "naiwa_phone"));
    }

    #[test]
    fn source_launcher_rejects_other_paths_flags_and_malformed_tails() {
        let probe = StdioProbe::new(PYTHON.into(), Some(ENTRY.into()));
        let mut args = source_args();
        args.extend(["--name", "naiwa_phone"].map(String::from));
        for len in [6, 8] {
            assert!(!probe.matches("other/python.exe", &args[..len], "naiwa_phone"));
            for index in 0..len {
                let mut changed = args.clone();
                changed[index] = "other".into();
                assert!(!probe.matches(PYTHON, &changed[..len], "naiwa_phone"));
            }
        }
        for len in [0, 4, 5, 7] {
            assert!(!probe.matches(PYTHON, &args[..len], "naiwa_phone"));
        }
        args.push("--demo".into());
        assert!(!probe.matches(PYTHON, &args, "naiwa_phone"));
    }

    #[test]
    fn only_initialize_and_enumerate_no_tool_calls_or_client_commands() {
        let hello = json!({"id":1,"jsonrpc":"2.0","result":{
            "protocolVersion":"2025-11-25","serverInfo":{"name":"naiwa_phone","version":env!("CARGO_PKG_VERSION")}}});
        let list = json!({"id":2,"jsonrpc":"2.0","result":{"tools":[{"name":"phone_step"}]}});
        let output = format!("{hello}\n{list}\n");
        let mut writes = Vec::new();
        assert_eq!(exchange(&mut writes, output.as_bytes()), Ok(()));
        let messages: Vec<Value> = std::str::from_utf8(&writes)
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        assert_eq!(
            messages
                .iter()
                .map(|m| m["method"].as_str().unwrap())
                .collect::<Vec<_>>(),
            ["initialize", "notifications/initialized", "tools/list"]
        );
        for bad in [
            output.replace("naiwa_phone", "other"),
            output.replace(env!("CARGO_PKG_VERSION"), "0.0.0"),
            output.replace("phone_step", "other"),
            format!("{list}\n{hello}\n"),
            format!("{output}extra\n"),
            format!("{hello}\n{{\"id\":2,\"error\":{{}}}}\n"),
            " ".repeat(131073),
        ] {
            assert!(exchange(Vec::new(), bad.as_bytes()).is_err());
        }
    }
}
