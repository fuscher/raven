#![windows_subsystem = "windows"]

use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    env,
    fs::{self, File, OpenOptions},
    io::{self, Write},
    os::windows::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
    process::{Child, Command},
    thread::sleep,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

const EXE: &str = "RAVEN.exe";
const INDEX: &str = "_internal/raven-files.json";
const READY: &str = "staging/ready";
const STATE: &str = "current.json";
type Result<T> = io::Result<T>;

fn check(ok: bool) -> Result<()> {
    if ok {
        Ok(())
    } else {
        Err(io::Error::other("版本目录或更新清单无效"))
    }
}

fn log(message: impl std::fmt::Display) {
    let day = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
        / 86400;
    if fs::create_dir_all("logs").is_err() || plain(Path::new("logs")).is_err() {
        return;
    }
    let path = format!("logs/update-{day}.log");
    if (!Path::new(&path).exists() || plain(Path::new(&path)).is_ok())
        && let Ok(mut f) = OpenOptions::new().append(true).create(true).open(path)
    {
        let _ = writeln!(f, "{message}");
    }
    for item in fs::read_dir("logs").into_iter().flatten().flatten() {
        let name = item.file_name();
        if let Some(n) = name
            .to_str()
            .and_then(|s| s.strip_prefix("update-"))
            .and_then(|s| s.strip_suffix(".log"))
            .and_then(|s| s.parse::<u64>().ok())
            && day.saturating_sub(n) >= 30
        {
            let _ = fs::remove_file(item.path());
        }
    }
}

fn plain(p: &Path) -> Result<()> {
    check(fs::symlink_metadata(p)?.file_attributes() & 0x400 == 0)
}

fn version(s: &str) -> Result<(u32, u32, u32, u8, u32)> {
    let mut parts = s.split('.');
    let number = |n: &str| {
        n.parse::<u32>()
            .ok()
            .filter(|_| n.bytes().all(|c| c.is_ascii_digit()))
            .ok_or(io::ErrorKind::InvalidData)
    };
    let a = number(parts.next().unwrap_or(""))?;
    let b = number(parts.next().unwrap_or(""))?;
    let tail = parts.next().unwrap_or("");
    check(parts.next().is_none() && s.len() <= 48)?;
    let (patch, suffix) = tail.split_at(tail.bytes().take_while(u8::is_ascii_digit).count());
    let (stage, n) = if suffix.is_empty() {
        (3, 0)
    } else if let Some(n) = suffix.strip_prefix("rc") {
        (2, number(n)?)
    } else if let Some(n) = suffix.strip_prefix('b') {
        (1, number(n)?)
    } else if let Some(n) = suffix.strip_prefix('a') {
        (0, number(n)?)
    } else {
        return Err(io::ErrorKind::InvalidData.into());
    };
    Ok((a, b, number(patch)?, stage, n))
}

fn folder(v: &str) -> Result<PathBuf> {
    version(v)?;
    plain(Path::new("versions"))?;
    Ok(Path::new("versions").join(v))
}

fn field<'a>(data: &'a Value, key: &str) -> Result<&'a str> {
    data[key].as_str().ok_or(io::ErrorKind::InvalidData.into())
}

fn read(p: &Path) -> Result<Value> {
    plain(p)?;
    Ok(serde_json::from_slice(&fs::read(p)?)?)
}

fn save(state: &Value) -> Result<()> {
    let temp = ".current.tmp";
    let _ = fs::remove_file(temp);
    let mut f = File::create_new(temp)?;
    serde_json::to_writer(&mut f, state)?;
    f.sync_all()?;
    drop(f);
    fs::rename(temp, STATE)
}

fn hash(p: &Path) -> Result<String> {
    let mut h = Sha256::new();
    io::copy(&mut File::open(p)?, &mut h)?;
    Ok(format!("{:x}", h.finalize()))
}

// Walk actual entries, never join a manifest-supplied path onto a deletion target.
fn collect(root: &Path, dir: &Path, files: &mut Vec<String>) -> Result<()> {
    plain(dir)?;
    for item in fs::read_dir(dir)? {
        let p = item?.path();
        plain(&p)?;
        if p.is_dir() {
            collect(root, &p, files)?;
        } else {
            files.push(
                p.strip_prefix(root)
                    .unwrap()
                    .to_str()
                    .ok_or(io::ErrorKind::InvalidData)?
                    .replace('\\', "/"),
            );
        }
    }
    Ok(())
}

