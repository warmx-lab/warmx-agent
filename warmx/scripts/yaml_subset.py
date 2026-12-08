#!/usr/bin/env python3
"""yaml_subset.py - the one reader and writer of the repository's restricted YAML.

Recurring task: every tool that reads or writes a hand-edited YAML file of this
repository or of a manuscript project (develop's doc map, manuscript files,
ledgers, registers, venue and kind tables) goes through load() and dump(), so
that no tool needs PyYAML and a file read here means what PyYAML reads in it.
Stdlib only, Python 3.6+.

The subset.  load() accepts:
  - 2-space indentation: a nested block stands two spaces deeper than its key,
    a list two spaces deeper than its key, the further keys of a list item's
    mapping two spaces past its dash;
  - `key: value`, and `key:` followed by an indented block or by nothing (null);
    a key is a bare word [A-Za-z_][A-Za-z0-9_-]* that YAML 1.1 does not type;
  - `- ` lists whose items are scalars or mappings (`- key: value`);
  - flow lists of scalars on one line: [a, 'b, c', "d"], [];
  - full-line comments (`#` first on the line) outside block scalars;
  - single-quoted scalars (`''` is a quote) and double-quoted scalars without
    a backslash, each on one line;
  - block scalars `|`, `|-` and `>` as the value of a key or a list item, read as
    PyYAML reads them: content two spaces past its key or dash; `|` keeps the lines
    and their relative indentation and ends in one newline, `|-` ends without it,
    `>` joins lines by a space, a blank line giving a newline, and ends in one newline.
  Bare scalars: an integer -?(0|[1-9][0-9]*), a decimal -?(0|[1-9][0-9]*).[0-9]+,
  true, false, null; any other bare scalar is a string.

Refused, naming the file and line: a tab or a carriage return anywhere, or a
character YAML does not admit or reads as a line break; anchors, aliases, tags,
flow mappings, `? ` keys, `---`, `...` and directives; block scalar headers
other than the three (`|+`, `>-`, `>+`, indentation indicators, a comment after
the header); a line beginning with `#` inside a block scalar; a more-indented
line in a `>` block; a first block line indented past its block, or a blank
line of more spaces than the block's indentation; duplicate keys; a quoted key;
a list inside a list item; an empty item `-`; a scalar continued on the next
line; and every bare scalar PyYAML's YAML 1.1 resolvers would type other than
the admitted forms (yes, no, on, off, y, n, true, false, null in any other
letter case, `~`; 0b, 0x, 0o, a leading 0, `_`, 1:20; .5, 1., 1.0e+5, .inf,
.nan; dates and timestamps; `<<`; `=`), one made only of digits, signs, points
and exponent letters that is no admitted number (1.0e5, +1, 1-2), one that
begins with an indicator (> | & * ! % @ # , [ ] { } ` or `- `, `? `, `: `), and
one that holds `: ` or ` #` or ends in `:`.  Quoting such a value makes it a
string.

dump(obj) writes a mapping or a list in block form: keys in their order; a
string bare only when load() returns it unchanged, else in single quotes; a
multi-line string as `|` (one final newline) or `|-` (none); a float in
positional notation.  It refuses what has no form here (an empty mapping, a
list inside a list, a tab or a character load() refuses, trailing blank lines,
a leading space on a block's first line, trailing spaces or a line beginning
with `#` in a multi-line string, a non-finite float, a key outside the key
form, any other type) and verifies load(dump(obj)) == obj.

Contract: load(text, name) returns dict, list or None (an empty document);
load_file(path) reads UTF-8; dump(obj) returns text ending in a newline; each
refusal raises YamlSubsetError (a ValueError) with `name` and `line` (1-based,
None for dump and for a whole-file problem).  Not established: that a file
loaded here satisfies any schema (its reader checks that), or the meaning of a
file PyYAML reads that this subset refuses.

CLI: yaml_subset.py FILE...  loads each file and prints `ok FILE` or the refusal.
Exit: 0 every file loads; 1 a file is refused; 2 usage, or a file cannot be read.
"""
import decimal
import math
import re
import sys

