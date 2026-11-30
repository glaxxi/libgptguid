//! The [`Guid`] type and its parser.

use core::fmt;
use core::str::FromStr;

/// A 128-bit GUID as used for GPT partition types.
///
/// The bytes are stored in *string order*, i.e. the order in which they
/// appear in the canonical `xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx` form.
/// GPT stores the first three fields little-endian on disk; use
/// [`Guid::to_gpt_bytes`] and [`Guid::from_gpt_bytes`] for that layout.
///
/// # Examples
///
/// ```
/// use gptguid::Guid;
///
/// let g: Guid = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B".parse().unwrap();
/// // No allocation needed: encode into a stack buffer ...
/// assert_eq!(&g.encode_lower(), b"c12a7328-f81f-11d2-ba4b-00a0c93ec93b");
/// // ... or use Display wherever a formatter is available.
/// assert_eq!(format!("{g:X}"), "C12A7328-F81F-11D2-BA4B-00A0C93EC93B");
/// ```
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Default)]
pub struct Guid([u8; 16]);

/// Error returned when a string is not a valid GUID.
///
/// Positions are byte offsets into the original input, braces included.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[non_exhaustive]
pub enum ParseGuidError {
    /// The input is neither 36 bytes long nor 38 with braces.
    InvalidLength,
    /// The input is 38 bytes long but not wrapped in `{` and `}`.
    InvalidBraces,
    /// A hyphen is missing or misplaced at the given byte position.
    InvalidGroup(usize),
    /// A non-hex-digit was found at the given byte position.
    InvalidCharacter(usize),
}

impl fmt::Display for ParseGuidError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidLength => f.write_str("invalid GUID length"),
            Self::InvalidBraces => f.write_str("expected GUID wrapped in '{' and '}'"),
            Self::InvalidGroup(p) => write!(f, "expected '-' at position {p}"),
            Self::InvalidCharacter(p) => {
                write!(f, "invalid hex digit at position {p}")
            }
        }
    }
}

impl core::error::Error for ParseGuidError {}

const fn hex_value(digit: u8) -> Option<u8> {
    match digit {
        b'0'..=b'9' => Some(digit - b'0'),
        b'a'..=b'f' => Some(digit - b'a' + 10),
        b'A'..=b'F' => Some(digit - b'A' + 10),
        _ => None,
    }
}

impl Guid {
    /// The all-zero GUID, which marks an unused GPT entry.
    pub const NIL: Guid = Guid([0; 16]);

    /// Creates a GUID from bytes in string order.
    ///
    /// String order is the order of the hex digits in the canonical text
    /// form. This is **not** the on-disk GPT layout, which stores the first
    /// three fields little-endian; use [`Guid::from_gpt_bytes`] for bytes
    /// read from a partition table.
    ///
    /// # Examples
    ///
    /// ```
    /// use gptguid::{Guid, types};
    ///
    /// let on_disk = types::ESP.guid.to_gpt_bytes();
    /// assert_ne!(Guid::from_bytes(on_disk), types::ESP.guid);
    /// assert_eq!(Guid::from_gpt_bytes(on_disk), types::ESP.guid);
    /// ```
    #[must_use]
    pub const fn from_bytes(bytes: [u8; 16]) -> Self {
        Guid(bytes)
    }

    /// Returns the bytes in string order.
    ///
    /// See [`Guid::from_bytes`]; use [`Guid::to_gpt_bytes`] for the on-disk
    /// GPT layout.
    #[must_use]
    pub const fn as_bytes(&self) -> &[u8; 16] {
        &self.0
    }

    /// Returns the bytes in string order, by value.
    ///
    /// The counterpart of [`Guid::from_bytes`]; use [`Guid::to_gpt_bytes`]
    /// for the on-disk GPT layout.
    #[must_use]
    pub const fn to_bytes(self) -> [u8; 16] {
        self.0
    }

    /// Returns `true` for the all-zero GUID [`Guid::NIL`], which marks an
    /// unused GPT entry.
    ///
    /// # Examples
    ///
    /// ```
    /// use gptguid::{Guid, types};
    ///
    /// assert!(Guid::NIL.is_nil());
    /// assert!(types::UNUSED.guid.is_nil());
    /// assert!(!types::ESP.guid.is_nil());
    /// ```
    #[must_use]
    pub const fn is_nil(&self) -> bool {
        let mut i = 0;
        while i < 16 {
            if self.0[i] != 0 {
                return false;
            }
            i += 1;
        }
        true
    }

