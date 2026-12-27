// SPDX-License-Identifier: Apache-2.0
//! Exact certificate exchange through OS dialogs. No caller-supplied paths,
//! private keys, cleartext passwords or free-form bytes enter this IPC schema.
use super::{ask, check_path, platform, save_bytes_new, Daemon, FileDialog, HostResult};
use base64::{engine::general_purpose::STANDARD, Engine};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{fs::File, io::Read, net::Ipv4Addr, path::Path};
use tauri::WebviewWindow;

#[derive(Deserialize, Serialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
pub enum Enrollment {
    Challenge {
        alias: String,
        create: bool,
    },
    Unlock {
        id: String,
        sealed: String,
    },
    Export {
        id: String,
    },
    Inspect {
        id: String,
    },
    Save {
        id: String,
        desktop: String,
        phone: String,
        confirmed: bool,
        host: String,
        port: u16,
    },
}

fn digest(text: &str) -> bool {
    text.len() == 64
        && text
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

fn alias_ok(alias: &str) -> bool {
    let Some((kind, suffix)) = alias.split_once('-') else {
        return false;
    };
    matches!(kind, "phone" | "tablet")
        && (1..=3).contains(&suffix.len())
        && !suffix.starts_with('0')
        && suffix.bytes().all(|c| c.is_ascii_digit())
}

fn lan(host: &str) -> bool {
    host.parse::<Ipv4Addr>().is_ok_and(|ip| ip.is_private())
}

impl Enrollment {
    pub fn valid(&self) -> bool {
        match self {
            Self::Challenge { alias, .. } => alias_ok(alias),
            Self::Unlock { id, sealed } => {
                digest(id)
                    && sealed.len() == 344
                    && STANDARD.decode(sealed).is_ok_and(|data| data.len() == 256)
            }
            Self::Inspect { id } | Self::Export { id } => digest(id),
            Self::Save {
                id,
                desktop,
                phone,
                confirmed,
                host,
                port,
            } => {
                *confirmed
                    && digest(id)
                    && digest(desktop)
                    && digest(phone)
                    && desktop != phone
                    && lan(host)
                    && *port >= 1024
            }
        }
    }
}

fn public_pem(value: &str) -> bool {
    let Some(body) = value
        .trim()
        .strip_prefix("-----BEGIN CERTIFICATE-----")
        .and_then(|s| s.strip_suffix("-----END CERTIFICATE-----"))
    else {
        return false;
    };
    value.len() <= 8192
        && value.is_ascii()
        && !body.is_empty()
        && body
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"+/=\r\n".contains(&c))
}

fn phone_pem(path: &Path) -> HostResult<String> {
    if !path
        .file_name()
        .is_some_and(|f| f.eq_ignore_ascii_case("phone.crt"))
    {
        return Err("companion_cert_name".into());
    }
    check_path(path, false)?;
    let mut value = String::new();
    File::open(path)
        .and_then(|file| file.take(8193).read_to_string(&mut value))
        .map_err(|_| "invalid_file")?;
    if !public_pem(&value) {
        return Err("companion_enroll_invalid".into());
    }
    Ok(value)
}

fn project(req: &Enrollment, reply: &Value) -> HostResult<Value> {
    let invalid = "invalid_daemon_response";
    let hex = |name: &str| reply[name].as_str().filter(|v| digest(v)).ok_or(invalid);
    match req {
        Enrollment::Challenge { .. } => {
            let spki = reply["spki"]
                .as_str()
                .filter(|s| s.len() == 392 && STANDARD.decode(s).is_ok_and(|der| der.len() == 294))
                .ok_or(invalid)?;
            Ok(json!({"id":hex("id")?, "spki":spki}))
        }
        Enrollment::Unlock { .. } => {
            let mut out = json!({"id":hex("id")?, "desktop":hex("desktop")?});
            if reply.get("phone").is_some() {
                out["phone"] = json!(hex("phone")?);
                if reply.get("host").is_some() {
                    out["host"] =
                        json!(reply["host"].as_str().filter(|v| lan(v)).ok_or(invalid)?);
                    out["port"] = json!(reply["port"]
                        .as_u64()
                        .filter(|p| (1024..=65535).contains(p))
                        .ok_or(invalid)?);
                }
            }
            Ok(out)
        }
        Enrollment::Inspect { .. } => Ok(json!({"phone":hex("phone")?})),
        Enrollment::Save { .. } if reply["saved"] == true => {
            let alias = reply["device"]
                .as_str()
                .filter(|v| alias_ok(v))
                .ok_or(invalid)?;
            Ok(json!({"device":alias, "saved":true}))
        }
        _ => Err(invalid.into()),
    }
}