fn inventory(dir: &Path, v: &str, expected: Option<&str>, remove: bool) -> Result<()> {
    plain(dir)?;
    plain(&dir.join("_internal"))?;
    let index = dir.join(INDEX);
    let data = read(&index)?;
    check(data["format"] == "raven-hunt-win64-v1" && data["version"] == v)?;
    if let Some(digest) = expected {
        check(hash(&index)? == digest)?;
    }
    let files = data["files"]
        .as_object()
        .ok_or(io::ErrorKind::InvalidData)?;
    check(
        files.contains_key(EXE)
            && files.contains_key("_internal/PySide6/Qt6Core.dll")
            && !files.contains_key(INDEX),
    )?;
    let mut entries = Vec::new();
    collect(dir, dir, &mut entries)?;
    if !remove {
        check(entries.len() == files.len() + 1)?;
    }
    let mut dirs = std::collections::BTreeSet::new();
    let mut changed = false;
    for name in entries {
        if name == INDEX {
            continue;
        }
        let p = dir.join(&name);
        let managed = name == EXE || name == "启动帮助.txt" || name.starts_with("_internal/");
        if !managed || !files.contains_key(&name) || files[&name] != hash(&p)? {
            if !remove {
                return check(false);
            }
            changed |= files.contains_key(&name);
            continue;
        }
        if remove {
            fs::remove_file(&p)?;
            dirs.extend(
                p.ancestors()
                    .skip(1)
                    .take_while(|d| *d != dir)
                    .map(Path::to_owned),
            );
        }
    }
    if remove && !changed {
        fs::remove_file(index)?;
        dirs.insert(dir.join("_internal"));
        for d in dirs.iter().rev() {
            let _ = fs::remove_dir(d);
        }
        let _ = fs::remove_dir(dir);
    }
    Ok(())
}

fn prune(state: &Value) {
    if plain(Path::new("versions")).is_err() {
        return;
    }
    for item in fs::read_dir("versions").into_iter().flatten().flatten() {
        let name = item.file_name();
        if let Some(v) = name.to_str()
            && version(v).is_ok()
            && state["current"] != v
            && state["previous"] != v
            && let Err(e) = inventory(&item.path(), v, None, true)
        {
            log(format!("保留 {v}: {e}"))
        }
    }
}

fn command(v: &str) -> Result<Command> {
    let dir = folder(v)?;
    plain(&dir)?;
    plain(&dir.join(EXE))?;
    plain(&dir.join("_internal"))?;
    let mut cmd = Command::new(env::current_dir()?.join(&dir).join(EXE));
    cmd.current_dir(dir)
        .env_remove("RAVEN_TRIAL")
        .env("RAVEN_LAUNCHER", "1");
    Ok(cmd)
}

fn wait(child: &mut Child, trial: Option<&str>) -> Result<()> {
    let start = Instant::now();
    while start.elapsed() < Duration::from_secs(30) {
        if let Some(status) = child.try_wait()? {
            return check(trial.is_none() && status.success());
        }
        if let Some(v) = trial
            && fs::read_to_string(".started").as_deref().ok() == Some(v)
        {
            sleep(Duration::from_secs(3));
            return check(child.try_wait()?.is_none());
        }
        sleep(Duration::from_millis(100));
    }
    child.kill()?;
    child.wait()?;
    Err(io::ErrorKind::TimedOut.into())
}

fn activate(state: &mut Value) -> Result<()> {
    let ready = Path::new(READY);
    plain(ready)?;
    plain(&ready.join("prepared"))?;
    let job = read(&ready.join("job.json"))?;
    let v = field(&job, "version")?;
    let old = field(state, "current")?;
    check(job["base"] == old && version(v)? > version(old)?)?;
    let dir = folder(v)?;
    let source = ready.join("prepared/RAVEN");
    if source.try_exists()? {
        check(!dir.try_exists()?)?;
        inventory(&source, v, Some(field(&job, "inventory")?), false)?;
        fs::rename(source, &dir)?;
    } else {
        // A prior process may have stopped between rename and activation.
        inventory(&dir, v, Some(field(&job, "inventory")?), false)?;
    }
    let mut probe = command(v)?.args(["--update-probe", v]).spawn()?;
    wait(&mut probe, None)?;
    let next = json!({"current":v,"previous":old,"pending":true});
    save(&next)?;
    *state = next;
    log(format!("自检通过 {v}"));
    Ok(())
}

fn rollback(state: &mut Value) -> Result<()> {
    let previous = field(state, "previous")?;
    command(previous)?;
    let fallback = json!({"current":previous,"previous":null,"pending":false});
    save(&fallback)?;
    log(format!("回滚至 {previous}"));
    *state = fallback;
    Ok(())
}

fn clean_work() {
    if plain(Path::new("staging")).is_err() {
        return;
    }
    for item in fs::read_dir("staging").into_iter().flatten().flatten() {
        let name = item.file_name();
        let name = name.to_string_lossy();
        if name == "ready"
            || name
                .strip_prefix("job-")
                .is_some_and(|id| id.len() == 32 && id.bytes().all(|c| c.is_ascii_hexdigit()))
        {
            let p = item.path();
            if plain(&p).is_err() {
                continue;
            }
            for file in ["job.json", "restart", "package.zip"] {
                let _ = fs::remove_file(p.join(file));
            }
            let prepared = p.join("prepared");
            if plain(&prepared).is_ok() {
                let app = prepared.join("RAVEN");
                if plain(&app).is_ok()
                    && plain(&app.join("_internal")).is_ok()
                    && let Ok(data) = read(&app.join(INDEX))
                    && let Ok(v) = field(&data, "version")
                {
                    let _ = inventory(&app, v, None, true);
                }
                let _ = fs::remove_dir(prepared);
            }
            if fs::remove_dir(&p).is_err() && name == "ready" {
                // Keep unknown or modified files without blocking the next update.
                let id = SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .unwrap_or_default()
                    .as_nanos();
                let _ = fs::rename(&p, format!("staging/retained-{id}"));
            }
        }
    }
}

