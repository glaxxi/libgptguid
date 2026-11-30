#!/usr/bin/env python3
"""Generate src/types.rs from data/partition-types.tsv.

Usage:
    tools/gen-types.py            write src/types.rs
    tools/gen-types.py --check    fail if src/types.rs is out of date
    tools/gen-types.py --verify   cross-check the table against the local
                                  systemd-id128 and sfdisk, if installed

Only the Python standard library is used.
"""

import argparse
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TSV = ROOT / "data" / "partition-types.tsv"
EXCLUDED = ROOT / "data" / "excluded-guids.tsv"
OUT = ROOT / "src" / "types.rs"

COLUMNS = [
    "const",
    "guid",
    "name",
    "os",
    "dps",
    "arch",
    "part",
    "aliases",
    "description",
]

LIB = ROOT / "src" / "lib.rs"


def enum_variants(src, name):
    """Return the variant names of a fieldless enum declared in lib.rs.

    Args:
        src: Contents of src/lib.rs.
        name: Name of the enum.

    Returns:
        The variant names in declaration order.

    Raises:
        SystemExit: If the enum cannot be found or has a line that is not
            a variant, an attribute or a comment.
    """
    m = re.search(r"pub enum " + name + r" \{(.*?)\n\s*\}", src, re.S)
    if not m:
        sys.exit(f"{LIB}: enum {name} not found")
    variants = []
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith(("//", "#[")):
            continue
        # A line that is not understood must fail loudly: silently dropping
        # a variant would let the table reference an unknown one unnoticed.
        v = re.fullmatch(r"(\w+)\s*(?:=\s*\d+\s*)?,\s*(?://.*)?", line)
        if not v:
            sys.exit(f"{LIB}: cannot parse enum {name} line {line!r}")
        variants.append(v.group(1))
    return variants


def arch_names(src):
    """Return the canonical DPS name of each Arch variant from Arch::name().

    Only the body of ``Arch::name()`` is searched, so other functions
    mapping Arch variants to strings cannot interfere.

    Args:
        src: Contents of src/lib.rs.

    Returns:
        A dict mapping Arch variant names to their DPS names.

    Raises:
        SystemExit: If Arch::name() cannot be found.
    """
    m = re.search(
        r"pub const fn name\(self\) -> &'static str \{(.*?)\n    \}\n",
        src,
        re.S,
    )
    if not m:
        sys.exit(f"{LIB}: Arch::name() not found")
    return dict(
        re.findall(r'(?:Arch|Self)::(\w+) => "([a-z0-9-]+)",', m.group(1))
    )


def name_buf(src):
    """Return the size of the name buffer lib.rs normalizes names into.

    Args:
        src: Contents of src/lib.rs.

    Returns:
        The value of ``NAME_BUF``.

    Raises:
        SystemExit: If NAME_BUF cannot be found.
    """
    m = re.search(r"^const NAME_BUF: usize = (\d+);$", src, re.M)
    if not m:
        sys.exit(f"{LIB}: const NAME_BUF not found")
    return int(m.group(1))


# Items src/types.rs defines besides the per-type constants.
RESERVED_CONSTS = {"ALL", "DPS", "BY_GUID", "BY_NAME"}

PART_FORMATS = {
    "Root": "root-{}",
    "RootVerity": "root-{}-verity",
    "RootVeritySig": "root-{}-verity-sig",
    "Usr": "usr-{}",
    "UsrVerity": "usr-{}-verity",
    "UsrVeritySig": "usr-{}-verity-sig",
}

# Read from src/lib.rs by read_lib(): the Rust enums are the source of
# truth, so the generator cannot drift when a variant is added.
ARCHES = PARTS = OSES = ARCH_NAMES = NAME_MAX = None

GUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
CONST_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
# by_name() and by_name_for_arch() compute names of this shape themselves
# (`root`, `usr-secondary-verity`, `root-amd64`, ...); a table name or alias
# like that would shadow them, so only arch-specific DPS rows may use one.
RESERVED_RE = re.compile(r"^(root|usr)(-|$)")


