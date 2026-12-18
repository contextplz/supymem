use base64::{engine::general_purpose::STANDARD, Engine};
use std::fs;
use std::io::{self, Write};
use std::path::Path;

const MAX_BYTES: usize = 64 * 1024 * 1024;
const INVALID: &str = "Choose a simple file name and a supported export format.";
const WRITE_ERROR: &str =
    "Could not save the file. Check your Supymem Exports folder and available disk space.";

fn export_name(filename: &str) -> Option<(&str, &str)> {
    if filename.len() > 180 {
        return None;
    }
    let (stem, ext) = filename.rsplit_once('.')?;
    let device = stem
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end()
        .to_ascii_uppercase();
    let valid = stem.starts_with(|c: char| c.is_ascii_alphanumeric())
        && !stem.ends_with(['.', ' '])
        && !stem.contains("..")
        && stem
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b" _.-".contains(&b))
        && !matches!(device.as_str(), "CON" | "PRN" | "AUX" | "NUL")
        && !(device.len() == 4
            && device.ends_with(|c: char| c.is_ascii_digit())
            && (device.starts_with("COM") || device.starts_with("LPT")))
        && matches!(
            ext.to_ascii_lowercase().as_str(),
            "zip" | "xlsx" | "html" | "md" | "json" | "csv" | "pdf" | "txt" | "svg" | "png"
        );
    valid.then_some((stem, ext))
}

fn decode(content: &str, limit: usize) -> Result<Vec<u8>, String> {
    const TOO_BIG: &str = "Choose an export of 64 MiB or less.";
    if content.len() > limit.div_ceil(3) * 4 {
        return Err(TOO_BIG.into());
    }
    let bytes = STANDARD
        .decode(content)
        .map_err(|_| "The download is incomplete.")?;
    if bytes.is_empty() {
        return Err("The download is empty.".into());
    }
    if bytes.len() > limit {
        return Err(TOO_BIG.into());
    }
    Ok(bytes)
}

pub(super) fn save(home: &Path, filename: &str, content: &str) -> Result<String, String> {
    let (stem, ext) = export_name(filename).ok_or(INVALID)?;
    let bytes = decode(content, MAX_BYTES)?;
    let folder = home.join("Supymem Exports");
    if !folder.is_absolute() {
        return Err(WRITE_ERROR.into());
    }
    let builder = &mut fs::DirBuilder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700);
    }
    if let Err(error) = builder.create(&folder) {
        if error.kind() != io::ErrorKind::AlreadyExists {
            return Err(WRITE_ERROR.into());
        }
    }
    let meta = folder.symlink_metadata().map_err(|_| WRITE_ERROR)?;
    if !meta.is_dir() {
        return Err(WRITE_ERROR.into());
    }

    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
        if meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err(WRITE_ERROR.into());
        }
    }
    #[cfg(unix)]
    let dir = {
        use std::os::unix::fs::OpenOptionsExt;
        fs::OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_DIRECTORY)
            .open(&folder)
            .map_err(|_| WRITE_ERROR)?
    };
    for copy in 1..=1000 {
        let name = if copy == 1 {
            filename.to_owned()
        } else {
            format!("{stem} ({copy}).{ext}")
        };
        let path = folder.join(&name);
        let saved = path.to_str().ok_or(WRITE_ERROR)?;
        #[cfg(unix)]
        let created = {
            use std::os::fd::{AsRawFd, FromRawFd};
            let leaf = std::ffi::CString::new(name).map_err(|_| INVALID)?;
            // Pin the directory across duplicate checks, even if it is renamed.
            // SAFETY: dir and leaf live through the call; only a fresh fd is adopted.
            let fd = unsafe {
                libc::openat(
                    dir.as_raw_fd(),
                    leaf.as_ptr(),
                    libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL | libc::O_CLOEXEC,
                    0o600 as libc::c_int,
                )
            };
            if fd < 0 {
                Err(io::Error::last_os_error())
            } else {
                Ok(unsafe { fs::File::from_raw_fd(fd) })
            }
        };
        #[cfg(not(unix))]
        let created = fs::OpenOptions::new()
            .create_new(true)
            .write(true)
            .open(&path);
        let mut file = match created {
            Ok(file) => file,
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(_) => return Err(WRITE_ERROR.into()),
        };
        file.write_all(&bytes)
            .and_then(|_| file.sync_all())
            .map_err(|_| WRITE_ERROR)?;
        return Ok(saved.to_owned());
    }
    Err("Too many copies. Choose another file name.".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_home() -> std::path::PathBuf {
        let home = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        fs::create_dir(&home).unwrap();
        home
    }

    #[test]
    fn copies_preserve_the_original_and_binary_data() {
        let home = temp_home();
        let folder = home.join("Supymem Exports");
        for extension in [
            "zip", "xlsx", "html", "md", "json", "csv", "pdf", "txt", "svg", "png",
        ] {
            let name = format!("Project 1.{extension}");
            let first = save(&home, &name, "AQID").unwrap();
            let second = save(&home, &name, "AP8=").unwrap();
            assert_eq!(Path::new(&first), folder.join(&name));
            assert_eq!(
                Path::new(&second),
                folder.join(format!("Project 1 (2).{extension}"))
            );
            assert_eq!(fs::read(&first).unwrap(), [1, 2, 3]);
            assert_eq!(fs::read(second).unwrap(), [0, 255]);
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                assert_eq!(
                    fs::metadata(first).unwrap().permissions().mode() & 0o777,
                    0o600
                );
            }
        }
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn rejects_bad_names_or_data_before_creating_files() {
        let home = temp_home();
        for bad in [
            "",
            ".zip",
            "../a.zip",
            "/a.zip",
            "a/b.zip",
            "a\\b.zip",
            "a:b.txt",
            "a..b.md",
            "a \n.txt",
            "a.md.exe",
            "café.csv",
            "CON.txt",
            "LPT4.data.pdf",
        ] {
            assert!(save(&home, bad, "AQID").is_err(), "{bad}");
        }
        for content in ["", "not base64!", "YQ"] {
            assert!(save(&home, "ok.txt", content).is_err());
        }
        assert!(fs::read_dir(&home).unwrap().next().is_none());
        fs::remove_dir(home).unwrap();
    }

    #[test]
    fn checks_decoded_limit_even_if_encoded_lengths_match() {
        assert_eq!(MAX_BYTES, 67_108_864);
        assert_eq!(decode("AQIDBA==", 4).unwrap(), [1, 2, 3, 4]);
        assert!(decode("AQIDBAU=", 4).is_err());
        assert!(decode("AQIDBAUGBw==", 4).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn skips_linked_files_and_rejects_linked_directories() {
        use std::os::unix::fs::symlink;
        let home = temp_home();
        let folder = home.join("Supymem Exports");
        let other = home.join("other");
        fs::create_dir(&other).unwrap();
        symlink(&other, &folder).unwrap();
        assert!(save(&home, "plan.md", "Zg==").is_err());
        fs::remove_file(&folder).unwrap();
        fs::create_dir(&folder).unwrap();
        symlink(other.join("missing"), folder.join("plan.md")).unwrap();
        let copy = save(&home, "plan.md", "Zg==").unwrap();
        assert_eq!(Path::new(&copy), folder.join("plan (2).md"));
        assert!(fs::read_dir(other).unwrap().next().is_none());
        fs::remove_dir_all(home).unwrap();
    }
}