fn run() -> Result<()> {
    let option = env::args().nth(1).unwrap_or_default();
    let _lock = match OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .share_mode(0)
        .open(".launcher.lock")
    {
        Ok(f) => f,
        Err(e) if e.raw_os_error() == Some(32) && option.is_empty() => {
            // Let Qt's existing single-instance handler restore the window.
            let state = read(Path::new(STATE))?;
            command(field(&state, "current")?)?
                .env_remove("RAVEN_LAUNCHER")
                .status()?;
            return Ok(());
        }
        Err(e) => return Err(e),
    };
    if option == "--cleanup" {
        clean_work();
        prune(&Value::Null);
        let _ = fs::remove_dir("versions");
        let _ = fs::remove_dir("staging");
        let _ = fs::remove_file(STATE);
        return Ok(());
    }
    let mut state = read(Path::new(STATE))?;
    let v = field(&state, "current")?;
    version(v)?;
    if option == "--install" {
        let target = env::args().nth(2).ok_or(io::ErrorKind::InvalidInput)?;
        inventory(&folder(&target)?, &target, None, false)?;
        if version(&target)? > version(v)? {
            let mut probe = command(&target)?
                .args(["--update-probe", &target])
                .spawn()?;
            wait(&mut probe, None)?;
            save(&json!({"current":target, "previous":v, "pending":true}))?;
        }
        return Ok(());
    }
    if option == "--uninstall" {
        return check(command(v)?.arg("--uninstall").status()?.success());
    }
    if option == "--check" {
        inventory(&folder(v)?, v, None, false)?;
        return wait(&mut command(v)?.args(["--update-probe", v]).spawn()?, None);
    }
    if option == "--rollback" || state["pending"] == "starting" || command(v).is_err() {
        rollback(&mut state)?;
    }
    let mut launch = true;
    loop {
        if plain(Path::new("staging")).is_ok() && plain(Path::new(READY)).is_ok() {
            launch |= Path::new(READY).join("restart").is_file();
            if let Err(e) = activate(&mut state) {
                log(format!("更新失败 {e}"))
            }
        }
        clean_work();
        if !launch {
            if state["pending"] != true {
                prune(&state);
            }
            return Ok(());
        }
        let v = field(&state, "current")?.to_owned();
        let trial = state["pending"] == true;
        let mut cmd = command(&v)?;
        if trial {
            let _ = fs::remove_file(".started");
            state["pending"] = json!("starting");
            save(&state)?;
            cmd.env("RAVEN_TRIAL", &v);
        }
        let mut child = match cmd.spawn() {
            Ok(c) => c,
            Err(e) if trial => {
                log(e);
                rollback(&mut state)?;
                continue;
            }
            Err(e) => return Err(e),
        };
        if trial {
            let result = wait(&mut child, Some(&v));
            let _ = fs::remove_file(".started");
            if let Err(e) = result {
                log(e);
                rollback(&mut state)?;
                continue;
            }
            state["pending"] = json!(false);
            save(&state)?;
            log(format!("启动确认 {v}"));
        }
        prune(&state);
        if !child.wait()?.success() {
            return Ok(());
        }
        launch = false;
    }
}

#[link(name = "user32")]
unsafe extern "system" {
    fn MessageBoxW(hwnd: isize, text: *const u16, title: *const u16, flags: u32) -> i32;
}

fn main() -> Result<()> {
    env::set_current_dir(env::current_exe()?.parent().unwrap())?;
    if let Err(e) = run() {
        log(&e);
        if env::args().len() == 1 {
            let message: Vec<u16> = format!("无法启动渡鸦，请重新安装或解压到新目录。\n{e}\0")
                .encode_utf16()
                .collect();
            unsafe {
                MessageBoxW(0, message.as_ptr(), [82, 65, 86, 69, 78, 0].as_ptr(), 16);
            }
        }
        return Err(e);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn version_paths_and_order() {
        for v in ["..", "1.2.3/../", "1.2.3:foo", "1.2.3.", "1.2.3b", "+1.2.3"] {
            assert!(version(v).is_err())
        }
        let versions = [
            "0.2.0a1", "0.2.0b2", "0.2.0b10", "0.2.0rc1", "0.2.0", "0.10.0",
        ];
        for pair in versions.windows(2) {
            assert!(version(pair[0]).unwrap() < version(pair[1]).unwrap())
        }
    }
}