def read_lib():
    """Read the enum variants and limits the table depends on from lib.rs.

    Sets the module globals ARCHES, PARTS, OSES, ARCH_NAMES and NAME_MAX
    (the longest name by_name() can match: lib.rs's stack buffer size).

    Raises:
        SystemExit: If lib.rs cannot be read or parsed.
    """
    global ARCHES, PARTS, OSES, ARCH_NAMES, NAME_MAX
    src = LIB.read_text(encoding="utf-8")
    ARCHES = enum_variants(src, "Arch")
    PARTS = enum_variants(src, "ArchPart")
    OSES = set(enum_variants(src, "Os"))
    ARCH_NAMES = arch_names(src)
    NAME_MAX = name_buf(src)
    if not ARCHES or len(PARTS) != 6 or not OSES:
        sys.exit(f"{LIB}: could not read Arch/ArchPart/Os definitions")
    if set(ARCH_NAMES) != set(ARCHES):
        sys.exit(
            f"{LIB}: Arch::name() does not cover exactly the Arch variants "
            f"(missing: {sorted(set(ARCHES) - set(ARCH_NAMES))}, "
            f"extra: {sorted(set(ARCH_NAMES) - set(ARCHES))})"
        )


def load_excluded(path):
    """Parse the list of deliberately excluded partition type GUIDs.

    Args:
        path: Path of the excluded-GUIDs TSV file.

    Returns:
        A dict mapping each excluded GUID to its upstream name.

    Raises:
        SystemExit: If the file is malformed.
    """
    excluded = {}
    header_seen = False
    lines = path.read_text(encoding="utf-8").splitlines()
    for lineno, line in enumerate(lines, 1):
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if not header_seen:
            if fields != ["guid", "upstream_name", "reason"]:
                sys.exit(f"{path}:{lineno}: unexpected header {fields}")
            header_seen = True
            continue
        if len(fields) != 3 or not GUID_RE.match(fields[0]) or not fields[2]:
            sys.exit(f"{path}:{lineno}: expected guid, name and a reason")
        if fields[0] in excluded:
            sys.exit(f"{path}:{lineno}: duplicate GUID {fields[0]}")
        excluded[fields[0]] = fields[1]
    return excluded


