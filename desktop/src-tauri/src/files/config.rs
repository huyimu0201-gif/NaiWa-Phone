// SPDX-License-Identifier: Apache-2.0
//! A preview authorizes a replacement of exactly one file version.
//! Paths and preserved content stay native.
use super::*;

const FAILED: &str = "config_write_failed";

pub struct Undo {
    target: PathBuf,
    backup: PathBuf,
    original: String,
    applied: String,
}

impl Undo {
    pub(super) fn same_target(&self, other: &Self) -> bool {
        self.target == other.target
    }
}

pub fn matches_client(client: Client, path: &Path) -> bool {
    let extension = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or_default()
        .to_ascii_lowercase();
    match client {
        Client::Codex => extension == "toml",
        Client::Dsh => matches!(extension.as_str(), "yaml" | "yml"),
        _ => matches!(extension.as_str(), "json" | "jsonc"),
    }
}

impl Preview {
    pub fn writable(&self) -> bool {
        self.source.as_ref().is_some_and(|(p, data)| {
            matches_client(self.client, p) && data != &self.merged && self.merged.len() <= 131072
        })
    }
}

#[cfg(windows)]
fn wide(path: &Path) -> Vec<u16> {
    use std::os::windows::ffi::OsStrExt;
    path.as_os_str().encode_wide().chain([0]).collect()
}

// A config can include unrelated credentials. Do not let a more permissive
// directory DACL expose the backup or the replacement while it is being staged.
#[cfg(windows)]
fn restrict_to_source(path: &Path, temp: &NamedTempFile) -> HostResult<()> {
    use windows_sys::Win32::Security::{
        GetFileSecurityW, SetFileSecurityW, DACL_SECURITY_INFORMATION,
        PROTECTED_DACL_SECURITY_INFORMATION,
    };
    let source = wide(path);
    let target = wide(temp.path());
    let mut bytes = 0;
    unsafe {
        GetFileSecurityW(
            source.as_ptr(),
            DACL_SECURITY_INFORMATION,
            std::ptr::null_mut(),
            0,
            &mut bytes,
        );
        if !(1..=1024 * 1024).contains(&bytes) {
            return Err(FAILED.into());
        }
        let mut descriptor = vec![0_u32; bytes.div_ceil(4) as usize];
        let data = descriptor.as_mut_ptr().cast();
        if GetFileSecurityW(
            source.as_ptr(),
            DACL_SECURITY_INFORMATION,
            data,
            bytes,
            &mut bytes,
        ) == 0
            || SetFileSecurityW(
                target.as_ptr(),
                DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                data,
            ) == 0
        {
            return Err(FAILED.into());
        }
    }
    Ok(())
}

#[cfg(not(windows))]
fn restrict_to_source(path: &Path, temp: &NamedTempFile) -> HostResult<()> {
    let perms = fs::metadata(path).map_err(|_| FAILED)?.permissions();
    temp.as_file()
        .set_permissions(perms)
        .map_err(|_| FAILED.into())
}

fn stage(source: &Path, data: &str) -> HostResult<NamedTempFile> {
    let mut temp = NamedTempFile::new_in(source.parent().ok_or(FAILED)?).map_err(|_| FAILED)?;
    restrict_to_source(source, &temp)?;
    temp.write_all(data.as_bytes()).map_err(|_| FAILED)?;
    temp.as_file().sync_all().map_err(|_| FAILED)?;
    Ok(temp)
}