pub fn run(window: &WebviewWindow, daemon: &Daemon, req: &Enrollment) -> HostResult<Value> {
    if daemon.demo || window.label() != "main" || !req.valid() {
        return Err("invalid_arguments".into());
    }
    let mut body = json!({"op":"enroll_companion","request":req});
    match req {
        Enrollment::Inspect { .. } => {
            let path = platform::select(window, FileDialog::OpenPhoneCert, "phone.crt")?;
            body["request"]["pem"] = json!(phone_pem(&path)?);
        }
        Enrollment::Export { .. } => {
            let path = platform::select(window, FileDialog::SaveDesktopCert, "desktop.crt")?;
            if !path
                .file_name()
                .is_some_and(|f| f.eq_ignore_ascii_case("desktop.crt"))
            {
                return Err("companion_cert_name".into());
            }
            let reply = daemon.post(&body)?;
            let value = reply["pem"]
                .as_str()
                .filter(|s| public_pem(s))
                .ok_or("invalid_daemon_response")?;
            save_bytes_new(&path, value.as_bytes())?;
            return Ok(json!({"exported":true}));
        }
        Enrollment::Save {
            host,
            port,
            desktop,
            phone,
            ..
        } => {
            ask(window, "保存本机配对并启用双向 TLS", &format!(
                "确认两端指纹均与手机一致。将保存 {host}:{port}，供本机服务连接已授权的主屏。\n电脑 SHA-256\n{desktop}\n手机 SHA-256\n{phone}"
            ), "确认保存")?;
        }
        _ => {}
    }
    project(req, &daemon.post(&body)?)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::commands::Request;

    #[test]
    fn enrollment_has_no_arbitrary_file_or_plaintext_channel() {
        let id = "a".repeat(64);
        let mut req = json!({"op":"enroll_companion","request":{"action":"inspect","id":id}});
        assert!(Request::parse(req.clone(), true).is_err());
        assert!(Request::parse(req.clone(), false).unwrap().wire().is_err());
        for name in ["path", "pem", "password", "command"] {
            req["request"][name] = json!("injected");
            assert!(Request::parse(req.clone(), false).is_err());
            req["request"].as_object_mut().unwrap().remove(name);
        }
        let folder = tempfile::tempdir().unwrap();
        let file = folder.path().join("phone.crt");
        std::fs::write(
            &file,
            "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n",
        )
        .unwrap();
        assert!(phone_pem(&file).is_ok());
        assert!(phone_pem(&folder.path().join("..").join("phone.crt")).is_err());
        let other = folder.path().join("unrelated.crt");
        std::fs::copy(&file, &other).unwrap();
        assert!(phone_pem(&other).is_err());
        std::fs::write(&file, "z".repeat(8193)).unwrap();
        assert!(phone_pem(&file).is_err());
    }

    #[test]
    fn only_full_pins_and_private_addresses_are_accepted() {
        let id = "e".repeat(64);
        let mut req = json!({"action":"save","id":id,"desktop":"a".repeat(64),
            "phone":"b".repeat(64),"confirmed":true,"host":"192.168.10.3","port":42961});
        let valid =
            |v: &Value| serde_json::from_value::<Enrollment>(v.clone()).is_ok_and(|r| r.valid());
        assert!(valid(&req));
        for (field, forged) in [
            ("phone", json!("b".repeat(63))),
            ("desktop", json!("f".repeat(65))),
            ("host", json!("127.0.0.1")),
            ("host", json!("8.8.8.8")),
            ("port", json!(80)),
            ("confirmed", json!(false)),
        ] {
            let original = req[field].take();
            req[field] = forged;
            assert!(!valid(&req));
            req[field] = original;
        }
        let unlock = Enrollment::Unlock {
            id: id.clone(),
            sealed: STANDARD.encode([0u8; 256]),
        };
        let reply = json!({"id":id,"desktop":"a".repeat(64),"key":"unrelated","path":"private"});
        assert_eq!(
            project(&unlock, &reply).unwrap(),
            json!({"id":id,"desktop":"a".repeat(64)})
        );
    }
}