def load(path, excluded):
    """Parse and validate the partition type table.

    Args:
        path: Path of the TSV file.
        excluded: GUIDs from load_excluded(), which must not appear.

    Returns:
        A list of dicts keyed by COLUMNS, with "aliases" as a list.

    Raises:
        SystemExit: If the table is malformed or inconsistent.
    """
    rows, errors = [], []
    header_seen = False
    for lineno, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if not header_seen:
            if fields != COLUMNS:
                sys.exit(f"{path}:{lineno}: unexpected header {fields}")
            header_seen = True
            continue
        if len(fields) != len(COLUMNS):
            errors.append(
                f"{lineno}: expected {len(COLUMNS)} columns, got {len(fields)}"
            )
            continue
        row = dict(zip(COLUMNS, fields))
        row["lineno"] = lineno
        row["aliases"] = (
            [] if row["aliases"] == "-" else row["aliases"].split(",")
        )
        rows.append(row)

    def err(row, msg):
        errors.append(f"{row['lineno']}: {row['const']}: {msg}")

    consts, guids, names = {}, {}, {}
    for row in rows:
        if not CONST_RE.match(row["const"]) or row["const"] in RESERVED_CONSTS:
            err(row, "bad or reserved constant name")
        if row["os"] not in OSES:
            err(
                row,
                f"unknown os {row['os']!r} "
                f"(expected one of {', '.join(sorted(OSES))})",
            )
        if not GUID_RE.match(row["guid"]):
            err(
                row,
                f"bad GUID {row['guid']!r} (must be lowercase, hyphenated)",
            )
        if row["guid"] in excluded:
            err(
                row,
                f"GUID is listed in {EXCLUDED.name} "
                f"({excluded[row['guid']]}); remove it there first",
            )
        if row["dps"] not in ("y", "n"):
            err(row, "dps must be y or n")
        if (row["arch"] == "-") != (row["part"] == "-"):
            err(row, "arch and part must both be set or both be -")
        if row["arch"] != "-":
            if row["arch"] not in ARCHES or row["part"] not in PARTS:
                err(row, "unknown arch or part")
            if row["dps"] != "y":
                err(row, "arch-specific types must have dps=y")
            elif row["arch"] in ARCH_NAMES and row["part"] in PART_FORMATS:
                want = PART_FORMATS[row["part"]].format(
                    ARCH_NAMES[row["arch"]]
                )
                if row["name"] != want:
                    err(row, f"arch-specific type must be named {want!r}")
            if row["aliases"]:
                err(
                    row,
                    "arch-specific types get their aliases from "
                    "Arch::from_name",
                )
        desc = row["description"]
        if not desc.strip() or desc == "-":
            err(row, "description must not be empty")
        if '"' in desc or "\\" in desc:
            err(row, "description must not contain quotes or backslashes")
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in desc):
            err(row, "description must not contain control characters")
        for n in [row["name"], *row["aliases"]]:
            if not NAME_RE.match(n) or len(n) > NAME_MAX:
                err(
                    row,
                    f"bad name {n!r} "
                    f"(lowercase kebab-case, <= {NAME_MAX} chars)",
                )
            if row["arch"] == "-" and RESERVED_RE.match(n):
                err(row, f"name {n!r} is reserved for DPS root/usr names")
            if n in names:
                err(row, f"name {n!r} already used by {names[n]}")
            names[n] = row["const"]
        for key, seen in (("const", consts), ("guid", guids)):
            if row[key] in seen:
                err(row, f"duplicate {key} (also {seen[row[key]]})")
            seen[row[key]] = row["const"]

    matrix = {}
    for row in rows:
        if row["arch"] == "-":
            continue
        cell = (row["arch"], row["part"])
        if cell in matrix:
            err(row, f"{cell[0]}/{cell[1]} already taken by {matrix[cell]}")
        matrix[cell] = row["const"]
    missing = [
        f"{a}/{p}" for a in ARCHES for p in PARTS if (a, p) not in matrix
    ]
    if missing:
        errors.append(f"DPS matrix incomplete: {', '.join(missing)}")
    if errors:
        sys.exit(f"{path}: invalid table:\n  " + "\n  ".join(errors))
    return rows


def doc_escape(text):
    """Escape Markdown syntax so text renders literally in rustdoc.

    Args:
        text: Plain text, such as a type description.

    Returns:
        The text with Markdown and HTML metacharacters backslash-escaped.
    """
    return re.sub(r"([\\`*_\[\]<>#|~])", r"\\\1", text)