INDENT = 2
KEY_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(?: +(.*))?$")
INT_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)$")
FLOAT_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)\.[0-9]+$")
BLOCK_HEADERS = ("|", "|-", ">")
# Words YAML 1.1 reads as booleans or null, refused in every letter case but the
# admitted true, false and null; PyYAML itself leaves y and n strings.
WORDS = ("yes", "no", "on", "off", "y", "n", "true", "false", "null")
# PyYAML's implicit resolvers of YAML 1.1 (resolver.py): bool, float, int,
# merge, null, timestamp and value.  A bare scalar one of them matches is typed
# by PyYAML, so it is admitted only in the forms above.
YAML11_RE = re.compile(r"""^(?:
    yes|Yes|YES|no|No|NO|true|True|TRUE|false|False|FALSE|on|On|ON|off|Off|OFF
  | [-+]?(?:[0-9][0-9_]*)\.[0-9_]*(?:[eE][-+][0-9]+)?
  | \.[0-9][0-9_]*(?:[eE][-+][0-9]+)?
  | [-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+\.[0-9_]*
  | [-+]?\.(?:inf|Inf|INF)
  | \.(?:nan|NaN|NAN)
  | [-+]?0b[0-1_]+
  | [-+]?0[0-7_]+
  | [-+]?(?:0|[1-9][0-9_]*)
  | [-+]?0x[0-9a-fA-F_]+
  | [-+]?[1-9][0-9_]*(?::[0-5]?[0-9])+
  | <<
  | ~|null|Null|NULL
  | [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]
  | [0-9][0-9][0-9][0-9]-[0-9][0-9]?-[0-9][0-9]?
    (?:[Tt]|[ \t]+)[0-9][0-9]?:[0-9][0-9]:[0-9][0-9](?:\.[0-9]*)?
    (?:[ \t]*(?:Z|[-+][0-9][0-9]?(?::[0-9][0-9])?))?
  | =
  )$""", re.X)
NUMBERLIKE_RE = re.compile(r"^[-+0-9.eE]*[-+0-9.][-+0-9.eE]*$")
RADIX_RE = re.compile(r"^[-+]?0[bBoOxX][0-9a-fA-F_]*$")   # 0b, 0o, 0x of YAML 1.1 and 1.2
INDICATORS = "#&*!|>%@`,[]{}'\""
# The code points YAML admits outside the tab and the line breaks (PyYAML's reader),
# less NEL, LS, PS (line breaks to YAML) and the byte-order mark U+FEFF; a character
# outside them is refused, the tab and the carriage return by name first.
ADMITTED = ((0x0A, 0x0A), (0x20, 0x7E), (0xA0, 0x2027), (0x202A, 0xD7FF),
            (0xE000, 0xFEFE), (0xFF00, 0xFFFD), (0x10000, 0x10FFFF))
BAD_CHAR_RE = re.compile("[^%s]" % "".join("%s-%s" % (chr(a), chr(b)) for a, b in ADMITTED))


class YamlSubsetError(ValueError):
    """A text outside the subset, or an object dump() cannot write.  `name` is
    the file or label, `line` the 1-based line or None."""

    def __init__(self, message, name=None, line=None):
        self.message, self.name, self.line = message, name, line
        where = "%s:%d" % (name, line) if name and line else (name or "")
        super(YamlSubsetError, self).__init__("%s: %s" % (where, message) if where else message)


class _Refused(Exception):
    """A bare scalar outside the subset; the caller adds the file and line."""


