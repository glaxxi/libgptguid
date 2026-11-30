//! Cross-checks name resolution against the local `systemd-id128`.
//!
//! systemd prints every partition type name it accepts on this machine,
//! including architecture aliases (`root-amd64`) and names relative to the
//! architecture systemd was built for (`root`, `usr-secondary-verity`). Each
//! name the crate knows must resolve through [`gptguid::by_name_for_arch`] to
//! the GUID systemd reports; a different GUID always fails the test.
//!
//! A newer or older systemd may know names this crate does not, or lack
//! names it has. By default such differences are only printed, so a distro
//! building against another systemd release is not blocked. Set
//! `GPTGUID_STRICT_SYSTEMD=1` to make them failures, e.g. in CI against a
//! known systemd.
//!
//! systemd's architecture is taken from its own `root` entry rather than
//! from the test's compile target, so cross-compiled test runs (for example
//! `--target i686-unknown-linux-gnu` on an x86-64 host) compare like with
//! like. The tests are skipped when `systemd-id128` is missing, fails,
//! prints nothing usable, or reports a `root` type this crate does not know.

use std::collections::HashMap;
use std::process::Command;

use gptguid::{Arch, ArchPart, Guid};

/// What `systemd-id128` reports on this machine.
///
/// Holds systemd's `name -> GUID` table and the architecture it resolves
/// relative names against.
struct Systemd {
    table: HashMap<String, Guid>,
    arch: Arch,
}

/// Prints a skip note and returns `None`.
fn skip<T>(why: &str) -> Option<T> {
    eprintln!("skipping: {why}");
    None
}

/// Runs `systemd-id128 show --uuid` and parses its output.
///
/// Returns `None`, with a note on stderr, if the test should be skipped.
fn systemd() -> Option<Systemd> {
    let out = match Command::new("systemd-id128")
        .args(["show", "--uuid"])
        .output()
    {
        Ok(out) if out.status.success() => out,
        Ok(out) => {
            let stderr = String::from_utf8_lossy(&out.stderr);
            return skip(&format!(
                "systemd-id128 show --uuid failed: {}",
                stderr.trim()
            ));
        }
        Err(err) => return skip(&format!("systemd-id128 not runnable: {err}")),
    };
    // Data lines are "<name> <uuid>"; anything else (header, legend, stray
    // non-UTF-8 bytes) is skipped.
    let text = String::from_utf8_lossy(&out.stdout);
    let table: HashMap<_, _> = text
        .lines()
        .filter_map(|line| {
            let mut fields = line.split_whitespace();
            let (name, uuid) = (fields.next()?, fields.next()?);
            Some((name.to_owned(), uuid.parse().ok()?))
        })
        .collect();
    if table.is_empty() {
        return skip("no entries parsed from systemd-id128 output");
    }

    let Some(&root) = table.get("root") else {
        return skip("systemd reports no native root type");
    };
    match gptguid::by_guid(root).and_then(|pt| pt.arch) {
        Some((arch, ArchPart::Root)) => Some(Systemd { table, arch }),
        _ => skip(&format!(
            "systemd's root type {root} is not a DPS root type known here"
        )),
    }
}

/// Whether differences in the set of known names fail the test.
fn strict() -> bool {
    std::env::var_os("GPTGUID_STRICT_SYSTEMD").is_some_and(|v| v == "1")
}

/// Records a name-set difference: a failure in strict mode, else a note.
fn difference(failures: &mut Vec<String>, msg: String) {
    if strict() {
        failures.push(msg);
    } else {
        eprintln!("note: {msg}");
    }
}

#[test]
fn every_systemd_name_resolves_to_the_same_guid() {
    let Some(Systemd { table, arch }) = systemd() else {
        return;
    };
    let mut failures = Vec::new();
    for (name, &guid) in &table {
        match gptguid::by_name_for_arch(name, arch) {
            Some(pt) if pt.guid == guid => {}
            Some(pt) => failures.push(format!(
                "{name}: systemd says {guid}, crate says {pt} (systemd arch {arch})"
            )),
            None => difference(
                &mut failures,
                format!("{name} ({guid}) is known to systemd but not to the crate"),
            ),
        }
    }
    assert!(failures.is_empty(), "{}", failures.join("\n"));
}

#[test]
fn arch_relative_names_match_systemd() {
    let Some(Systemd { table, arch }) = systemd() else {
        return;
    };
    let mut failures = Vec::new();
    for role in ["root", "usr"] {
        for middle in ["", "-secondary"] {
            for suffix in ["", "-verity", "-verity-sig"] {
                let name = format!("{role}{middle}{suffix}");
                let ours = gptguid::by_name_for_arch(&name, arch).map(|pt| pt.guid);
                match (ours, table.get(&name)) {
                    (Some(a), Some(&b)) if a != b => failures.push(format!(
                        "{name}: systemd says {b}, crate says {a} (systemd arch {arch})"
                    )),
                    (Some(_), None) => difference(
                        &mut failures,
                        format!("{name} resolves here but systemd (arch {arch}) lacks it"),
                    ),
                    (None, Some(_)) => difference(
                        &mut failures,
                        format!("{name} is known to systemd (arch {arch}) but not resolved here"),
                    ),
                    _ => {}
                }
            }
        }
    }
    assert!(failures.is_empty(), "{}", failures.join("\n"));
}