    /// Creates a GUID from its on-disk GPT (mixed-endian) representation.
    ///
    /// # Examples
    ///
    /// ```
    /// use gptguid::{Guid, types};
    ///
    /// let on_disk = [
    ///     0x28, 0x73, 0x2a, 0xc1, 0x1f, 0xf8, 0xd2, 0x11,
    ///     0xba, 0x4b, 0x00, 0xa0, 0xc9, 0x3e, 0xc9, 0x3b,
    /// ];
    /// assert_eq!(Guid::from_gpt_bytes(on_disk), types::ESP.guid);
    /// ```
    #[must_use]
    pub const fn from_gpt_bytes(bytes: [u8; 16]) -> Self {
        Guid(swap_mixed_endian(bytes))
    }

    /// Returns the on-disk GPT (mixed-endian) representation.
    #[must_use]
    pub const fn to_gpt_bytes(&self) -> [u8; 16] {
        swap_mixed_endian(self.0)
    }

    /// Parses a GUID at compile time or run time.
    ///
    /// Accepts the canonical hyphenated form in either case, optionally
    /// wrapped in braces (`{...}`). Prefer [`guid!`](crate::guid!) for
    /// literals, which rejects invalid input at compile time.
    ///
    /// # Errors
    ///
    /// Returns [`ParseGuidError`] if `s` is not a well-formed GUID.
    pub const fn parse(s: &str) -> Result<Self, ParseGuidError> {
        let input = s.as_bytes();
        // Offset of the 36-byte canonical form within the input.
        let offset = match input.len() {
            36 => 0,
            38 if input[0] == b'{' && input[37] == b'}' => 1,
            38 => return Err(ParseGuidError::InvalidBraces),
            _ => return Err(ParseGuidError::InvalidLength),
        };

        let mut out = [0u8; 16];
        let mut pos = 0; // position in the 36-byte canonical form
        let mut nibble = 0;
        while pos < 36 {
            let byte = input[pos + offset];
            if matches!(pos, 8 | 13 | 18 | 23) {
                if byte != b'-' {
                    return Err(ParseGuidError::InvalidGroup(pos + offset));
                }
            } else {
                let Some(value) = hex_value(byte) else {
                    return Err(ParseGuidError::InvalidCharacter(pos + offset));
                };
                out[nibble / 2] |= if nibble % 2 == 0 { value << 4 } else { value };
                nibble += 1;
            }
            pos += 1;
        }
        Ok(Guid(out))
    }

    /// Returns the canonical lowercase hyphenated form as ASCII bytes.
    ///
    /// Unlike [`Display`](fmt::Display), this needs no formatter or
    /// allocation and works in `const` contexts.
    ///
    /// # Examples
    ///
    /// ```
    /// use gptguid::types;
    ///
    /// let buf = types::ESP.guid.encode_lower();
    /// assert_eq!(&buf, b"c12a7328-f81f-11d2-ba4b-00a0c93ec93b");
    /// assert_eq!(core::str::from_utf8(&buf), Ok("c12a7328-f81f-11d2-ba4b-00a0c93ec93b"));
    /// ```
    #[must_use]
    pub const fn encode_lower(&self) -> [u8; 36] {
        self.encode(false)
    }

    /// Returns the canonical uppercase hyphenated form as ASCII bytes.
    ///
    /// See [`Guid::encode_lower`].
    ///
    /// # Examples
    ///
    /// ```
    /// use gptguid::types;
    ///
    /// assert_eq!(&types::ESP.guid.encode_upper(), b"C12A7328-F81F-11D2-BA4B-00A0C93EC93B");
    /// ```
    #[must_use]
    pub const fn encode_upper(&self) -> [u8; 36] {
        self.encode(true)
    }

    /// Encodes the GUID in canonical hyphenated form.
    const fn encode(&self, upper: bool) -> [u8; 36] {
        let digits: &[u8; 16] = if upper {
            b"0123456789ABCDEF"
        } else {
            b"0123456789abcdef"
        };
        let mut out = [b'-'; 36];
        let mut pos = 0;
        let mut i = 0;
        while i < 16 {
            if matches!(pos, 8 | 13 | 18 | 23) {
                pos += 1;
            }
            out[pos] = digits[(self.0[i] >> 4) as usize];
            out[pos + 1] = digits[(self.0[i] & 0xf) as usize];
            pos += 2;
            i += 1;
        }
        out
    }