fn regular_file(path: &Path) -> HostResult<fs::File> {
    check_path(path, false)?;
    let mut options = fs::File::options();
    options.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        use windows_sys::Win32::Storage::FileSystem::{
            FILE_FLAG_OPEN_REPARSE_POINT, FILE_SHARE_DELETE, FILE_SHARE_READ,
        };
        // The original remains readable and replaceable, but it cannot be edited in place.
        options
            .share_mode(FILE_SHARE_READ | FILE_SHARE_DELETE)
            .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT);
    }
    let f = options.open(path).map_err(|_| "source_changed")?;
    let metadata = f.metadata().map_err(|_| "source_changed")?;
    if !plain(&metadata) || !metadata.is_file() {
        return Err("source_changed".into());
    }
    #[cfg(windows)]
    {
        use std::os::windows::io::AsRawHandle;
        use windows_sys::Win32::Storage::FileSystem::{
            GetFileInformationByHandle, BY_HANDLE_FILE_INFORMATION,
        };
        let mut info = BY_HANDLE_FILE_INFORMATION::default();
        if unsafe { GetFileInformationByHandle(f.as_raw_handle(), &mut info) } == 0
            || info.nNumberOfLinks != 1
        {
            return Err("invalid_file".into());
        }
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        if metadata.nlink() != 1 {
            return Err("invalid_file".into());
        }
    }
    Ok(f)
}

// Check link count on the open handle *before* touching the first byte.
pub(super) fn read_local(path: &Path) -> HostResult<String> {
    let file = regular_file(path)?;
    let mut text = String::new();
    file.take(131073)
        .read_to_string(&mut text)
        .map_err(|_| "invalid_file")?;
    if text.len() > 131072 || text.contains('\0') {
        return Err("invalid_file".into());
    }
    Ok(text)
}

fn version(path: &Path, expected: &str) -> HostResult<fs::File> {
    let mut f = regular_file(path)?;
    if f.metadata().map_err(|_| "source_changed")?.len() != expected.len() as u64 {
        return Err("source_changed".into());
    }
    let mut bytes = Vec::with_capacity(expected.len());
    (&mut f)
        .take(expected.len() as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "source_changed")?;
    if bytes != expected.as_bytes() {
        return Err("source_changed".into());
    }
    Ok(f)
}

fn backup_path(path: &Path, original: &str) -> HostResult<PathBuf> {
    let mut temp = stage(path, original)?;
    for n in 0..1000 {
        let mut file = path.file_name().ok_or(FAILED)?.to_owned();
        if n > 0 {
            file.push(format!(".{n}"))
        }
        file.push(".bak");
        let dest = path.with_file_name(file);
        match temp.persist_noclobber(&dest) {
            Ok(file) => {
                drop(file);
                version(&dest, original)?;
                return Ok(dest);
            }
            Err(e) if e.error.kind() == std::io::ErrorKind::AlreadyExists => temp = e.file,
            Err(_) => return Err("backup_failed".into()),
        }
    }
    Err("backup_failed".into())
}

#[cfg(windows)]
fn install(path: &Path, temp: NamedTempFile) -> HostResult<()> {
    use windows_sys::Win32::Storage::FileSystem::{
        ReplaceFileW, SetFileAttributesW, FILE_ATTRIBUTE_NORMAL,
    };
    let target = wide(path);
    let replacement = wide(temp.path());
    // Close the writable handle and remove FILE_ATTRIBUTE_TEMPORARY. ReplaceFile
    // retains the target file's security descriptor and named streams.
    let guard = temp.into_temp_path();
    let result = unsafe {
        SetFileAttributesW(replacement.as_ptr(), FILE_ATTRIBUTE_NORMAL) != 0
            && ReplaceFileW(
                target.as_ptr(),
                replacement.as_ptr(),
                std::ptr::null(),
                0,
                std::ptr::null(),
                std::ptr::null(),
            ) != 0
    };
    drop(guard);
    if !result {
        return Err(FAILED.into());
    }
    Ok(())
}

#[cfg(not(windows))]
fn install(path: &Path, temp: NamedTempFile) -> HostResult<()> {
    temp.persist(path).map_err(|_| FAILED)?;
    Ok(())
}

fn replace(path: &Path, old: &str, new: &str) -> HostResult<()> {
    let temp = stage(path, new)?;
    // Check again immediately before the only replace operation. Never truncate
    // a live config or reapply a failed write.
    let _guard = version(path, old)?;
    install(path, temp)?;
    version(path, new)?;
    Ok(())
}