def render(rows):
    """Render the Rust source of src/types.rs.

    Args:
        rows: Validated rows from load().

    Returns:
        The file contents as a string.
    """
    out = [
        "//! Constants for all known partition types.",
        "//!",
        "//! @generated by `tools/gen-types.py` from "
        "`data/partition-types.tsv`.",
        "//! Do not edit by hand; edit the table and regenerate instead.",
        "//!",
        "//! Sources: `systemd-id128 show --uuid` (systemd 260, Discoverable",
        "//! Partitions Specification), the `gpt` crate 4.1.0, "
        "util-linux 2.42",
        "//! `sfdisk` and gptfdisk 1.0.10.",
        "",
        "// Descriptions are prose from upstream tables, not code.",
        "#![allow(clippy::doc_markdown)]",
        "",
        "use crate::{Arch, ArchPart, Os, PartitionType, guid};",
        "",
    ]
    for r in rows:
        arch = (
            "None"
            if r["arch"] == "-"
            else f"Some((Arch::{r['arch']}, ArchPart::{r['part']}))"
        )
        out += [
            f"/// {doc_escape(r['description'])}: `{r['guid']}`.",
            f"pub const {r['const']}: PartitionType = PartitionType {{",
            f"    guid: guid!(\"{r['guid']}\"),",
            f"    name: \"{r['name']}\",",
            f"    description: \"{r['description']}\",",
            f"    os: Os::{r['os']},",
            f"    dps: {'true' if r['dps'] == 'y' else 'false'},",
            f"    arch: {arch},",
            "};",
            "",
        ]

    out += [
        "/// Every partition type known to this crate.",
        "///",
        "/// The lookup tables below index into this slice, so lookups return",
        "/// references to its elements.",
        "// A static, not a const: a const would be copied into every crate",
        "// that uses it, so all() and the lookups could return different copies.",
        "pub static ALL: &[PartitionType] = &[",
    ]
    out += [f"    {r['const']}, // {i}" for i, r in enumerate(rows)]
    out += ["];", ""]

    # Indices instead of references: no second copy of each type, and no
    # pointers that need a dynamic relocation in position-independent code.
    index = {r["const"]: i for i, r in enumerate(rows)}
    if len(rows) > 0xFFFF:
        sys.exit(f"{TSV}: too many types for u16 table indices")
    by_cell = {
        (r["arch"], r["part"]): r["const"] for r in rows if r["arch"] != "-"
    }
    out += [
        "/// Indices into [`ALL`] of the architecture-specific DPS types,",
        "/// by `[Arch as usize][ArchPart as usize]`.",
        "pub(crate) const DPS: "
        "[[u16; ArchPart::ALL.len()]; Arch::ALL.len()] = [",
    ]
    for a in ARCHES:
        cells = ", ".join(str(index[by_cell[(a, p)]]) for p in PARTS)
        out.append(f"    [{cells}], // {a}")
    out += ["];", ""]

    # Lowercase hex in string order sorts like the bytes Guid's Ord compares.
    out += [
        "/// Indices into [`ALL`] sorted by GUID, for binary search.",
        f"pub(crate) const BY_GUID: [u16; {len(rows)}] = [",
    ]
    out += [
        f"    {index[r['const']]}, // {r['guid']}"
        for r in sorted(rows, key=lambda r: r["guid"])
    ]
    out += ["];", ""]

    # ASCII names sort in Python exactly as `str`'s Ord sorts them in Rust.
    names = sorted(
        (n, r["const"]) for r in rows for n in [r["name"], *r["aliases"]]
    )
    out += [
        "/// Canonical names and aliases sorted by name, each with the index",
        "/// into [`ALL`] of its type, for binary search.",
        "pub(crate) const BY_NAME: &[(&str, u16)] = &[",
    ]
    out += [f'    ("{n}", {index[c]}),' for n, c in names]
    out += ["];", ""]
    return "\n".join(out)


def run(cmd):
    """Run a verification tool and capture its output.

    A tool that is missing, cannot be started or exits non-zero (for
    example an older systemd-id128 without ``show --uuid``) is skipped with
    a note on stderr, matching how tests/systemd.rs treats it.

    Args:
        cmd: Command line as a list; cmd[0] is looked up on PATH.

    Returns:
        The tool's stdout, or None if the tool was skipped.
    """
    if shutil.which(cmd[0]) is None:
        print(f"skip: {cmd[0]} not installed", file=sys.stderr)
        return None
    try:
        # errors="replace": stray non-UTF-8 output must not crash --verify.
        proc = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace"
        )
    except OSError as e:
        print(f"skip: {cmd[0]}: {e}", file=sys.stderr)
        return None
    if proc.returncode != 0:
        print(
            f"skip: {' '.join(cmd)} exited with {proc.returncode}: "
            f"{proc.stderr.strip()}",
            file=sys.stderr,
        )
        return None
    return proc.stdout