    /// Formats with width, fill and alignment.
    ///
    /// Precision is ignored because a truncated GUID is never useful.
    fn pad(&self, f: &mut fmt::Formatter<'_>, upper: bool) -> fmt::Result {
        let buf = self.encode(upper);
        // `encode` only emits ASCII hex digits and hyphens.
        let text = core::str::from_utf8(&buf).unwrap_or_else(|_| unreachable!());
        write_padded(f, text.len(), |f| f.write_str(text))
    }
}

/// Writes `body` padded to the formatter's width.
///
/// `body` must produce exactly `len` characters. Fill and alignment come
/// from the formatter (default left). Unlike [`fmt::Formatter::pad`],
/// precision does not truncate.
pub(crate) fn write_padded(
    f: &mut fmt::Formatter<'_>,
    len: usize,
    body: impl FnOnce(&mut fmt::Formatter<'_>) -> fmt::Result,
) -> fmt::Result {
    use fmt::Write as _;

    let pad = f.width().map_or(0, |w| w.saturating_sub(len));
    let (before, after) = match f.align() {
        Some(fmt::Alignment::Right) => (pad, 0),
        Some(fmt::Alignment::Center) => (pad / 2, pad - pad / 2),
        Some(fmt::Alignment::Left) | None => (0, pad),
    };
    let fill = f.fill();
    for _ in 0..before {
        f.write_char(fill)?;
    }
    body(f)?;
    for _ in 0..after {
        f.write_char(fill)?;
    }
    Ok(())
}

const fn swap_mixed_endian(b: [u8; 16]) -> [u8; 16] {
    [
        b[3], b[2], b[1], b[0], b[5], b[4], b[7], b[6], b[8], b[9], b[10], b[11], b[12], b[13],
        b[14], b[15],
    ]
}

impl FromStr for Guid {
    type Err = ParseGuidError;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        Guid::parse(s)
    }
}

impl fmt::Display for Guid {
    /// Formats as lowercase hyphenated string.
    ///
    /// `{:X}` gives uppercase. Width, fill and alignment are honoured;
    /// precision is ignored.
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        fmt::LowerHex::fmt(self, f)
    }
}

impl fmt::LowerHex for Guid {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        self.pad(f, false)
    }
}

impl fmt::UpperHex for Guid {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        self.pad(f, true)
    }
}

impl fmt::Debug for Guid {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let buf = self.encode(false);
        let text = core::str::from_utf8(&buf).unwrap_or_else(|_| unreachable!());
        write!(f, "Guid({text})")
    }
}

/// Converts bytes in string order, like [`Guid::from_bytes`].
///
/// Raw GPT entries are mixed-endian; convert those with
/// [`Guid::from_gpt_bytes`] instead.
impl From<[u8; 16]> for Guid {
    fn from(bytes: [u8; 16]) -> Self {
        Guid(bytes)
    }
}

/// Converts to bytes in string order, like [`Guid::as_bytes`].
impl From<Guid> for [u8; 16] {
    fn from(g: Guid) -> Self {
        g.0
    }
}

/// Creates a [`Guid`] from a string literal, checked at compile time.
///
/// # Examples
///
/// ```
/// use gptguid::{guid, types};
///
/// assert_eq!(guid!("4f68bce3-e8cd-4db1-96e7-fbcaf984b709"), types::ROOT_X86_64.guid);
/// ```
///
/// An invalid literal fails to compile:
///
/// ```compile_fail
/// let _ = gptguid::guid!("not-a-guid");
/// ```
#[macro_export]
macro_rules! guid {
    ($s:literal) => {
        const {
            match $crate::Guid::parse($s) {
                ::core::result::Result::Ok(g) => g,
                // const panics cannot format the byte position.
                ::core::result::Result::Err($crate::ParseGuidError::InvalidLength) => {
                    ::core::panic!("invalid GUID literal: not 36 characters (38 with braces)")
                }
                ::core::result::Result::Err($crate::ParseGuidError::InvalidBraces) => {
                    ::core::panic!("invalid GUID literal: expected '{{' and '}}' around it")
                }
                ::core::result::Result::Err($crate::ParseGuidError::InvalidGroup(_)) => {
                    ::core::panic!("invalid GUID literal: missing or misplaced '-'")
                }
                ::core::result::Result::Err($crate::ParseGuidError::InvalidCharacter(_)) => {
                    ::core::panic!("invalid GUID literal: invalid hex digit")
                }
                // ParseGuidError is non_exhaustive outside this crate.
                #[allow(unreachable_patterns)]
                ::core::result::Result::Err(_) => ::core::panic!("invalid GUID literal"),
            }
        }
    };
}