def _plain_value(s, flow=False):
    """The value of the bare scalar S (stripped, non-empty, one line): an int,
    a float, True, False, None or S itself; _Refused when the subset refuses it.
    FLOW applies the further rules of an item of a flow list."""
    if INT_RE.match(s):
        return int(s)
    if FLOAT_RE.match(s):
        return float(s)
    if s in ("true", "false"):
        return s == "true"
    if s == "null":
        return None
    if s.lower() in WORDS or YAML11_RE.match(s) or RADIX_RE.match(s):
        raise _Refused("is typed by YAML (a boolean, a null, a number other than the "
                       "admitted forms, a date, `<<` or `=`)")
    if NUMBERLIKE_RE.match(s):
        raise _Refused("is made of digits, signs, points and exponent letters but is no "
                       "admitted number (-?(0|[1-9][0-9]*) or -?(0|[1-9][0-9]*).[0-9]+)")
    if s[0] in INDICATORS or s[0] in "-?:" and s[1:2] in ("", " "):
        raise _Refused("begins with the indicator %r" % s[0])
    if flow and s[0] == ":":
        raise _Refused("begins with ':' inside a flow list")
    if ": " in s or s.endswith(":"):
        raise _Refused("holds `: ` or ends in `:`")
    if " #" in s:
        raise _Refused("holds ` #` (a comment is a whole line)")
    if flow and any(c in s for c in "?[]{}"):
        raise _Refused("holds `?`, a bracket or a brace inside a flow list")
    return s


