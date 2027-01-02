// SPDX-License-Identifier: Apache-2.0
//! Read only the two owned registrations. Unrelated fields, including other
//! servers' env / headers, never enter the application data model or the diff.
use super::*;
use serde::{de::IgnoredAny, Deserialize, Deserializer};
use serde_json::value::RawValue;

const INVALID: &str = "cannot_merge_without_loss";
const CONFLICT: &str = "existing_registration";

// Reject null, duplicate or wrongly typed entries instead of treating them
// as absent and appending a second key.
fn present<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<T>, D::Error> {
    T::deserialize(d).map(Some)
}

#[derive(Deserialize)]
struct Service {
    command: String,
    args: Vec<String>,
    #[serde(default, alias = "type", deserialize_with = "present")]
    transport: Option<String>,
    #[serde(default)]
    disabled: bool,
    #[serde(default, deserialize_with = "present")]
    enabled: Option<bool>,
    #[serde(
        default,
        alias = "serverUrl",
        alias = "httpUrl",
        alias = "headers",
        alias = "bearer_token_env_var",
        deserialize_with = "present"
    )]
    url: Option<IgnoredAny>,
}

#[derive(Deserialize)]
struct Servers {
    #[serde(default, deserialize_with = "present")]
    naiwa_phone: Option<Service>,
    #[serde(default, deserialize_with = "present")]
    nova_phone: Option<Service>,
}

impl Servers {
    fn registration(self, probe: &StdioProbe) -> HostResult<Option<bool>> {
        let (name, item) = match (self.naiwa_phone, self.nova_phone) {
            (None, None) => return Ok(None),
            (Some(item), None) => ("naiwa_phone", item),
            (None, Some(item)) => ("nova_phone", item),
            _ => return Err(CONFLICT.into()),
        };
        if item.disabled
            || item.enabled == Some(false)
            || item.url.is_some()
            || item.transport.as_deref().is_some_and(|v| v != "stdio")
        {
            return Err(CONFLICT.into());
        }
        recognised(probe, &item.command, &item.args, name).map(Some)
    }
}

// A CLI registration also counts as configured, but cannot stand in for
// the exact current launcher during post-merge verification.
fn recognised(probe: &StdioProbe, command: &str, args: &[String], name: &str) -> HostResult<bool> {
    if probe.matches(command, args, name) {
        return Ok(name == "naiwa_phone");
    }
    if command == "naiwa-phone"
        && (args == ["stdio", "--name", name] || name == "naiwa_phone" && args == ["stdio"])
    {
        return Ok(false);
    }
    // A moved portable installation is still registered. Never execute its path.
    if Path::new(command)
        .file_name()
        .is_some_and(|s| s == "python.exe")
        && args.len() >= 6
        && args[..4] == ["-I", "-B", "-X", "utf8"]
        && Path::new(&args[4])
            .file_name()
            .is_some_and(|s| s == "run.py")
        && (args[5..] == ["stdio", "--name", name]
            || name == "naiwa_phone" && args[5..] == ["stdio"])
    {
        return Ok(false);
    }
    Err(CONFLICT.into())
}

#[derive(Deserialize)]
struct Codex {
    #[serde(default, deserialize_with = "present")]
    mcp_servers: Option<Servers>,
}

#[derive(Deserialize)]
struct JsonTables<'a> {
    #[serde(rename = "mcpServers", default, borrow, deserialize_with = "present")]
    camel: Option<&'a RawValue>,
    #[serde(rename = "mcp_servers", default, borrow, deserialize_with = "present")]
    snake: Option<&'a RawValue>,
}

// Normalize comments and trailing commas to spaces. Preserve byte indices for
// an insertion in the original. Never unescape arbitrary JSON strings.
fn jsonc(source: &str) -> HostResult<String> {
    use std::collections::HashSet;
    let mut text = source.as_bytes().to_vec();
    let mut objects = Vec::new();
    let mut last_string = None;
    let mut comma = None;
    let mut i = 0;
    while i < text.len() {
        match text[i] {
            b'"' => {
                comma = None;
                let start = i;
                i += 1;
                while i < text.len() && text[i] != b'"' {
                    i += if text[i] == b'\\' { 2 } else { 1 };
                }
                if i >= text.len() {
                    return Err(INVALID.into());
                }
                last_string = Some(start..=i);
            }
            b'{' => {
                comma = None;
                if objects.len() >= 100 {
                    return Err(INVALID.into());
                }
                objects.push(HashSet::new());
            }
            b':' => {
                // Keep the old merge's duplicate-key rejection, including
                // escaped aliases. Only decode an object member name.
                let name = last_string.take().ok_or(INVALID)?;
                let key: String = serde_json::from_str(&source[name]).map_err(|_| INVALID)?;
                if !objects.last_mut().ok_or(INVALID)?.insert(key) {
                    return Err(INVALID.into());
                }
                comma = None;
            }
            b'/' if text.get(i + 1) == Some(&b'/') => {
                while i < text.len() && !matches!(text[i], b'\r' | b'\n') {
                    text[i] = b' ';
                    i += 1;
                }
                continue;
            }
            b'/' if text.get(i + 1) == Some(&b'*') => {
                let end = text[i + 2..]
                    .windows(2)
                    .position(|s| s == b"*/")
                    .ok_or(INVALID)?
                    + i
                    + 4;
                text[i..end].fill(b' ');
                i = end;
                continue;
            }
            b',' => {
                if comma.is_some() {
                    return Err(INVALID.into());
                }
                comma = Some(i);
            }
            b']' | b'}' => {
                if text[i] == b'}' {
                    objects.pop().ok_or(INVALID)?;
                }
                if let Some(pos) = comma.take() {
                    if matches!(
                        text[..pos].iter().rev().find(|b| !b.is_ascii_whitespace()),
                        Some(b'{' | b'[')
                    ) {
                        return Err(INVALID.into());
                    }
                    text[pos] = b' ';
                }
            }
            c if c.is_ascii_whitespace() => {}
            _ => comma = None,
        }
        i += 1;
    }
    String::from_utf8(text).map_err(|_| INVALID.into())
}