pub fn write(preview: Preview) -> HostResult<Undo> {
    if !preview.writable() {
        return Err("config_not_writable".into());
    }
    let (target, original) = preview.source.ok_or("expired_selection")?;
    let _guard = version(&target, &original)?;
    let backup = backup_path(&target, &original)?;
    let _backup = version(&backup, &original)?;
    replace(&target, &original, &preview.merged)?;
    Ok(Undo {
        target,
        backup,
        original,
        applied: preview.merged,
    })
}

pub fn rollback(undo: Undo) -> HostResult<()> {
    let _backup = version(&undo.backup, &undo.original).map_err(|_| "backup_changed")?;
    replace(&undo.target, &undo.applied, &undo.original)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(folder: &Path) -> Preview {
        let path = folder.join("sample.toml");
        let original = "\u{FEFF}# local\r\nkeep = true\r\n";
        fs::write(&path, original).unwrap();
        Preview {
            client: Client::Codex,
            source: Some((path, original.into())),
            merged: format!("{original}[mcp_servers.naiwa_phone]\r\ncommand = \"naiwa-phone\"\r\n"),
        }
    }

    #[test]
    fn exclusive_backups_and_byte_exact_rollback() {
        let temp = tempfile::tempdir().unwrap();
        let existing = temp.path().join("sample.toml.bak");
        fs::write(&existing, b"prior").unwrap();
        let preview = sample(temp.path());
        let original = preview.source.as_ref().unwrap().1.clone();
        let changed = preview.merged.clone();
        let undo = write(preview).unwrap();
        let target = undo.target.clone();
        let copy = undo.backup.clone();
        assert_eq!(copy, temp.path().join("sample.toml.1.bak"));
        assert_eq!(fs::read(&existing).unwrap(), b"prior");
        assert_eq!(fs::read(&copy).unwrap(), original.as_bytes());
        assert_eq!(fs::read(&target).unwrap(), changed.as_bytes());
        rollback(undo).unwrap();
        assert_eq!(fs::read(&target).unwrap(), original.as_bytes());
        assert_eq!(fs::read(&copy).unwrap(), original.as_bytes());
    }

    #[test]
    fn stale_preview_or_backup_never_replaces_an_edit() {
        let temp = tempfile::tempdir().unwrap();
        let stale = sample(temp.path());
        let target = stale.source.as_ref().unwrap().0.clone();
        fs::write(&target, "someone else").unwrap();
        assert!(matches!(write(stale), Err(e) if e=="source_changed"));
        assert_eq!(fs::read(&target).unwrap(), b"someone else");
        assert!(!temp.path().join("sample.toml.bak").exists());
        let undo = write(sample(temp.path())).unwrap();
        fs::write(&target, "later edit").unwrap();
        assert_eq!(rollback(undo).unwrap_err(), "source_changed");
        assert_eq!(fs::read(&target).unwrap(), b"later edit");
        let undo = write(sample(temp.path())).unwrap();
        let changed = undo.applied.clone();
        fs::write(&undo.backup, "changed backup").unwrap();
        assert_eq!(rollback(undo).unwrap_err(), "backup_changed");
        assert_eq!(fs::read(&target).unwrap(), changed.as_bytes());
    }

    #[test]
    fn refuse_hardlinks_and_implicit_writes() {
        let temp = tempfile::tempdir().unwrap();
        let mut p = sample(temp.path());
        p.client = Client::Dsh;
        assert!(!p.writable());
        p.client = Client::Codex;
        let target = p.source.as_ref().unwrap().0.clone();
        let path = temp.path().join("linked.toml");
        fs::hard_link(&target, &path).unwrap();
        assert!(matches!(write(p), Err(e) if e=="invalid_file"));
        let mut p = sample(temp.path());
        p.merged = p.source.as_ref().unwrap().1.clone();
        assert!(!p.writable());
        p.source = None;
        assert!(!p.writable());
    }
}