class _Parser(object):
    def __init__(self, text, name):
        self.name = name
        self.final_newline = text.endswith("\n")
        self.raw = text.split("\n")
        if self.final_newline:
            self.raw.pop()
        self.n = len(self.raw)
        self.virtual = {}           # line index -> (indent, text) of a list item's first key
        for i, line in enumerate(self.raw):
            if "\t" in line:
                self.fail(i, "a tab character (indent with spaces; no tab is admitted)")
            if "\r" in line:
                self.fail(i, "a carriage return (write the file with LF line ends)")
            m = BAD_CHAR_RE.search(line)
            if m:
                self.fail(i, "the character U+%04X, which YAML refuses or reads as a line "
                             "break" % ord(m.group()))
            if line.rstrip(" ") in ("---", "...") or line.startswith(("--- ", "... ")):
                self.fail(i, "a document marker (one document per file, no `---` or `...`)")
            if line.startswith("%"):
                self.fail(i, "a directive (`%...`)")

    def fail(self, i, message):
        raise YamlSubsetError(message, self.name, i + 1 if i is not None else None)

    # ---------------------------------------------------------------- lines
    def line(self, i):
        """(indent, text without trailing spaces) of line I."""
        if i in self.virtual:
            return self.virtual[i]
        body = self.raw[i].lstrip(" ")
        return len(self.raw[i]) - len(body), body.rstrip(" ")

    def skip(self, i):
        """The first line from I that is neither blank nor a comment."""
        while i < self.n and i not in self.virtual:
            s = self.raw[i].strip(" ")
            if s and not s.startswith("#"):
                break
            i += 1
        return i

    @staticmethod
    def is_item(text):
        return text == "-" or text.startswith("- ")

    # ------------------------------------------------------------ structure
    def document(self):
        i = self.skip(0)
        if i == self.n:
            return None
        indent, text = self.line(i)
        if indent:
            self.fail(i, "the document's first line is indented")
        if self.is_item(text):
            value, i = self.sequence(i, 0)
        elif KEY_RE.match(text):
            value, i = self.mapping(i, 0)
        else:
            self.not_a_key(i, text, "the document is a mapping or a list in block form")
        i = self.skip(i)
        if i < self.n:
            self.not_a_key(i, self.line(i)[1], "content after the document's top-level block")
        return value

    def mapping(self, i, indent):
        out = {}
        while True:
            i = self.skip(i)
            if i >= self.n:
                return out, i
            ind, text = self.line(i)
            if ind < indent:
                return out, i
            if ind > indent:
                self.over_indented(i, ind, indent)
            m = KEY_RE.match(text)
            if not m:
                self.not_a_key(i, text, "expected `key: value`")
            key = m.group(1)
            if key.lower() in WORDS:
                self.fail(i, "the key %r is a word YAML 1.1 types (a boolean or a null)" % key)
            if key in out:
                self.fail(i, "the key %r a second time (a duplicate key)" % key)
            out[key], i = self.value(i, indent, m.group(2) or "")

    def sequence(self, i, indent):
        out = []
        while True:
            i = self.skip(i)
            if i >= self.n:
                return out, i
            ind, text = self.line(i)
            if ind < indent:
                return out, i
            if ind > indent:
                self.over_indented(i, ind, indent)
            if not self.is_item(text):
                return out, i
            if text == "-":
                self.fail(i, "an empty list item `-` (write the value after `- `, or `- null`)")
            item = text[2:]
            if item.startswith(" "):
                self.fail(i, "more than one space after `-` (2-space indentation)")
            if self.is_item(item):
                self.fail(i, "a list inside a list item (an item is a scalar or a mapping)")
            if KEY_RE.match(item):
                self.virtual[i] = (indent + INDENT, item)
                value, i = self.mapping(i, indent + INDENT)
            else:
                value, i = self.value(i, indent, item)
            out.append(value)

    def value(self, i, owner, rest):
        """The value after `key:` or `- ` on line I, whose key or dash stands at
        OWNER; returns (value, index of the next unread line)."""
        if rest in BLOCK_HEADERS:
            return self.block(i, owner, rest)
        if rest[:1] in ("|", ">"):
            self.fail(i, "the block scalar header %r (admitted: |, |- and >, alone on "
                         "the line)" % rest)
        if rest:
            return self.scalar(i, rest), i + 1
        j = self.skip(i + 1)
        if j < self.n:
            ind, text = self.line(j)
            if ind > owner:
                if ind != owner + INDENT:
                    self.over_indented(j, ind, owner + INDENT)
                if self.is_item(text):
                    return self.sequence(j, ind)
                if KEY_RE.match(text):
                    return self.mapping(j, ind)
                self.not_a_key(j, text, "a nested block is a mapping or a list")
        return None, i + 1

    def block(self, i, owner, style):
        """A block scalar whose header is on line I; content at OWNER + 2."""
        n = owner + INDENT
        parts, blank, j = [], 0, i + 1
        while j < self.n:
            raw = self.raw[j]
            if not raw.strip(" "):
                if len(raw) > n:
                    self.fail(j, "a blank line of %d spaces inside a block scalar indented "
                                 "%d (trailing spaces)" % (len(raw), n))
                blank += 1
                j += 1
                continue
            ind = len(raw) - len(raw.lstrip(" "))
            if not parts and ind != n and ind > owner:
                self.fail(j, "the first line of a block scalar is indented %d spaces; its "
                             "block takes %d (two past its key or dash)" % (ind, n))
            if ind < n:
                break
            body = raw[n:]
            if body.lstrip(" ").startswith("#"):
                self.fail(j, "a line beginning with # inside a block scalar (YAML reads it "
                             "as text; quote the value or reword the line)")
            if style == ">" and body.startswith(" "):
                self.fail(j, "a more-indented line inside a folded (>) block scalar "
                             "(use | to keep indentation)")
            parts.append((blank, body, j))
            blank = 0
            j += 1
        if not parts:
            return "", j
        out = []
        for k, (gap, body, _) in enumerate(parts):
            if k == 0:
                out.append("\n" * gap)
            elif style == ">":
                out.append("\n" * gap if gap else " ")
            else:
                out.append("\n" * (gap + 1))
            out.append(body)
        if style != "|-" and (parts[-1][2] < self.n - 1 or self.final_newline):
            out.append("\n")
        return "".join(out), j

    # -------------------------------------------------------------- scalars
    def scalar(self, i, s):
        if s[0] == "[":
            return self.flow(i, s)
        if s[0] == "{":
            self.fail(i, "a flow mapping {...} (write the mapping in block form)")
        if s[0] in "'\"":
            value, end = self.quoted(i, s, 0)
            if end != len(s):
                self.fail(i, "text after a quoted scalar: %r (a comment is a whole line)"
                          % s[end:])
            return value
        return self.plain(i, s, False)

    def plain(self, i, s, flow):
        try:
            return _plain_value(s, flow)
        except _Refused as e:
            self.fail(i, "the bare scalar %r %s; quote it to keep it a string" % (s, e))

    def quoted(self, i, s, start):
        """(value, end index) of the quoted scalar that opens at S[START]."""
        q, j, out = s[start], start + 1, []
        while True:
            k = s.find(q, j)
            if k < 0:
                self.fail(i, "an unterminated %s-quoted scalar (a quoted scalar ends on its "
                             "line)" % ("single" if q == "'" else "double"))
            if q == "'" and s.startswith("''", k):
                out.append(s[j:k] + "'")
                j = k + 2
                continue
            out.append(s[j:k])
            break
        value = "".join(out)
        if q == '"' and "\\" in value:
            self.fail(i, "a backslash inside double quotes (escapes are not admitted; use "
                         "single quotes)")
        return value, k + 1

    def flow(self, i, s):
        if not s.endswith("]"):
            self.fail(i, "a flow list that does not close with ] on its line")
        inner, items, j = s[1:-1], [], 0
        if not inner.strip(" "):
            return items
        while True:
            while j < len(inner) and inner[j] == " ":
                j += 1
            if j < len(inner) and inner[j] in "'\"":
                value, j = self.quoted(i, inner, j)
                while j < len(inner) and inner[j] == " ":
                    j += 1
                if j < len(inner) and inner[j] != ",":
                    self.fail(i, "text after a quoted item of a flow list")
            else:
                k = inner.find(",", j)
                k = len(inner) if k < 0 else k
                token = inner[j:k].strip(" ")
                if not token:
                    self.fail(i, "an empty item in a flow list")
                value, j = self.plain(i, token, True), k
            items.append(value)
            if j >= len(inner):
                return items
            j += 1
            if not inner[j:].strip(" "):
                self.fail(i, "an empty item in a flow list (a trailing comma)")

    # ---------------------------------------------------------- diagnostics
    def over_indented(self, i, ind, want):
        self.fail(i, "indented %d spaces where %d are expected (2-space indentation; a "
                     "scalar is not continued on the next line)" % (ind, want))

    def not_a_key(self, i, text, what):
        if text == "?" or text.startswith("? "):
            self.fail(i, "a complex key `? ` (keys are bare words)")
        if self.is_item(text):
            self.fail(i, "a list item where a key is expected (a list stands two spaces "
                         "under its key)")
        if text[:1] in "'\"":
            self.fail(i, "a quoted key (keys are bare words [A-Za-z_][A-Za-z0-9_-]*)")
        if KEY_RE.match(text):
            self.fail(i, "%s, found %r" % (what, text[:60]))
        m = re.match(r"^(\S+?):(?: |$)", text)
        if m:
            self.fail(i, "the key %r is outside [A-Za-z_][A-Za-z0-9_-]*" % m.group(1))
        self.fail(i, "%s, found %r" % (what, text[:60]))