pub(super) enum Plan {
    Registered {
        current: bool,
    },
    Append {
        empty_sequence: Option<(usize, usize)>,
    },
    Insert {
        at: usize,
        table: &'static str,
        inside: bool,
        comma: bool,
    },
}

fn json_plan(source: &str, muse: bool, probe: &StdioProbe) -> HostResult<Plan> {
    let clean = jsonc(source)?;
    let root = clean.trim_start();
    if root.is_empty() {
        return Ok(Plan::Append {
            empty_sequence: None,
        });
    }
    if !root.starts_with('{') {
        return Err(INVALID.into());
    }
    let tables: JsonTables = serde_json::from_str(root).map_err(|_| INVALID)?;
    let (table, node) = match (tables.camel, tables.snake) {
        (Some(raw), None) => ("mcpServers", Some(raw)),
        (None, Some(raw)) if muse => ("mcp_servers", Some(raw)),
        (None, None) => (if muse { "mcp_servers" } else { "mcpServers" }, None),
        _ => return Err(INVALID.into()),
    };
    let object = if let Some(raw) = node {
        let raw = raw.get();
        if !raw.starts_with('{') {
            return Err(INVALID.into());
        }
        let servers: Servers = serde_json::from_str(raw).map_err(|_| INVALID)?;
        if let Some(current) = servers.registration(probe)? {
            return Ok(Plan::Registered { current });
        }
        raw
    } else {
        root
    };
    Ok(Plan::Insert {
        // RawValue borrows the unmodified span from the same buffer.
        at: object.as_ptr() as usize - clean.as_ptr() as usize + 1,
        table,
        inside: node.is_some(),
        comma: !object[1..].trim_start().starts_with('}'),
    })
}

fn cordis(source: &str, probe: &StdioProbe) -> HostResult<Plan> {
    let mut empty = None;
    let mut sequence = false;
    let mut registration = None;
    let mut own_id = None;
    let mut mcp_plugin = false;
    let mut lines = source.lines();
    while let Some(line) = lines.next() {
        let text = line.trim();
        if text.is_empty() || text.starts_with('#') {
            continue;
        }
        if let Some(body) = text.strip_prefix('[') {
            let Some((inner, rest)) = body.split_once(']') else {
                return Err(INVALID.into());
            };
            if !inner.trim_matches([' ', '\t']).is_empty()
                || sequence
                || empty.is_some()
                || !(rest.is_empty()
                    || rest.starts_with([' ', '\t']) && rest.trim_start().starts_with('#'))
            {
                return Err(INVALID.into());
            }
            let start = text.as_ptr() as usize - source.as_ptr() as usize;
            empty = Some((start, start + inner.len() + 2));
            continue;
        }
        if empty.is_some() {
            return Err(INVALID.into());
        }
        if line.starts_with("- ") {
            sequence = true;
        } else if !sequence || !line.starts_with(' ') {
            return Err(INVALID.into());
        }
        let Some((key, value)) = text.trim_start_matches("- ").split_once(':') else {
            return Err(INVALID.into());
        };
        if !key
            .trim_end()
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
        {
            return Err(INVALID.into());
        }
        match key.trim_end() {
            "id" => {
                mcp_plugin = false;
                let id = value.trim().trim_matches(['\'', '"']);
                if matches!(id, "naiwa-naiwa_phone" | "naiwa-nova_phone") {
                    if own_id.is_some() {
                        return Err(CONFLICT.into());
                    }
                    own_id = Some(id);
                }
            }
            "name" => {
                mcp_plugin = value.trim().trim_matches(['\'', '"']) == "@deepseek-ai/dsh-mcp-client"
            }
            "serverName" => {
                let name = value.trim();
                let name = name.trim_matches(['\'', '"']);
                if !matches!(name, "naiwa_phone" | "nova_phone") {
                    if name.contains("naiwa_phone")
                        || name.contains("nova_phone")
                        || name.contains('\\')
                    {
                        return Err(CONFLICT.into());
                    }
                    continue;
                }
                if !mcp_plugin
                    || registration.is_some()
                    || lines.next().map(str::trim) != Some("transport: stdio")
                {
                    return Err(CONFLICT.into());
                }
                let command = lines
                    .next()
                    .and_then(|s| s.trim().strip_prefix("command:"))
                    .ok_or(CONFLICT)?;
                let args = lines
                    .next()
                    .and_then(|s| s.trim().strip_prefix("args:"))
                    .ok_or(CONFLICT)?;
                let command: String = serde_json::from_str(command).map_err(|_| CONFLICT)?;
                let args: Vec<String> = serde_json::from_str(args).map_err(|_| CONFLICT)?;
                registration = Some(recognised(probe, &command, &args, name)?);
            }
            _ => {}
        }
    }
    if own_id.is_some() && registration.is_none() {
        return Err(CONFLICT.into());
    }
    Ok(match registration {
        Some(current) => Plan::Registered { current },
        None => Plan::Append {
            empty_sequence: empty,
        },
    })
}

