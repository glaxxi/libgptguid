# gptguid

A `#![no_std]`, zero-dependency Rust library for looking up GPT partition type GUIDs.

Covers all **135** UAPI Discoverable Partitions Specification (DPS) UUIDs (all 21 architectures × root/usr/verity/verity-sig + architecture-independent types) plus **226** other well-known GPT partition types (Windows, macOS, the BSDs, Solaris, Android, ChromeOS, Fuchsia, Ceph, VMware, Linux LVM/RAID/LUKS, boot loaders, etc.) — **361** entries in total.

## Usage

```rust
use gptguid::{Arch, ArchPart, Guid, types};

// Lookup by GUID or on-disk GPT (mixed-endian) bytes
let g: Guid = "4f68bce3-e8cd-4db1-96e7-fbcaf984b709".parse().unwrap();
let pt = gptguid::by_guid(g).unwrap();
assert_eq!(pt.name, "root-x86-64");

let on_disk = types::ESP.guid.to_gpt_bytes();
assert_eq!(gptguid::by_gpt_bytes(on_disk), Some(&types::ESP));

// Lookup by name (case-insensitive, '-'/'_' interchangeable, systemd arch
// aliases, alternative names such as "efi" or "macos-zfs")
assert_eq!(gptguid::by_name("root-amd64"), Some(&types::ROOT_X86_64));
assert_eq!(gptguid::by_name("usr_aarch64_verity"), Some(&types::USR_ARM64_VERITY));
assert_eq!(gptguid::by_name("linux-luks"), Some(&types::LINUX_LUKS));

// systemd-repart style names relative to an architecture
assert_eq!(gptguid::by_name_for_arch("root", Arch::Arm64), Some(&types::ROOT_ARM64));
assert_eq!(
    gptguid::by_name_for_arch("usr-secondary-verity", Arch::X86_64),
    Some(&types::USR_X86_VERITY),
);

// Direct O(1) lookup for DPS (Arch, ArchPart)
let part = gptguid::dps(Arch::Arm64, ArchPart::RootVeritySig);
assert_eq!(part, &types::ROOT_ARM64_VERITY_SIG);
```

GUID and name lookups use binary search over sorted indexes. Their order, the
DPS table layout and the uniqueness of GUIDs and names are checked at compile
time.

## Adding or changing partition types

`src/types.rs` is generated; do not edit it by hand. The source of truth is
[`data/partition-types.tsv`](data/partition-types.tsv), whose header documents
the columns. Every GUID in it was cross-checked against online sources; types
that exist upstream but lack an authoritative source are listed, with the
reason, in [`data/excluded-guids.tsv`](data/excluded-guids.tsv) and kept out of
the table.

```sh
tools/gen-types.py            # regenerate src/types.rs
tools/gen-types.py --check    # fail if src/types.rs is out of date (for CI)
tools/gen-types.py --verify   # cross-check against local systemd-id128 and sfdisk
```

The generator needs only Python 3. `--verify` checks that every GUID known to
`systemd-id128 show --uuid` and `sfdisk --label gpt --list-types` is in the
table, and that systemd's canonical names map to the same GUIDs. Tools that are
missing or fail (such as an older `systemd-id128` without `show --uuid`) are
skipped. `cargo test` additionally resolves every name `systemd-id128` prints
through the library itself (`tests/systemd.rs`), and fails if `src/types.rs`
is stale (`tests/generated.rs`, skipped without `python3`).

## Sources

- DPS UUIDs: `systemd-id128 show --uuid` (systemd 260, UAPI Discoverable Partitions Specification)
- Other well-known GPT types: `gpt` crate 4.1.0, util-linux 2.42 `sfdisk`, gptfdisk 1.0.10 `parttypes.cc`, plus newer entries from upstream gptfdisk, util-linux and Wikipedia's GPT table (2026-11)

## License

Licensed under either of [Apache License, Version 2.0](LICENSE-APACHE) or
[MIT license](LICENSE-MIT) at your option.
