// SPDX-License-Identifier: Apache-2.0
//! Only a local GIF89a operation replay emitted by the offline worker can be saved.
use super::*;
use base64::{engine::general_purpose::STANDARD, Engine};

pub const LIMIT: usize = 8 * 1024 * 1024;

// Parse record boundaries without decompressing pixels on the host. In particular,
// reject trailing payloads, comments and arbitrary application extensions.
fn blocks(data: &[u8]) -> Option<()> {
    let head = data.get(..13)?;
    if !head.starts_with(b"GIF89a") || head[10] & 0x80 == 0 {
        return None;
    }
    let size = |lo: u8, hi: u8| u16::from_le_bytes([lo, hi]);
    let width = size(head[6], head[7]);
    let height = size(head[8], head[9]);
    if !(1..=4096).contains(&width) || !(1..=4096).contains(&height) {
        return None;
    }
    let palette = |byte: u8| 6usize << (byte & 7);
    let mut rest = data.get(13 + palette(head[10])..)?;
    if rest.starts_with(b"\x21\xff\x0bNETSCAPE2.0\x03\x01") {
        if rest.get(18)? != &0 {
            return None;
        }
        rest = &rest[19..];
    }
    let mut count = 0;
    while rest.starts_with(b"\x21\xf9\x04") {
        let frame = rest.get(..18)?;
        if frame[7] != 0 || frame[8..13] != [0x2c, 0, 0, 0, 0] || frame[13..17] != head[6..10] {
            return None;
        }
        let colors = if frame[17] & 0x80 == 0 {
            0
        } else {
            palette(frame[17])
        };
        rest = rest.get(18 + colors..)?;
        if !(2..=8).contains(rest.first()?) || rest.get(1)? == &0 {
            return None;
        }
        rest = &rest[1..];
        loop {
            let len = usize::from(*rest.first()?);
            rest = rest.get(len + 1..)?;
            if len == 0 {
                break;
            }
        }
        count += 1;
        if count > 1024 {
            return None;
        }
    }
    (count > 0 && rest == b"\x3b").then_some(())
}

fn decode(data: &str) -> HostResult<Vec<u8>> {
    if data.len() > LIMIT.div_ceil(3) * 4 {
        return Err("request_too_large".into());
    }
    let bytes = STANDARD.decode(data).map_err(|_| "invalid_gif")?;
    if bytes.len() > LIMIT || blocks(&bytes).is_none() {
        return Err("invalid_gif".into());
    }
    Ok(bytes)
}

fn persist(mut path: PathBuf, bytes: &[u8]) -> HostResult<()> {
    if path.extension().is_none() {
        path.set_extension("gif");
    }
    if !path
        .extension()
        .is_some_and(|ext| ext.eq_ignore_ascii_case("gif"))
    {
        return Err("invalid_file".into());
    }
    save_bytes_new(&path, bytes)
}

pub fn save(window: &WebviewWindow, data: &str) -> HostResult<Value> {
    let bytes = decode(data)?;
    // The native smoke test owns this temporary directory for its whole life.
    // Only the picker is substituted. Validation and exclusive publication run
    // identically, and no release binary contains an alternate output path.
    #[cfg(all(test, windows, feature = "webview-test"))]
    {
        use tauri::Manager;
        if window.state::<std::sync::Arc<crate::Host>>().daemon.demo {
            let profile = window
                .try_state::<crate::smoke::Profile>()
                .ok_or("bad_window")?;
            persist(profile.0.join("NaiWa-replay.gif"), &bytes)?;
            return Ok(json!({"created":true}));
        }
    }
    let path = platform::select(window, FileDialog::Gif, "NaiWa-replay.gif")?;
    persist(path, &bytes)?;
    Ok(json!({"created":true}))
}

#[cfg(test)]
mod tests {
    use super::*;

    // A 1x1 two-color animation with two full frames.
    fn fixture() -> Vec<u8> {
        let mut bytes =
            b"GIF89a\x01\0\x01\0\x80\0\0\0\0\0\xff\xff\xff\x21\xff\x0bNETSCAPE2.0\x03\x01\0\0\0"
                .to_vec();
        for pixels in [0x44, 0x4c] {
            bytes.extend_from_slice(b"\x21\xf9\x04\0\x0a\0\0\0\x2c\0\0\0\0\x01\0\x01\0\0");
            bytes.extend_from_slice(&[2, 2, pixels, 1, 0]);
        }
        bytes.push(0x3b);
        bytes
    }

    #[test]
    fn save_worker_output_exclusively_under_gif_extension() {
        let temp = tempfile::tempdir().unwrap();
        let bytes = fixture();
        let decoded = decode(&STANDARD.encode(&bytes)).unwrap();
        let path = temp.path().join("sample.gif");
        persist(temp.path().join("sample"), &decoded).unwrap();
        assert_eq!(fs::read(&path).unwrap(), bytes);
        assert!(persist(path, &bytes).is_err());
        assert!(persist(temp.path().join("other.exe"), &bytes).is_err());
        assert!(decode(&"a".repeat(LIMIT.div_ceil(3) * 4 + 4)).is_err());
    }

    #[test]
    fn no_malformed_metadata_truncation_or_trailing_data() {
        let mut bytes = fixture();
        for n in 0..bytes.len() {
            assert!(decode(&STANDARD.encode(&bytes[..n])).is_err());
        }
        bytes.extend_from_slice(b"unexpected\x3b");
        assert!(decode(&STANDARD.encode(&bytes)).is_err());
        let mut bytes = fixture();
        bytes[24] = 0;
        assert!(decode(&STANDARD.encode(&bytes)).is_err());
        assert!(decode("%%=%").is_err());
    }
}
