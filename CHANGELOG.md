# Changelog

All notable changes to this crate are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the crate
follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-11-30

First release.

### Added

- `#![no_std]`, zero-dependency and allocation-free lookup table of 361 GPT
  partition types: every type of the UAPI Discoverable Partitions
  Specification (all architectures, `/usr`, `-verity` and `-verity-sig`
  variants) and the well-known types from systemd, util-linux `sfdisk` and
  gptfdisk.
- `Guid`, stored in string order, with `const` parsing (`Guid::parse`, the
  compile-time checked `guid!` macro), conversion from and to the on-disk
  mixed-endian GPT layout, allocation-free encoding (`encode_lower`,
  `encode_upper`) and `Display`/`LowerHex`/`UpperHex` formatting.
- Lookups by GUID, on-disk bytes and GUID string (`by_guid`,
  `by_gpt_bytes`, `by_guid_str`, all `const fn`), by name and alias
  (`by_name`, including architecture aliases such as `root-amd64`), by
  systemd's architecture-relative names (`by_name_for_arch`,
  `by_name_native`), and by architecture and role (`dps`, `dps_native`).
- `Arch`, `ArchPart` and `Os` enums, each with an `ALL` list; `Arch` parses
  the DPS, `uname -m` and Debian architecture names.
- `tools/gen-types.py`, which generates `src/types.rs` from
  `data/partition-types.tsv` and cross-checks the table against the local
  `systemd-id128` and `sfdisk`.

[Unreleased]: https://github.com/glaxxi/libgptguid/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/glaxxi/libgptguid/releases/tag/v0.1.0
