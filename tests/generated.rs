//! Checks that `src/types.rs` matches `data/partition-types.tsv`.
//!
//! Runs `tools/gen-types.py --check`, so editing the table without
//! regenerating fails `cargo test`. Skipped when `python3` is missing, as
//! when building from a packaged crate on a minimal system.

use std::path::Path;
use std::process::Command;

#[test]
fn types_rs_is_up_to_date() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let script = root.join("tools/gen-types.py");
    if !script.exists() {
        eprintln!("skip: {} not found", script.display());
        return;
    }
    let out = match Command::new("python3").arg(&script).arg("--check").output() {
        Ok(out) => out,
        Err(e) => {
            eprintln!("skip: cannot run python3: {e}");
            return;
        }
    };
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
}