def guid_lines(text, name_first):
    """Extract (name, guid) pairs from a tool's tabular output.

    Lines without a well-formed GUID in the expected column, such as
    headers or legends, are skipped.

    Args:
        text: The tool's stdout.
        name_first: True if the name precedes the GUID on each line
            (systemd-id128), False if the GUID comes first (sfdisk).

    Returns:
        A list of (name, guid) tuples with lowercase GUIDs.
    """
    pairs = []
    for line in text.splitlines():
        if name_first:
            fields = line.split()
            if len(fields) < 2:
                continue
            name, guid = fields[0], fields[1]
        else:
            fields = line.split(None, 1)
            if not fields:
                continue
            guid, name = fields[0], (
                fields[1].strip() if len(fields) > 1 else ""
            )
        if GUID_RE.match(guid.lower()):
            pairs.append((name, guid.lower()))
    return pairs


def verify(rows, excluded):
    """Cross-check the table against locally installed systemd and util-linux.

    Every GUID systemd-id128 or sfdisk knows must be in the table, and
    every systemd name that is also a canonical name or alias here must map
    to the same GUID. Architecture aliases and architecture-relative names
    are checked against systemd by the Rust integration test
    tests/systemd.rs, which exercises the real lookup code.

    Problems are reported on stderr, progress on stdout.

    GUIDs listed in data/excluded-guids.tsv are left out on purpose and
    are not reported as missing.

    Args:
        rows: Validated rows from load().
        excluded: GUIDs from load_excluded().

    Returns:
        The number of problems found.
    """
    by_name = {
        n: r["guid"] for r in rows for n in [r["name"], *r["aliases"]]
    }
    guids = {r["guid"] for r in rows}
    problems = 0
    ran = 0

    for tool, cmd, name_first in (
        ("systemd-id128", ["systemd-id128", "show", "--uuid"], True),
        ("sfdisk", ["sfdisk", "--label", "gpt", "--list-types"], False),
    ):
        out = run(cmd)
        if out is None:
            continue
        ran += 1
        entries = guid_lines(out, name_first)
        if not entries:
            print(f"{tool}: no entries parsed from its output", file=sys.stderr)
            problems += 1
        for name, uuid in entries:
            if uuid in excluded:
                continue
            if uuid not in guids:
                print(f"{tool}: {uuid} ({name}) missing from table", file=sys.stderr)
                problems += 1
            elif name_first:
                key = name.lower().replace("_", "-")
                if key in by_name and by_name[key] != uuid:
                    print(f"{tool}: {key} is {uuid}, table has {by_name[key]}", file=sys.stderr)
                    problems += 1
        print(f"{tool}: checked {len(entries)} entries")
    if not ran:
        # Passing without checking anything would hide errors in CI.
        print("nothing verified: neither systemd-id128 nor sfdisk ran", file=sys.stderr)
        problems += 1
    return problems


def main():
    """Parse command-line arguments and run the requested mode.

    Exits non-zero if the table is invalid, if --check finds src/types.rs
    stale, or if --verify finds problems.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="fail if src/types.rs is stale"
    )
    mode.add_argument(
        "--verify",
        action="store_true",
        help="cross-check against systemd-id128 and sfdisk",
    )
    args = parser.parse_args()

    read_lib()
    excluded = load_excluded(EXCLUDED)
    rows = load(TSV, excluded)
    if args.verify:
        sys.exit(1 if verify(rows, excluded) else 0)
    text = render(rows)
    if args.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            sys.exit(
                f"{OUT.relative_to(ROOT)} is out of date; "
                "run tools/gen-types.py"
            )
        return
    # Fixed encoding and "\n" endings: the output must not depend on the
    # locale or platform, or --check would flag a correct file as stale.
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(rows)} types)")


if __name__ == "__main__":
    main()