def load(text, name="<string>"):
    """The value of TEXT (dict, list or None); YamlSubsetError outside the subset."""
    return _Parser(text, name).document()


def load_file(path):
    """load() of the UTF-8 file PATH, named by PATH in a refusal; OSError when it
    cannot be read."""
    with open(path, "rb") as f:
        data = f.read()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise YamlSubsetError("not UTF-8 (byte %d)" % e.start, path,
                              data[:e.start].count(b"\n") + 1)
    return load(text, path)


# ------------------------------------------------------------------ dump
def _refuse(message):
    raise YamlSubsetError(message, "<dump>")


def _check_text(s):
    if "\t" in s:
        _refuse("a tab in the string %r" % s[:40])
    m = BAD_CHAR_RE.search(s)
    if m:
        _refuse("the character U+%04X in the string %r" % (ord(m.group()), s[:40]))


def _dump_float(v):
    if not math.isfinite(v):
        _refuse("the non-finite float %r" % v)
    text = repr(v)
    if FLOAT_RE.match(text):
        return text
    text = format(decimal.Decimal(text), "f")
    return text if "." in text else text + ".0"


def _dump_scalar(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return "%d" % v
    if isinstance(v, float):
        return _dump_float(v)
    if isinstance(v, str):
        _check_text(v)
        try:
            bare = v and v == v.strip(" ") and _plain_value(v) == v
        except _Refused:
            bare = False
        return v if bare else "'%s'" % v.replace("'", "''")
    _refuse("a value of type %s" % type(v).__name__)


def _dump_block(s):
    """(header, lines) of the multi-line string S."""
    _check_text(s)
    if s.endswith("\n\n"):
        _refuse("trailing blank lines in the string %r (no block form keeps them)" % s[:40])
    header, body = ("|", s[:-1]) if s.endswith("\n") else ("|-", s)
    rows = body.split("\n")
    first = next((r for r in rows if r), None)
    if first is None:
        _refuse("a string of line breaks alone (no block form keeps it)")
    if first.startswith(" "):
        _refuse("the first line of a multi-line string begins with a space: %r" % first[:40])
    for r in rows:
        if r != r.rstrip(" "):
            _refuse("trailing spaces on the line %r of a multi-line string" % r[:40])
        if r.lstrip(" ").startswith("#"):
            _refuse("the line %r of a multi-line string begins with #" % r[:40])
    return header, rows


def _dump_value(v, indent, lead, out):
    """Append the lines of value V whose key or dash line begins with LEAD (the
    indentation, then `key:` or `-`), its block at INDENT."""
    if isinstance(v, dict):
        out.append(lead)
        _dump_map(v, indent, out)
    elif isinstance(v, list):
        if lead.endswith("-"):
            _refuse("a list inside a list")
        if v:
            out.append(lead)
            _dump_list(v, indent, out)
        else:
            out.append(lead + " []")
    elif isinstance(v, str) and "\n" in v:
        header, rows = _dump_block(v)
        out.append(lead + " " + header)
        out.extend(" " * indent + r if r else "" for r in rows)
    else:
        out.append(lead + " " + _dump_scalar(v))


def _dump_map(d, indent, out):
    if not d:
        _refuse("an empty mapping (no block form; omit the key or write null)")
    for k, v in d.items():
        if not (isinstance(k, str) and KEY_NAME_RE.match(k)) or k.lower() in WORDS:
            _refuse("the key %r (keys are bare words [A-Za-z_][A-Za-z0-9_-]* that YAML 1.1 "
                    "does not type)" % (k,))
        if isinstance(v, dict) and not v:
            _refuse("an empty mapping under the key %r" % k)
        _dump_value(v, indent + INDENT, " " * indent + k + ":", out)


def _dump_list(items, indent, out):
    for v in items:
        if isinstance(v, dict):
            sub = []
            _dump_map(v, indent + INDENT, sub)
            out.append(" " * indent + "- " + sub[0][indent + INDENT:])
            out.extend(sub[1:])
        else:
            _dump_value(v, indent + INDENT, " " * indent + "-", out)


def _same(a, b):
    """A strict equality: the types of scalars, the order of keys and the sign of
    a zero agree."""
    if isinstance(a, dict) or isinstance(b, dict):
        return isinstance(a, dict) and isinstance(b, dict) and list(a) == list(b) \
            and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) or isinstance(b, list):
        return isinstance(a, list) and isinstance(b, list) and len(a) == len(b) \
            and all(_same(x, y) for x, y in zip(a, b))
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        return a == b and math.copysign(1.0, a) == math.copysign(1.0, b)
    return a == b


def dump(obj):
    """The block text of the mapping or list OBJ, ending in a newline; refused
    (YamlSubsetError) when it has no form in the subset or does not load back."""
    out = []
    if isinstance(obj, dict):
        _dump_map(obj, 0, out)
    elif isinstance(obj, list):
        if not obj:
            _refuse("an empty list at the top (no block form)")
        _dump_list(obj, 0, out)
    else:
        _refuse("the top of a document is a mapping or a list, not %s" % type(obj).__name__)
    text = "\n".join(out) + "\n"
    if not _same(load(text, "<dump>"), obj):
        _refuse("the written text does not load back to the object")
    return text


def main(argv):
    if not argv or any(a in ("-h", "--help") for a in argv):
        print(__doc__[__doc__.index("CLI:"):].rstrip())
        return 0 if argv else 2
    rc = 0
    for path in argv:
        try:
            load_file(path)
            print("ok %s" % path)
        except YamlSubsetError as e:
            print("[FAIL] %s" % e)
            rc = max(rc, 1)
        except OSError as e:
            print("[FAIL] %s: cannot be read (%s)" % (path, e.strerror or e))
            rc = 2
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