pub(super) fn inspect(client: Client, text: &str, probe: &StdioProbe) -> HostResult<Plan> {
    let source = text.strip_prefix('\u{feff}').unwrap_or(text);
    let bom = text.len() - source.len();
    let mut plan = match client {
        Client::Codex => {
            let doc: Codex = toml::from_str(source).map_err(|_| INVALID)?;
            if let Some(servers) = doc.mcp_servers {
                if let Some(current) = servers.registration(probe)? {
                    return Ok(Plan::Registered { current });
                }
            }
            Plan::Append {
                empty_sequence: None,
            }
        }
        Client::Dsh => cordis(source, probe)?,
        _ => json_plan(source, matches!(client, Client::MuseCode), probe)?,
    };
    match &mut plan {
        Plan::Insert { at, .. } => *at += bom,
        Plan::Append {
            empty_sequence: Some((start, end)),
        } => {
            *start += bom;
            *end += bom;
        }
        _ => {}
    }
    Ok(plan)
}

impl Plan {
    // Only fresh launcher text (or the independently sanitized equivalent)
    // populates the diff. In particular no old line of inline JSON is copied.
    pub(super) fn merge(
        &self,
        original: &str,
        template: &str,
        preview: &str,
    ) -> HostResult<(String, String, String)> {
        let nl = if original.contains("\r\n") {
            "\r\n"
        } else {
            "\n"
        };
        let mut merged = original.to_owned();
        let mut diff = String::new();
        let (at, prefix, suffix) = match self {
            Self::Registered { .. } => return Err(CONFLICT.into()),
            Self::Append { empty_sequence } => {
                if let Some((start, end)) = empty_sequence {
                    diff.push_str(&format!(
                        "@@ byte {start} @@\n- {}\n",
                        &original[*start..*end]
                    ));
                    merged.replace_range(*start..*end, "");
                }
                let prefix =
                    if merged.ends_with('\n') || merged.trim_start_matches('\u{feff}').is_empty() {
                        ""
                    } else {
                        nl
                    };
                (merged.len(), prefix, String::new())
            }
            Self::Insert {
                at,
                table,
                inside,
                comma,
            } => {
                let key = if *inside {
                    format!("{table}.naiwa_phone")
                } else {
                    table.to_string()
                };
                diff.push_str(&format!("@@ {key} @@\n"));
                let suffix = if original[*at..].starts_with(['\r', '\n']) {
                    ""
                } else {
                    nl
                };
                (
                    *at,
                    nl,
                    format!("{}{suffix}", if *comma { "," } else { "" }),
                )
            }
        };
        let addition = |template: &str| -> HostResult<String> {
            let mut block = template.replace("\r\n", "\n");
            if let Self::Insert { inside, .. } = self {
                let lines: Vec<_> = block.lines().collect();
                let trim = if *inside { 2 } else { 1 };
                if lines.len() <= trim * 2 {
                    return Err(INVALID.into());
                }
                block = lines[trim..lines.len() - trim].join("\n");
            }
            Ok(format!("{prefix}{}{suffix}", block.replace('\n', nl)))
        };
        let bytes = addition(template)?;
        merged.insert_str(at, &bytes);
        let endings = if nl == "\r\n" { "CRLF" } else { "LF" };
        diff.push_str(&format!(
            "@@ byte {at} · +{} B · UTF-8 · {endings} @@\n",
            bytes.len()
        ));
        for line in addition(preview)?.lines() {
            diff.push_str(&format!("+ {line}\n"));
        }
        Ok((merged, diff, bytes))
    }
}
