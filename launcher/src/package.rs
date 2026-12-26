//! A version of the browser as one file: its folder, packed with tar and zstd.

use std::fs::File;
use std::io::{Error, ErrorKind, Result, Write};
use std::path::Path;

use crate::versions::ENGINE;

/// How far back the packing looks for repetitions: 128 MB. Unpacking needs that much memory.
pub const WINDOW: u32 = 27;

pub fn pack(folder: &Path, package: &Path) -> Result<()> {
    write(folder, File::create(package)?)?.sync_all()
}

/// Packs a folder into anything that can be written to, and gives that back.
pub fn write<To: Write>(folder: &Path, to: To) -> Result<To> {
    let mut packed = zstd::Encoder::new(to, 19)?;
    packed.long_distance_matching(true)?;
    packed.window_log(WINDOW)?;
    let mut files = tar::Builder::new(packed);
    files.append_dir_all(".", folder)?;
    files.into_inner()?.finish()
}

/// Makes `target` out of a package: completely, or not at all.
pub fn unpack(package: &Path, target: &Path) -> Result<()> {
    completely(target, |folder| {
        let mut files = zstd::Decoder::new(File::open(package)?)?;
        files.window_log_max(WINDOW)?;
        tar::Archive::new(files).unpack(folder)?;
        match folder.join(ENGINE).is_file() {
            true => Ok(()),
            false => Err(Error::new(ErrorKind::InvalidData, "the browser is missing")),
        }
    })
}

/// Lets `make` fill a folder with another name, which becomes `target` if all went well.
pub fn completely(target: &Path, make: impl FnOnce(&Path) -> Result<()>) -> Result<()> {
    let mut unfinished = target.as_os_str().to_owned();
    unfinished.push(".new");
    let unfinished = Path::new(&unfinished);
    if unfinished.exists() {
        std::fs::remove_dir_all(unfinished)?;
    }
    let result = make(unfinished).and_then(|()| std::fs::rename(unfinished, target));
    if result.is_err() {
        let _ = std::fs::remove_dir_all(unfinished);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testing::Folder;

    #[test]
    fn packed_and_unpacked_again() {
        let folder = Folder::new("package");
        folder.write(&format!("made/{ENGINE}"), "program");
        folder.write("made/parts/one.txt", &"many words ".repeat(5000));
        let package = folder.path.join("package");
        pack(&folder.path.join("made"), &package).unwrap();
        assert!(package.metadata().unwrap().len() < 2000);

        unpack(&package, &folder.path.join("engine-0.5.0")).unwrap();
        assert_eq!(folder.read(&format!("engine-0.5.0/{ENGINE}")), "program");
        assert_eq!(folder.read("engine-0.5.0/parts/one.txt").len(), 55_000);
        assert_eq!(folder.names(), ["engine-0.5.0", "made", "package"]);
    }

    #[test]
    fn a_damaged_package_leaves_no_version_behind() {
        let folder = Folder::new("damaged");
        folder.write(&format!("made/{ENGINE}"), "program");
        folder.write("made/one.txt", "one");
        let package = folder.path.join("package");
        let target = folder.path.join("engine-0.5.0");
        pack(&folder.path.join("made"), &package).unwrap();
        let whole = std::fs::read(&package).unwrap();
        std::fs::write(&package, &whole[..whole.len() / 2]).unwrap();
        assert!(unpack(&package, &target).is_err());
        assert_eq!(folder.names(), ["made", "package"]);

        // Whole, but not the browser.
        std::fs::remove_file(folder.path.join("made").join(ENGINE)).unwrap();
        pack(&folder.path.join("made"), &package).unwrap();
        assert!(unpack(&package, &target).is_err());
        assert_eq!(folder.names(), ["made", "package"]);
    }

    #[test]
    fn an_interrupted_attempt_is_no_obstacle() {
        let folder = Folder::new("interrupted");
        folder.write(&format!("made/{ENGINE}"), "program");
        folder.write("engine-0.5.0.new/left.txt", "from last time");
        let package = folder.path.join("package");
        pack(&folder.path.join("made"), &package).unwrap();
        unpack(&package, &folder.path.join("engine-0.5.0")).unwrap();
        assert_eq!(folder.names(), ["engine-0.5.0", "made", "package"]);
        assert!(!folder.path.join("engine-0.5.0/left.txt").exists());
    }
}
