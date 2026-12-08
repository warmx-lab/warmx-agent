#!/usr/bin/env python3
"""wind_file.py - the Python reader and writer of background.neutral (numpy only).

Recurring task: every Python tool that reads or writes a neutral background reads it
through this one module, so that no tool carries a second copy of the grammar.  The
file is specified once, in skill/stages/assimilation/reference/background-neutral.md
(its two forms, grammar, units, byte layout and every stop); this module follows that
page, and tests/test_wind_file.py holds it to the corpus under
tests/fixtures/neutral/.  Importing it has no side effect: it loads numpy alone (no
matplotlib, no rcParams).

Reading background.neutral (the strict reader):

  read_neutral(path, faces=None) -> Neutral   both forms; every stop of the
                                               specification raises NeutralError
  parse_neutral(raw, path, faces=None)        the same on bytes in memory
  composition_at(nf, z) -> (gamma, R)          the gas at heights z (one row: the row
                                               exactly; more: the bits of
                                               spline_subs.f spline() and splint())
  probe_neutral(path) -> dict or None          what the deck rules read (nf_probe()):
                                               the form, the gravity law, the layout,
                                               whether the records state u and v, the
                                               lattice's block; never a body

Reading column.out (the column a run built, set_bak_prof.f set_bak_prof()):

  read_column_out(path) -> {name: array}       z rho p T theta N2 g R gamma u v

A stop is a NeutralError (a ValueError) whose message is one line
``ERROR: <path>: <location>: rule <id>: <what>``, with the location text and the rule
identifier of the specification's stop table (``line <n>``, ``frame <n> <var> node
(<i>,<j>,<k>)``, ``frame <n>``, ``<x|y|z> axis``, ``bytes <found> found, <expected>
expected``).  ``faces=(z_b, z_t)``, the bottom
and top faces of the column ladder in metres, adds the rules that need the mesh
(``coverage``, ``top-face``, ``faces``); without it they are not read.

Writing background.neutral (the canonical text of the specification's Writers):

  column_text(composition, static=None, records=None, provenance=None, gravity=None)
  lattice_block(case, i_grid, time_h, dims, ranges, when=None, f107=None)
  lattice_text(block, composition, provenance=None, gravity=None)
  write_column(path, ...), write_lattice(path, header, axes, frames)

Every value handed to a writer is either a string, copied unchanged as its token (it
must be a number of the specification's syntax), or a number, written as the shortest
decimal that reads back to its binary64 (Python ``repr``), so that the reader returns
the same binary64 bit for bit.  The 240-byte block is written as
``get_wind_header.f get_wind_header()`` writes it (every number of lines 1 and 3 in
``f7.2``); the writer stops on a case name that holds a block token and on a range or
time endpoint the ``f7.2`` field cannot hold.

A lattice as the tools read it (its block's tokens, its levels, frames and body):

  read_lattice(path) -> WindFile               a lattice through read_neutral; any
                                               other file refused naming what it is
  parse_header(b240) -> dict                   the block's tokens, read leniently
  n_coord(n, lo, hi) -> int                    the explicit-axis count of one axis
  solver_header(wf) -> dict                    the block under the solver's names
  column(wf, i, j) -> dict                     one node's columns, level-1 filled

Usage: wind_file.py check <file> [--faces Z_B Z_T]   (prints OK or the stop; exit 0/1)

Core dependencies: numpy.
"""
import math
import os
import re
import sys
from collections import namedtuple

import numpy as np

# --------------------------------------------------------------------------- constants

#: the byte count of the lattice's block (get_wind_header.f)
HEADER_BYTES = 240
#: the characters of a number as get_value() scans them (wind_header.f)
NUMBER_CHARS = "0123456789.-"
#: the tokens that end get_value()'s search window
STOP_TOKENS = ("range", "=")
#: the hours-to-seconds factor of the solver's frame times (background_mod.f scale_time)
SCALE_TIME = 3600.0
#: the km-to-m factor of the block's ranges (background_mod.f scale_dist)
SCALE_DIST = 1000.0
#: the open interval [K] of a valid temperature (the specification's validity rules)
T_RANGE = (1.0, 1.0e5)
#: the longest line of the text, in bytes before its LF
MAX_LINE = 512

LINE1_COLUMN = b"#neutral column"
LINE1_LATTICE = re.compile(rb"#neutral lattice hdr=([0-9]{8})\Z")
#: the tag words this reader reads, in the one order they take
TAG_RANK = {"neutral": 0, "provenance": 2, "gravity": 3, "composition": 4,
            "static": 5, "records": 6, "t": 7}
FORM_TAGS = {"column": ("provenance", "gravity", "composition", "static", "records", "t"),
             "lattice": ("provenance", "gravity", "composition")}
NAMES = {"composition": (("z", "gamma", "R"),),
         "static": (("z", "u", "v"), ("z", "u", "v", "T")),
         "records": (("z", "T"), ("z", "T", "u", "v"))}
ROW_MIN = {"composition": 1, "static": 2, "t": 2}
PROVENANCE_KEYS = ("when", "f107", "f107a", "ap", "lat", "lon")
WHEN = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2})\Z")
NUMBER = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?\Z")
D_NUMBER = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)[dD][+-]?[0-9]+\Z")
NONFINITE = re.compile(r"[+-]?(nan|inf|infinity)\Z", re.IGNORECASE)
BLOCK_RUN = re.compile(r"-?([0-9]+(\.[0-9]*)?|\.[0-9]+)\Z")
#: the substrings a case name may not hold (the block's tokens)
BLOCK_TOKENS = ("nxwind", "nywind", "nzwind", "ntwind", "time", "pressure", "grid", "range",
                "composition", "f107", "when=")
#: the variables of a lattice frame in body order
LATTICE_VARS = ("U", "V", "T", "p")
G0_RANGE = (1.0, 100.0)
REFF_RANGE = (1.0e6, 1.0e30)            # reff > 1e6 and reff <= 1e30
FACE_TOL = 1.0e-4
#: the largest block count, the solver's default integer (2**31 - 1)
COUNT_MAX = 2 ** 31 - 1
#: an exponent beyond +-999999999 is held at that bound: every value it gives lies beyond
#: both bounds the number rules compare with, so the class is that of the exponent read
EXP_CLAMP = 999999999
#: the f107= token of the block: the Numbers form with d admitted for e (lower-cased)
F107_NUMBER = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([ed][+-]?[0-9]+)?\Z")


class NeutralError(ValueError):
    """A stop of the specification: ``path``, ``location``, ``rule`` and the one-line
    message ``ERROR: <path>: <location>: rule <rule>: <what>``."""

    def __init__(self, path, location, rule, what):
        self.path, self.location, self.rule, self.what = path, location, rule, what
        super().__init__("ERROR: %s: %s: rule %s: %s" % (path, location, rule, what))


class Neutral(object):
    """A read background.neutral.

    Both forms: ``path``, ``form`` ('column' or 'lattice'), ``provenance`` {key: token}
    (``when`` the UTC text, the numeric keys their tokens), ``gravity`` {'law':
    'default'|'stated'|'zero', 'g0': float, 'reff': float, 'tokens': (g0, reff)},
    ``composition`` (a block, below), ``lines`` (the text lines, the lattice's
    preamble only).
    A block: {'names': [...], 'line': the tag's line, 'rows': [line numbers],
    'tokens': [[str, ...] per row], <name>: float64 array per column}.
    Column form: ``layout`` ('static u v T', 'static u v, T records' or 'T, u and v
    records'), ``static`` (a block or None), ``records`` (None or {'names', 'count',
    'line', 't' float64 array, 't_tokens', 't_lines', 'blocks': [block per record]}).
    Lattice form: ``hdr``, ``size``, ``preamble`` (bytes 1..hdr-240), ``block`` (the
    240 bytes), ``block_lines`` (its three lines), ``block_tokens`` {Nxwind, Nywind,
    Nzwind, Ntwind, i_grid, pressure, time_h (t0, t1), x_range, y_range, z_range, when,
    f107}, ``variables``, ``explicit_axes``, ``coords`` {'x','y','z': float64 array or
    None}, ``dt_wind_s`` and ``block_times_s`` (None on a static lattice), ``stored`` (a
    read-only float32 memory map (Nt, V, Nz, Ny, Nx) of the body as written), ``body``
    (float64, the level-1 fill applied), ``fills`` [(n, var, i, j, k) 1-based] and
    ``body_offset``."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __repr__(self):
        return "Neutral(%s, %s)" % (self.path, self.form)


# ------------------------------------------------------------------------------ numbers

def number_rule(tok):
    """None when `tok` is a number of the specification's syntax with a finite value,
    else the rule that refuses it (the first of comma, slash, asterisk, d-exponent,
    finite, number).  A nonzero decimal value below 2**-1022 in magnitude is a number
    stop, decided on the decimal value before any conversion to binary64."""
    if "," in tok:
        return "comma"
    if "/" in tok:
        return "slash"
    if "*" in tok:
        return "asterisk"
    if D_NUMBER.match(tok):
        return "d-exponent"
    if NONFINITE.match(tok):
        return "finite"
    if NUMBER.match(tok):
        if _magnitude(tok) == "subnormal":
            return "number"
        return None if math.isfinite(float(tok)) else "finite"
    return "number"


def _magnitude(tok):
    """'zero', 'subnormal' (nonzero, below 2**-1022 in magnitude) or 'normal' for a
    token of the number form (an e or d exponent), decided on its decimal value in
    integer arithmetic: the digits of the significand as one integer, the exponent
    clamped to +-EXP_CLAMP, and an exact comparison where the decimal exponent of the
    value is that of 2**-1022."""
    t = tok.lower().lstrip("+-").replace("d", "e")
    mant, _e, ex = t.partition("e")
    ip, _p, fp = mant.partition(".")
    digits = (ip + fp).lstrip("0")
    if not digits:
        return "zero"
    e = max(-EXP_CLAMP, min(EXP_CLAMP, int(ex) if ex else 0)) - len(fp)
    adj = e + len(digits) - 1          # the value lies in [10**adj, 10**(adj + 1))
    if adj != -308:                    # 2**-1022 = 2.2250738585072013830...e-308
        return "subnormal" if adj < -308 else "normal"
    # value = digits 10**e, -e = 308 + len(digits) - 1 > 0
    return "subnormal" if int(digits) * 2 ** 1022 < 10 ** (-e) else "normal"


def fmt(value):
    """The token of a value handed to a writer: a string copied unchanged (refused
    unless a finite number of the specification's syntax), a number as the shortest
    decimal that reads back to its binary64."""
    if isinstance(value, str):
        rule = number_rule(value)
        if rule:
            raise ValueError("token %r is not a finite number of background.neutral "
                             "(rule %s)" % (value, rule))
        return value
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("value %r is not finite" % (value,))
    if number_rule(repr(x)):
        raise ValueError("value %r is subnormal (rule number)" % (value,))
    return repr(x)


# ------------------------------------------------------------------------- the reader

class _Text(object):
    """The line walk of the text grammar over one form's text."""

    def __init__(self, path, form, faces, probe=False):
        self.path, self.form, self.faces, self.probe = path, form, faces, probe
        self.last_rank = 0
        self.seen = set()
        self.block = None          # the open block: {'tag', 'line', ...}
        self.want_names = None     # the block tag whose names line comes next
        self.want_line = None      # the line of that tag
        self.prov, self.prov_line = {}, None
        self.gravity = {"law": "default"}
        self.composition = self.static = self.records = None

    def stop(self, line, rule, what):
        raise NeutralError(self.path, "line %d" % line, rule, what)

    # -- byte rules of one line: its first 512 bytes, the first byte that breaks one
    #    naming the rule; then the length and the blank rules
    def bytes_rules(self, n, b):
        _byte_rules(self, b[:MAX_LINE], lambda _i: n)
        if len(b) > MAX_LINE:
            self.stop(n, "length", "%d bytes, at most %d" % (len(b), MAX_LINE))
        if not b.strip(b" "):
            self.stop(n, "blank", "a blank line")

    # -- the end of a block (its row count)
    def close(self):
        b = self.block
        if b is None:
            return
        need = ROW_MIN[b["tag"]]
        if len(b["rows"]) < need:
            what = {"composition": "#composition holds no row",
                    "static": "#static holds %d row(s), at least 2" % len(b["rows"]),
                    "t": "the record holds %d row(s), at least 2" % len(b["rows"])}
            self.stop(b["line"], "rows", what[b["tag"]])
        self.block = None

    def number(self, n, tok, what):
        rule = number_rule(tok)
        if rule:
            self.stop(n, rule, "%s %r is not a finite normal number" % (what, tok))
        return float(tok)

    def tag(self, n, s):
        word = s[1:].split(" ", 1)[0]
        args = s[1:].split()[1:]
        if word not in TAG_RANK or word not in FORM_TAGS[self.form] and word != "neutral":
            self.stop(n, "tag", "#%s is not a tag of the %s form" % (word, self.form))
        if word == "t" and self.records is None:
            self.stop(n, "tag", "#t stands outside #records")
        self.close()
        rank = TAG_RANK[word]
        if word != "t" and (word in self.seen or rank < self.last_rank):
            self.stop(n, "order", "#%s stands after a later tag or a second time" % word)
        if rank > TAG_RANK["composition"] and "composition" not in self.seen:
            self.stop(n, "composition", "#composition is absent")
        self.seen.add(word)
        self.last_rank = rank
        getattr(self, "tag_" + word)(n, args)

    def tag_provenance(self, n, args):
        if not args:
            self.stop(n, "tag-args", "#provenance states no key")
        self.prov_line = n
        for a in args:
            key, eq, value = a.partition("=")
            if not eq:
                self.stop(n, "provenance", "token %r is not key=value" % a)
            if key not in PROVENANCE_KEYS or key in self.prov:
                self.stop(n, "provenance", "key %r is not admitted or stands a second "
                          "time" % key)
            if key == "when":
                m = WHEN.match(value)
                ok = m is not None
                if ok:
                    mo, d, h, mi = (int(m.group(i)) for i in (2, 3, 4, 5))
                    ok = 1 <= mo <= 12 and 1 <= d <= 31 and h <= 23 and mi <= 59
                if not ok:
                    self.stop(n, "provenance", "when=%s is not YYYY-MM-DDThh:mm" % value)
            else:
                self.number(n, value, "%s=" % key)
            self.prov[key] = value

    def tag_gravity(self, n, args):
        """The specification's order: g0= and its number class; g0-reff; g0-range;
        reff= with its number class and reff-range; no third token."""
        if not args:
            self.stop(n, "tag-args", "#gravity states no law")
        if not args[0].startswith("g0="):
            self.stop(n, "gravity", "the first token is not g0=")
        g0_tok = args[0][3:]
        g0 = self.number(n, g0_tok, "g0=")
        if g0 == 0.0 and len(args) > 1:
            self.stop(n, "g0-reff", "a zero g0 is followed by a token")
        if g0 == 0.0:
            self.gravity = {"law": "zero", "g0": 0.0, "reff": None,
                            "tokens": (g0_tok, None)}
            return
        if len(args) == 1:
            self.stop(n, "g0-reff", "a non-zero g0 is followed by no reff=")
        if not G0_RANGE[0] <= g0 <= G0_RANGE[1]:
            self.stop(n, "g0-range", "g0=%s lies outside 1 to 100" % g0_tok)
        if not args[1].startswith("reff="):
            self.stop(n, "gravity", "the second token is not reff=")
        reff_tok = args[1][5:]
        reff = self.number(n, reff_tok, "reff=")
        if not REFF_RANGE[0] < reff <= REFF_RANGE[1]:
            self.stop(n, "reff-range", "reff=%s lies outside (1e6, 1e30]" % reff_tok)
        if len(args) > 2:
            self.stop(n, "gravity", "a third token follows reff=")
        self.gravity = {"law": "stated", "g0": g0, "reff": reff,
                        "tokens": (g0_tok, reff_tok)}

    def _no_args(self, n, args, word):
        if args:
            self.stop(n, "tag-args", "#%s carries no token" % word)

    def tag_composition(self, n, args):
        self._no_args(n, args, "composition")
        self.composition = self.block = {"tag": "composition", "line": n, "rows": [],
                                         "tokens": []}
        self.want_names, self.want_line = "composition", n

    def tag_static(self, n, args):
        self._no_args(n, args, "static")
        self.static = self.block = {"tag": "static", "line": n, "rows": [], "tokens": []}
        self.want_names, self.want_line = "static", n

    def tag_records(self, n, args):
        if len(args) != 1 or not args[0].isdigit() or int(args[0]) < 1:
            self.stop(n, "tag-args", "#records carries one count of at least 1")
        self.records = {"tag": "records", "line": n, "count": int(args[0]), "t": [],
                        "t_tokens": [], "t_lines": [], "blocks": []}
        self.want_names, self.want_line = "records", n

    def tag_t(self, n, args):
        r = self.records
        if len(args) != 1:
            self.stop(n, "tag-args", "#t carries one time")
        if len(r["blocks"]) >= r["count"]:
            self.stop(n, "count", "#records %d is followed by more #t blocks"
                      % r["count"])
        t = self.number(n, args[0], "the time")
        if r["t"] and not t > r["t"][-1]:
            self.stop(n, "times", "#t %s does not follow %r" % (args[0], r["t"][-1]))
        r["t"].append(t)
        r["t_tokens"].append(args[0])
        r["t_lines"].append(n)
        self.block = {"tag": "t", "line": n, "rows": [], "tokens": [],
                      "names": r["names"]}
        r["blocks"].append(self.block)

    def tag_neutral(self, n, args):         # reached only as an order stop
        self.stop(n, "order", "#neutral stands a second time")

    def names(self, n, s):
        tag = self.want_names
        self.want_names = None
        got = tuple(s[1:].split())
        if got not in NAMES[tag]:
            self.stop(n, "names", "the names of #%s are %s" % (
                tag, " or ".join("'# " + " ".join(x) + "'" for x in NAMES[tag])))
        if tag == "records":
            self.records["names"] = list(got)
            st = self.static["names"] if self.static is not None else []
            if "T" in st and "T" in got:
                self.stop(n, "layout", "T is stated twice")
            if "u" in st and "u" in got:
                self.stop(n, "layout", "(u, v) are stated twice")
        else:
            self.block["names"] = list(got)

    def row(self, n, s):
        b = self.block
        if b is None or "names" not in b:
            self.stop(n, "row", "a row stands outside the rows of a block")
        if self.probe and b["tag"] != "composition":
            b["rows"].append(n)            # counted; tokens and values not read
            b["tokens"].append(None)
            return
        toks = s.split()
        names = b["names"]
        if len(toks) != len(names):
            self.stop(n, "tokens", "%d tokens, the names state %d" % (len(toks), len(names)))
        for name, t in zip(names, toks):
            v = self.number(n, t, name)
            if name == "z" and b["tokens"]:
                prev = float(b["tokens"][-1][0])
                if not v > prev:
                    self.stop(n, "increasing", "z %s does not lie above %r" % (t, prev))
            if name == "T" and not T_RANGE[0] < v < T_RANGE[1]:
                self.stop(n, "temperature", "T %s lies outside (1 K, 1e5 K)" % t)
            if name == "gamma" and not v > 1.0:
                self.stop(n, "gamma", "gamma %s is not above 1" % t)
            if name == "R" and not v > 0.0:
                self.stop(n, "gas-constant", "R %s is not above 0" % t)
        b["rows"].append(n)
        b["tokens"].append(toks)

    def line(self, n, b):
        self.bytes_rules(n, b)
        s = b.decode("ascii")
        if self.want_names:
            if s[:2] == "# ":
                return self.names(n, s)
            self.stop(n, "names", "#%s is followed by no names line" % self.want_names)
        if s[0] == "#":
            if len(s) > 1 and s[1] != " ":
                return self.tag(n, s)
            self.stop(n, "tag", "a names line where none stands, or a '#' line that is "
                      "not a tag")
        self.row(n, s)

    def end(self):
        """The end of the text: a names line missing after the last tag (located at
        that tag), then the rows of the last block."""
        if self.want_names:
            self.stop(self.want_line, "names", "the text ends at #%s, with no names line"
                      % self.want_names)
        self.close()


def _byte_rules(walk, b, line_of):
    """The byte rules over the bytes `b`: the first byte that is a carriage return, a
    tab or outside printable ASCII and LF names its rule, at the line line_of(index)."""
    for i, c in enumerate(b):
        if c == 13:
            walk.stop(line_of(i), "cr", "a carriage return in the text")
        if c == 9:
            walk.stop(line_of(i), "tab", "a tab in the text")
        if (c < 32 or c > 126) and c != 10:
            walk.stop(line_of(i), "byte", "byte %d is not printable ASCII" % c)


def _finish_block(b):
    """A block's columns as float64 arrays (the tokens read once more by float())."""
    out = {"names": list(b["names"]), "line": b["line"], "rows": list(b["rows"]),
           "tokens": [list(t) for t in b["tokens"]]}
    for c, name in enumerate(b["names"]):
        out[name] = np.array([float(t[c]) for t in b["tokens"]], dtype=np.float64)
    return out


def _lines(text):
    """(line number, bytes) of every line of `text`, and whether the last is
    unterminated."""
    parts = text.split(b"\n")
    open_end = parts[-1] != b""
    if not open_end:
        parts = parts[:-1]
    return list(enumerate(parts, start=1)), open_end


def _face_rules(nf, walk, faces):
    """coverage, top-face and faces against the ladder's faces (z_b, z_t), in the
    order of the file's lines."""
    zb, zt = (float(f) for f in faces)
    lo, hi = zb + FACE_TOL * abs(zb), zt - FACE_TOL * abs(zt)
    c = nf.composition
    if len(c["z"]) > 1 and (len(set(c["gamma"].tolist())) > 1
                            or len(set(c["R"].tolist())) > 1):
        if c["z"][0] > lo:
            walk.stop(c["rows"][0], "coverage", "the varying composition table starts "
                      "at z %r, above the bottom face %r" % (c["z"][0], zb))
        if c["z"][-1] < hi:
            walk.stop(c["rows"][-1], "coverage", "the varying composition table ends "
                      "at z %r, below the top face %r" % (c["z"][-1], zt))
    if nf.form != "column":
        return
    if nf.static is not None and nf.static["z"][-1] < hi:
        walk.stop(nf.static["rows"][-1], "top-face", "the last node of #static, z %r, "
                  "lies below the top face %r" % (nf.static["z"][-1], zt))
    if nf.records is not None:
        for t_line, b in zip(nf.records["t_lines"], nf.records["blocks"]):
            if b["z"][0] > lo or b["z"][-1] < hi:
                walk.stop(t_line, "faces", "the record spans z %r to %r, not the faces "
                          "%r to %r" % (b["z"][0], b["z"][-1], zb, zt))


def _column(raw, path, faces, probe=False):
    walk = _Text(path, "column", faces, probe)
    lines, open_end = _lines(raw)
    for n, b in lines[1:]:
        walk.line(n, b)
    last = lines[-1][0]
    walk.end()
    if walk.composition is None:
        walk.stop(last, "composition", "#composition is absent")
    if walk.records is not None and len(walk.records["blocks"]) < walk.records["count"]:
        walk.stop(walk.records["line"], "count", "#records %d is followed by %d #t "
                  "block(s)" % (walk.records["count"], len(walk.records["blocks"])))
    st = walk.static["names"] if walk.static is not None else []
    rn = walk.records["names"] if walk.records is not None else []
    if "T" not in st + rn:
        walk.stop(last, "layout", "T is not stated")
    if "u" not in st + rn:
        walk.stop(last, "layout", "(u, v) are not stated")
    if open_end:
        walk.stop(last, "eol", "the file does not end with a line feed")
    if probe:
        r = walk.records
        return {"path": path, "form": "column", "provenance": walk.prov,
                "gravity": walk.gravity, "composition": _finish_block(walk.composition),
                "layout": ("static u v T" if r is None else
                           "T, u and v records" if "u" in rn else
                           "static u v, T records"),
                "records": 0 if r is None else r["count"],
                "records_uv": r is not None and "u" in rn,
                "record_times_s": [] if r is None else list(r["t"]),
                "static_rows": 0 if walk.static is None else len(walk.static["rows"])}
    records = None
    if walk.records is not None:
        r = walk.records
        records = {"names": r["names"], "count": r["count"], "line": r["line"],
                   "t": np.array(r["t"], dtype=np.float64), "t_tokens": r["t_tokens"],
                   "t_lines": r["t_lines"], "blocks": [_finish_block(b) for b in r["blocks"]]}
    layout = ("static u v T" if records is None else
              "T, u and v records" if "u" in rn else "static u v, T records")
    nf = Neutral(path=path, form="column", layout=layout, provenance=walk.prov,
                 gravity=walk.gravity, composition=_finish_block(walk.composition),
                 static=None if walk.static is None else _finish_block(walk.static),
                 records=records, lines=[b.decode("ascii") for _n, b in lines])
    if faces is not None:
        _face_rules(nf, walk, faces)
    return nf


# -- the 240-byte block (wind_header.f wind_header() and get_value())

def _block_value(path, lower, name, two, first_line, what, runs=None):
    """(v1, v2, line) of token `name` as get_value() reads it; a run that is not a
    number is a block-number stop.  Absent: (0, 0, the block's first line).  The runs
    read are appended to the list `runs` when one is given."""
    at = lower.find(name)
    if at < 0:
        return 0.0, 0.0, first_line
    line = first_line + lower.count("\n", 0, at)
    end = at + len(name)
    stop = HEADER_BYTES
    for s in STOP_TOKENS:
        k = lower.find(s, end + 5)
        if k >= 0:
            stop = min(stop, k + 1)
    vals, i = [], end
    for _ in range(2 if two else 1):
        j = i
        while j < stop and lower[j] not in NUMBER_CHARS:
            j += 1
        if j >= stop:
            break
        e = j
        while e < len(lower) and lower[e] in NUMBER_CHARS:
            e += 1
        run = lower[j:e]
        if not BLOCK_RUN.match(run):
            raise NeutralError(path, "line %d" % line, "block-number",
                               "%r after %s is not a number" % (run, what))
        vals.append(float(run))
        if runs is not None:
            runs.append(run)
        i = e
    vals += [0.0] * (2 - len(vals))
    return vals[0], vals[1], line


def _block_when(lower):
    """The block's when= by the fixed-offset rule (wind_prov_parse_check()): (text,
    date, UT seconds), with date = 10000 year + 100 month + day and UT seconds = 3600
    hour + 60 minute whatever the field values, and text the five fields as
    YYYY-MM-DDThh:mm; (None, None, None) when it does not read."""
    at = lower.find("when=")
    if at < 0 or at + 21 > HEADER_BYTES:
        return None, None, None
    fields = []
    for a, b in ((5, 9), (10, 12), (13, 15), (16, 18), (19, 21)):
        f = lower[at + a:at + b].replace(" ", "")
        if f == "":
            fields.append(0)
        elif re.match(r"[+-]?[0-9]+\Z", f):
            fields.append(int(f))
        else:
            return None, None, None
    y, mo, d, h, mi = fields
    return ("%04d-%02d-%02dT%02d:%02d" % tuple(fields), 10000 * y + 100 * mo + d,
            3600 * h + 60 * mi)


def _block_f107(lower):
    """The block's f107=: one token from the character after f107= to the first
    blank, LF, comma or slash (or byte 240), adopted when it has the Numbers form with
    d admitted for e and a positive, finite value not below 2**-1022; else None."""
    at = lower.find("f107=")
    if at < 0:
        return None
    word = re.split(r"[ \n,/]", lower[at + 5:HEADER_BYTES], maxsplit=1)[0]
    if not F107_NUMBER.match(word):
        return None
    if word.startswith("-") or _magnitude(word) != "normal":
        return None
    v = float(word.replace("d", "e"))
    return v if math.isfinite(v) else None


def _whole(v):
    return float(v).is_integer()


def _lattice_head(raw, path, size):
    """Line 1 with hdr, the preamble and the 240-byte block of a lattice whose first
    bytes (at least hdr of them) are `raw` and whose size is `size`: (walk, lines,
    hdr, pre, blk, parts, tokens, ranges, explicit), every stop up to the block's
    tokens included; neither `size` nor the body is read."""
    m = LINE1_LATTICE.match(raw.split(b"\n", 1)[0])
    hdr = int(m.group(1))
    if not (hdr - HEADER_BYTES >= 30 and hdr <= size and raw[hdr - 241:hdr - 240] == b"\n"
            and raw[hdr - 240:hdr - 239] == b"#"):
        raise NeutralError(path, "line 1", "hdr", "hdr=%08d: byte hdr-240 is not the LF "
                           "that ends the preamble, byte hdr-239 not '#', or hdr exceeds "
                           "the size %d" % (hdr, size))
    pre, blk = raw[:hdr - HEADER_BYTES], raw[hdr - HEADER_BYTES:hdr]
    walk = _Text(path, "lattice", None)
    lines, _open = _lines(pre)
    for n, b in lines[1:]:
        walk.line(n, b)
    first = lines[-1][0] + 1                       # the block's first line
    walk.end()
    if walk.composition is None:
        walk.stop(first, "composition", "#composition is absent")
    # the block: the byte rules over its 240 bytes, then its form rule
    _byte_rules(walk, blk, lambda i: first + min(blk.count(b"\n", 0, i), 2))
    parts = blk.split(b"\n")
    if (len(parts) != 4 or any(not p.startswith(b"#") for p in parts[:3])
            or parts[3].strip(b" ") != b""):
        walk.stop(first, "block", "the block is not three '#' lines ended by LF and "
                  "blank padding")
    lower = blk.decode("ascii").lower()

    def val(name, two=False, runs=None):
        return _block_value(path, lower, name, two, first, name, runs)
    # the tokens, each read and checked before the next
    dims = {}
    for key in ("Nxwind", "Nywind", "Nzwind", "Ntwind"):
        runs = []
        v, _x, ln = val(key.lower(), runs=runs)
        least = 2 if key == "Nzwind" else 1
        if not (all(r.isdigit() for r in runs) and least <= v <= COUNT_MAX):
            walk.stop(ln, "dims", "%s = %s: a run of digits of value %d to %d"
                      % (key, runs[0] if runs else "absent", least, COUNT_MAX))
        dims[key] = int(v)
    nx, ny, nz, nt = (dims[k] for k in ("Nxwind", "Nywind", "Nzwind", "Ntwind"))
    t0, t1, t_line = val("time", True)
    if nt > 1 and not (t1 != 0.0 and t1 > t0):
        walk.stop(t_line, "time-range", "Time[%r:%r] over %d frames: t1 is 0 or not "
                  "above t0" % (t0, t1, nt))
    pflag, _x, p_line = val("pressure")
    if pflag != 1.0:
        walk.stop(p_line, "pressure-flag", "the pressure flag is not 1")
    rng = {a: val(a + "_range", True) for a in "xyz"}
    grid, _x, g_line = val("grid")
    if not (_whole(grid) and 1 <= abs(grid) <= 3):
        walk.stop(g_line, "grid", "i_grid = %r lies outside -3..-1, 1..3" % grid)
    grid = int(grid)
    one_column = nx == 1 and ny == 1
    (x0, x1, x_line), (y0, y1, y_line) = rng["x"], rng["y"]
    z0, z1 = rng["z"][:2]
    if grid < 0 and not one_column:
        if nx > 1 and not (-180 <= x0 <= 180 and -180 <= x1 <= 360):
            walk.stop(x_line, "latlon", "x_range[%r:%r] outside the longitude bounds"
                      % (x0, x1))
        if ny > 1 and not (-90 <= y0 <= 90 and -90 <= y1 <= 90):
            walk.stop(y_line, "latlon", "y_range[%r:%r] outside the latitude bounds"
                      % (y0, y1))
        if nx > 1 and x0 > x1:
            x1 += 360.0
    if grid > 0 and not one_column:
        x0, x1, y0, y1 = (a * SCALE_DIST for a in (x0, x1, y0, y1))
    z0, z1 = z0 * SCALE_DIST, z1 * SCALE_DIST
    ranges = {"x": (x0, x1, nx), "y": (y0, y1, ny), "z": (z0, z1, nz)}
    explicit = [a for a in "xyz" if ranges[a][2] > 1 and ranges[a][1] <= ranges[a][0]]
    when, when_date, when_ut_s = _block_when(lower)
    tokens = {"Nxwind": nx, "Nywind": ny, "Nzwind": nz, "Ntwind": nt, "i_grid": grid,
              "pressure": 1, "time_h": (t0, t1),
              "x_range": rng["x"][:2], "y_range": rng["y"][:2], "z_range": rng["z"][:2],
              "when": when, "when_date": when_date, "when_ut_s": when_ut_s,
              "f107": _block_f107(lower)}
    return walk, lines, hdr, pre, blk, parts, tokens, ranges, explicit


def _lattice(raw, path, faces):
    size = len(raw)
    walk, lines, hdr, pre, blk, parts, tokens, ranges, explicit = \
        _lattice_head(raw, path, size)
    nvar = len(LATTICE_VARS)
    nt, nx, ny, nz = (tokens[k] for k in ("Ntwind", "Nxwind", "Nywind", "Nzwind"))
    t0, t1 = tokens["time_h"]
    one_column = nx == 1 and ny == 1
    count_axes = sum(ranges[a][2] for a in explicit)
    expect = hdr + 4 * count_axes + 4 * nt * nvar * nx * ny * nz
    if size != expect:
        raise NeutralError(path, "bytes %d found, %d expected" % (size, expect), "size",
                           "%d bytes found, %d expected (hdr %d, "
                           "%d axis values, %d frames of %d variables x %d x %d x %d "
                           "float32)" % (size, expect, hdr, count_axes, nt, nvar, nz, ny,
                                         nx))
    coords, off = {}, hdr
    for a in "xyz":
        a0, a1, na = ranges[a]
        if a in explicit:
            stored = np.frombuffer(raw, dtype="<f4", count=na, offset=off)
            off += 4 * na
            _axis_rules(path, a, stored)
            coords[a] = stored.astype(np.float64)
        elif a != "z" and one_column:
            coords[a] = None
        elif na == 1:
            coords[a] = np.array([a0], dtype=np.float64)
        else:
            d = (a1 - a0) / (na - 1)
            coords[a] = np.array([a0 + d * i for i in range(na)], dtype=np.float64)
    stored = np.frombuffer(raw, dtype="<f4", offset=off).reshape(nt, nvar, nz, ny, nx)
    body, fills = _frames(path, stored)
    if nt > 1:
        ts0, ts1 = t0 * SCALE_TIME, t1 * SCALE_TIME
        dt = (ts1 - ts0) / (nt - 1)
        times = np.array([ts0 + dt * m for m in range(nt)], dtype=np.float64)
    else:
        dt, times = None, None
    nf = Neutral(path=path, form="lattice", provenance=walk.prov, gravity=walk.gravity,
                 composition=_finish_block(walk.composition), hdr=hdr, size=size,
                 preamble=pre, block=blk,
                 block_lines=[p.decode("ascii") for p in parts[:3]],
                 block_tokens=tokens, variables=list(LATTICE_VARS),
                 explicit_axes=explicit, coords=coords, dt_wind_s=dt,
                 block_times_s=times, stored=stored, body=body, fills=fills,
                 body_offset=off, lines=[b.decode("ascii") for _n, b in lines])
    if faces is not None:
        _face_rules(nf, walk, faces)
    return nf


def _increasing_fault(v):
    """The 0-based index of the first node that is not finite or not above its
    predecessor, or None."""
    for i, x in enumerate(v):
        if not math.isfinite(x) or (i and not x > v[i - 1]):
            return i
    return None


def _axis_rules(path, a, stored):
    v = stored.astype(np.float64).tolist()
    i = _increasing_fault(v)
    if i is None:
        return
    other = stored.byteswap().astype(np.float64).tolist()
    if _increasing_fault(other) is None:
        raise NeutralError(path, "%s axis" % a, "byte-order",
                           "the axis increases when read in the other byte order")
    rule = "finite" if not math.isfinite(v[i]) else "increasing"
    raise NeutralError(path, "%s axis" % a, rule, "node %d: the explicit axis is not "
                       "finite and strictly increasing" % (i + 1))


def _fill(frame):
    """The level-1 fill of one frame (V, Nz, Ny, Nx), as float64."""
    out = frame.astype(np.float64)
    low = out[:, 0] < -200.0
    out[:, 0][low] = out[:, 1][low]
    return out


def _frames(path, stored):
    lo, hi = T_RANGE
    nt = stored.shape[0]
    body = np.empty(stored.shape, dtype=np.float64)
    fills = []
    for n in range(nt):
        with np.errstate(invalid="ignore", over="ignore"):
            f = _fill(stored[n])
            t = f[2]
            bad_t = ~(np.isfinite(t) & (t > lo) & (t < hi))
            # the byte-order test, before any value rule of the frame
            if bad_t.any():
                sw_t = _fill(stored[n].byteswap())[2]
                if np.all(np.isfinite(sw_t) & (sw_t > lo) & (sw_t < hi)):
                    raise NeutralError(path, "frame %d" % (n + 1), "byte-order",
                                       "the temperatures of the frame lie in (1 K, 1e5 K) "
                                       "when read in the other byte order")
        bad = ~np.isfinite(f)
        bad[2] |= bad_t
        bad[3] |= ~(f[3] > 0.0)
        if bad.any():
            v, k, j, i = np.unravel_index(int(np.argmax(bad)), bad.shape)
            x = f[v, k, j, i]
            rule = ("finite" if not math.isfinite(x) else
                    "temperature" if v == 2 else "pressure")
            what = {"finite": "the value is not finite",
                    "temperature": "T = %r K lies outside (1 K, 1e5 K)" % x,
                    "pressure": "p = %r Pa is not above 0" % x}[rule]
            raise NeutralError(path, "frame %d %s node (%d,%d,%d)"
                               % (n + 1, LATTICE_VARS[v], i + 1, j + 1, k + 1), rule, what)
        low = stored[n][:, 0] < -200.0
        for v, j, i in zip(*np.nonzero(low)):
            fills.append((n + 1, LATTICE_VARS[v], int(i) + 1, int(j) + 1, 1))
        body[n] = f
    return body, fills


def parse_neutral(raw, path="background.neutral", faces=None):
    """The background.neutral held in the bytes `raw` (named `path` in a stop) as a
    :class:`Neutral`; a NeutralError on the first violation of the specification."""
    raw = bytes(raw)
    first = raw.split(b"\n", 1)[0]
    if first == LINE1_COLUMN:
        return _column(raw, path, faces)
    if LINE1_LATTICE.match(first):
        return _lattice(raw, path, faces)
    raise NeutralError(path, "line 1", "line1", "line 1 is not '#neutral column' or "
                       "'#neutral lattice hdr=' with eight digits")


def read_neutral(path, faces=None):
    """The background.neutral at `path` (see :func:`parse_neutral`); the lattice's
    ``stored`` is a read-only memory map of the body."""
    with open(path, "rb") as f:
        raw = f.read()
    nf = parse_neutral(raw, path, faces)
    if nf.form == "lattice":
        nf.stored = np.memmap(path, dtype="<f4", mode="r", offset=nf.body_offset,
                              shape=nf.stored.shape)
    return nf


def probe_neutral(path):
    """What the deck rules read of the background.neutral at `path`, as
    ``neutral_file.f nf_probe()`` reads it; None when the file is absent.

    A column file: its whole text by the line rules, the tag lines with their value
    rules, the names lines and the rows of #composition, the other rows counted only.
    A lattice: line 1 with hdr, the preamble and the 240-byte block, never the size nor
    the body.  A stop within that reach raises the NeutralError read_neutral() raises.
    Returns a dict: ``form`` ('column' or 'lattice'), ``gravity`` (as
    :class:`Neutral`), ``provenance``, ``composition`` (the block); on a column
    ``layout``, ``records`` (the record count, 0 without #records), ``records_uv``
    (the records state u and v), ``record_times_s``, ``static_rows``; on a lattice
    ``hdr``, ``size``, ``block_tokens`` and ``block_lines`` (as :class:`Neutral`),
    ``variables``, ``explicit_axes``, ``static`` (Ntwind = 1)."""
    if not os.path.isfile(path):
        return None
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        first = f.readline(MAX_LINE + 2).rstrip(b"\n")
        m = LINE1_LATTICE.match(first)
        if first == LINE1_COLUMN:
            f.seek(0)
            return _column(f.read(), path, None, probe=True)
        if not m:
            raise NeutralError(path, "line 1", "line1", "line 1 is not '#neutral column' "
                               "or '#neutral lattice hdr=' with eight digits")
        f.seek(0)
        head = f.read(int(m.group(1)))
    walk, _lines_, hdr, _pre, _blk, _parts, tokens, _rng, explicit = \
        _lattice_head(head, path, size)
    return {"path": path, "form": "lattice", "provenance": walk.prov,
            "gravity": walk.gravity, "composition": _finish_block(walk.composition),
            "hdr": hdr, "size": size, "block_tokens": tokens,
            "block_lines": [p.decode("ascii") for p in _parts[:3]],
            "variables": list(LATTICE_VARS), "explicit_axes": explicit,
            "static": tokens["Ntwind"] == 1}


#: the columns of column.out, the record of the column a run built
#: (set_bak_prof.f set_bak_prof()), under these names
COLUMN_OUT = ("z", "rho", "p", "T", "theta", "N2", "g", "R", "gamma", "u", "v")
COLUMN_OUT_HEAD = "#  z  rho  p  T  theta  N^2  g  R  gamma  u  v"


def read_column_out(path):
    """The column.out a run wrote (``set_bak_prof.f set_bak_prof()``: the primary
    build's ladder, ghost rows included, one record per row of eleven numbers at full
    double precision, the unramped winds, record 1 of a records file) as
    {name: float64 array} under the names of COLUMN_OUT (``N2`` for the file's
    ``N^2``).  A first line other than the writer's names line, or a row of another
    token count, raises ValueError naming the line."""
    with open(path) as f:
        text = f.read()
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip() != COLUMN_OUT_HEAD:
        raise ValueError("%s: line 1 is not the column.out names line %r"
                         % (path, COLUMN_OUT_HEAD))
    rows = []
    for n, ln in enumerate(lines[1:], start=2):
        tok = ln.split()
        if len(tok) != len(COLUMN_OUT):
            raise ValueError("%s: line %d holds %d numbers, not %d"
                             % (path, n, len(tok), len(COLUMN_OUT)))
        try:
            rows.append([float(t) for t in tok])
        except ValueError:
            raise ValueError("%s: line %d holds a token that is not a number" % (path, n))
    a = np.array(rows, dtype=np.float64).reshape(len(rows), len(COLUMN_OUT))
    return {name: a[:, i].copy() for i, name in enumerate(COLUMN_OUT)}


def _spline(z, y):
    """The second derivatives s of spline_subs.f spline() with both end flags 0 (the
    natural spline), its tridiagonal solve as tridag() makes it, one binary64 rounding
    per operation in the specification's order."""
    n = len(z)
    c6 = 1.0 / 6.0
    a, b, c, r = [0.0] * n, [0.0] * n, [0.0] * n, [0.0] * n
    for i in range(1, n - 1):
        dm = z[i] - z[i - 1]
        d0 = z[i + 1] - z[i]
        a[i] = c6 * dm
        c[i] = c6 * d0
        b[i] = 2.0 * (a[i] + c[i])
        r[i] = (y[i + 1] - y[i]) / d0 - (y[i] - y[i - 1]) / dm
    a[0], b[0], c[0], r[0] = 0.0, 1.0, -0.0, 0.0
    a[n - 1], b[n - 1], c[n - 1], r[n - 1] = -0.0, 1.0, 0.0, 0.0
    u, w = [0.0] * n, [0.0] * n
    q = 1.0 / b[0]
    u[0] = r[0] * q
    for i in range(1, n):
        w[i] = c[i - 1] * q
        q = 1.0 / (b[i] - a[i] * w[i])
        u[i] = (r[i] - a[i] * u[i - 1]) * q
    s = [0.0] * n
    s[n - 1] = u[n - 1]
    for i in range(n - 2, -1, -1):
        s[i] = u[i] - w[i + 1] * s[i + 1]
    return s


def _splint(z, y, s, x):
    """spline_subs.f splint() at height x: the bisection, its factors and the
    evaluation in the specification's order; |y| below 1e-16 returns 0."""
    n = len(z)
    if x < z[0]:
        lo, hi = 0, 1
    else:
        lo, hi = 0, n - 1
        while hi - lo > 1:
            k = (hi + lo) // 2
            if z[k] > x:
                hi = k
            else:
                lo = k
    h = z[hi] - z[lo]
    f1 = h / 6.0
    f2 = h * f1
    f3 = 1.0 / h
    A = (z[hi] - x) * f3
    B = (x - z[lo]) * f3
    C = ((A * A) * A - A) * f2
    D = ((B * B) * B - B) * f2
    v = ((A * y[lo] + B * y[hi]) + C * s[lo]) + D * s[hi]
    return 0.0 if abs(v) < 1e-16 else v


def composition_at(nf, z):
    """(gamma, R) at the heights `z` [m] (float64 arrays): a one-row table returns its
    row at every height bit for bit; two or more rows the bits of
    spline_subs.f spline() (both end flags 0) and splint() as atmos_master.f am_gas()
    calls them, their end cubics extended beyond the end nodes."""
    c = nf.composition
    z = np.atleast_1d(np.asarray(z, dtype=np.float64))
    if len(c["z"]) == 1:
        return (np.full(z.shape, c["gamma"][0]), np.full(z.shape, c["R"][0]))
    nodes = [float(v) for v in c["z"]]
    out = []
    for col in ("gamma", "R"):
        y = [float(v) for v in c[col]]
        s = _spline(nodes, y)
        out.append(np.array([_splint(nodes, y, s, float(x)) for x in z], dtype=np.float64))
    return tuple(out)


# ------------------------------------------------------------------------- the writers

def _row(tokens):
    return " " + " ".join(tokens)


def _preamble(composition, provenance, gravity):
    """The lines after line 1 up to the last composition row."""
    out = []
    if provenance:
        bad = [k for k in provenance if k not in PROVENANCE_KEYS]
        if bad:
            raise ValueError("provenance keys %s are not admitted" % bad)
        toks = []
        for k in PROVENANCE_KEYS:
            if k in provenance and provenance[k] is not None:
                v = provenance[k]
                toks.append("%s=%s" % (k, v if k == "when" else fmt(v)))
        out.append("#provenance " + " ".join(toks))
    if gravity is not None:
        g0 = gravity["g0"]
        if float(g0) == 0.0:
            if gravity.get("reff") is not None:
                raise ValueError("a zero g0 stands without reff")
            out.append("#gravity g0=0")
        else:
            out.append("#gravity g0=%s reff=%s" % (fmt(g0), fmt(gravity["reff"])))
    out += ["#composition", "# z gamma R"]
    out += [_row([fmt(v) for v in r]) for r in composition]
    return out


def column_text(composition, static=None, records=None, provenance=None, gravity=None):
    """The bytes of a column file.  `composition`: rows (z, gamma, R); `static`:
    (names, rows) with names ('z','u','v') or ('z','u','v','T'); `records`: (names,
    [(t, rows), ...]); `provenance`: {key: value} (when as text); `gravity`: None (the
    default law), {'g0': 0} (the zero law) or {'g0': g0, 'reff': reff}.  The text is
    read back by :func:`parse_neutral` before it is returned, so a writer's output is
    always a valid file."""
    lines = ["#neutral column"] + _preamble(composition, provenance, gravity)
    if static is not None:
        names, rows = static
        lines += ["#static", "# " + " ".join(names)]
        lines += [_row([fmt(v) for v in r]) for r in rows]
    if records is not None:
        names, recs = records
        lines += ["#records %d" % len(recs), "# " + " ".join(names)]
        for t, rows in recs:
            lines.append("#t " + fmt(t))
            lines += [_row([fmt(v) for v in r]) for r in rows]
    raw = ("\n".join(lines) + "\n").encode("ascii")
    parse_neutral(raw, "(column_text)")
    return raw


def _f72(x, what):
    x = float(x)
    if not math.isfinite(x) or round(x, 2) < -999.99 or round(x, 2) > 9999.99:
        raise ValueError("%s %r lies outside the f7.2 field (-999.99 to 9999.99)"
                         % (what, x))
    s = "%7.2f" % x
    assert len(s) == 7, s
    return s


def lattice_block(case, i_grid, time_h, dims, ranges, when=None, f107=None):
    """The 240-byte block as get_wind_header.f get_wind_header() writes it, its
    pressure flag 1.  `dims` (Nx, Ny, Nz, Nt); `time_h` (t0, t1) in hours; `ranges`
    three entries (x, y, z), each (a0, a1) in degrees or km (z in km), or None for an
    explicit axis; `when` 'YYYY-MM-DDThh:mm' and `f107` a number, each optional."""
    low = case[:16].lower()                 # the 16 characters the block holds
    held = [t for t in BLOCK_TOKENS if t in low]
    if held:
        raise ValueError("case name %r holds the block token(s) %s" % (case, held))
    nx, ny, nz, nt = (int(d) for d in dims)
    l1 = ("# Case = " + case.ljust(16)[:16] + "i_grid = " + str(int(i_grid)).ljust(4) +
          "i_pressure = " + "1".ljust(4) + "Time[" +
          _f72(time_h[0], "t0") + ":" + _f72(time_h[1], "t1") + "] " + " |")
    plain = ("# Nxwind = " + str(nx).ljust(8) + "Nywind = " + str(ny).ljust(8) +
             "Nzwind = " + str(nz).ljust(8) + "Ntwind = " + str(nt).ljust(8) +
             " " * 8 + "|")
    prov = ("when=" + when if when else "") + (
        " f107=%.1f" % f107 if f107 is not None and f107 > 0 else "")
    if prov:
        l2 = "# Nxwind=%d Nywind=%d Nzwind=%d Ntwind=%d " % (nx, ny, nz, nt) + prov
        if len(l2) > 79:
            l2 = plain
    else:
        l2 = plain

    def rng(r, a):
        if r is None:
            return " " * 18
        return "[" + _f72(r[0], a + "0") + ":" + _f72(r[1], a + "1") + "] "
    l3 = ("# x_range" + rng(ranges[0], "x") + "y_range" + rng(ranges[1], "y") +
          "z_range" + rng(ranges[2], "z") + " |")
    b = (l1 + "\n" + l2 + "\n" + l3 + "\n").encode("ascii")
    if len(b) > HEADER_BYTES:
        raise ValueError("the block's lines hold %d bytes, more than %d"
                         % (len(b), HEADER_BYTES))
    return b + b" " * (HEADER_BYTES - len(b))


def lattice_text(block, composition, provenance=None, gravity=None):
    """The whole text header of a lattice: line 1 with its hdr, the preamble and the
    240-byte `block` (from :func:`lattice_block`, copied unchanged)."""
    block = bytes(block)
    if len(block) != HEADER_BYTES:
        raise ValueError("the block holds %d bytes, not %d" % (len(block), HEADER_BYTES))
    pre = ("\n".join(_preamble(composition, provenance, gravity)) + "\n").encode("ascii")
    hdr = len(b"#neutral lattice hdr=00000000\n") + len(pre) + HEADER_BYTES
    if hdr > 99999999:
        raise ValueError("the header holds %d bytes, more than eight digits" % hdr)
    return ("#neutral lattice hdr=%08d\n" % hdr).encode("ascii") + pre + block


def write_column(path, *args, **kw):
    """Write :func:`column_text` to `path`; returns the bytes written."""
    raw = column_text(*args, **kw)
    with open(path, "wb") as f:
        f.write(raw)
    return raw


def write_lattice(path, header, axes, frames):
    """Write a lattice: `header` from :func:`lattice_text`, `axes` the explicit axes'
    values in the order x, y, z (a sequence of arrays, empty when none), `frames` an
    array (Nt, 4, Nz, Ny, Nx) of the blocks U, V, T and p of every frame; every value
    is written as little-endian float32.  The file is read back by
    :func:`read_neutral` (every stop applies)."""
    with open(path, "wb") as f:
        f.write(bytes(header))
        for a in axes:
            f.write(np.asarray(a, dtype="<f4").tobytes())
        f.write(np.ascontiguousarray(frames, dtype="<f4").tobytes())
    return read_neutral(path)


# ------------------------------------------------- a lattice as the tools read it

class WindFile(namedtuple("WindFile", "header z_m t_h names body coords")):
    """A read lattice: ``header`` (:func:`parse_header`, with ``hdr`` the byte count of
    its text header), ``z_m`` the level heights [m] (float64), ``t_h`` the frame times
    [h] (float64), ``names`` the variables in body order, ``body`` a read-only
    float32 memory map of shape (Nt, nvar, Nz, Ny, Nx) and ``coords`` {axis: float64
    array} of the explicit axes' values as written, for each axis that carries one.
    A class statement over the namedtuple, so that the report's code reach reads it
    by its definition (report_registry.code_reach refuses a bare namedtuple call)."""
    __slots__ = ()


def _number(text, i):
    """The run of NUMBER_CHARS starting at ``text[i]`` and the index after it."""
    j = i
    while j < len(text) and text[j] in NUMBER_CHARS:
        j += 1
    return text[i:j], j


def _first_number(text, lo, hi):
    """(value, end) of the first run of NUMBER_CHARS in ``text[lo:hi]``, or (None, lo)."""
    for i in range(lo, hi):
        if text[i] in NUMBER_CHARS:
            run, j = _number(text, i)
            try:
                return float(run), j
            except ValueError:
                raise ValueError("lattice block: %r after a token is not a number" % run)
    return None, lo


def get_value(lower, name, two=False):
    """The value (or the pair, with `two`) that follows token `name` in the lower-cased
    header text `lower`, as ``wind_header.f get_value()`` reads it; None where the
    token is absent or no number follows it."""
    at = lower.find(name)
    if at < 0:
        return (None, None) if two else None
    end = at + len(name)              # the index after the token's last character
    start = end + 4                   # Fortran i_start = i_end + 5 (1-based)
    stop = len(lower)
    for s in STOP_TOKENS:
        k = lower.find(s, start + 1)
        if k >= 0:
            stop = min(stop, k + 1)   # the window includes the stop token's first char
    v1, j = _first_number(lower, end, stop)
    if not two:
        return v1
    if v1 is None:
        return None, None
    v2, _j = _first_number(lower, j, stop)
    return v1, v2


def _flag(lower, name):
    """A layout token that is 0 or 1 (absent reads 0); any other value is refused, as
    the solver refuses it for ``composition``, so a stray substring cannot change the
    layout silently."""
    v = get_value(lower, name)
    if v is None:
        return 0
    if v not in (0.0, 1.0):
        raise ValueError("lattice block: token %s = %g, which must be 0 or 1"
                         % (name, v))
    return int(v)


def _count(lower, name):
    v = get_value(lower, name)
    return None if v is None else int(v)


def _when(text, lower):
    """The ``when=`` stamp as written (YYYY-MM-DDThh:mm), or None."""
    at = lower.find("when=")
    if at < 0:
        return None
    word = text[at + 5:].split()
    return word[0] if word else None


def _f107(lower):
    at = lower.find("f107=")
    if at < 0:
        return None
    run, _j = _number(lower, at + 5)
    try:
        return float(run)
    except ValueError:
        return None


def _case(text):
    lower = text.lower()
    a, b = lower.find("case"), lower.find("i_grid")
    if a < 0 or b < a:
        return ""
    rest = text[a + 4:b]
    return rest.split("=", 1)[1].strip() if "=" in rest else rest.strip()


def parse_header(b240):
    """The tokens of a 240-byte block, read leniently:
    ``{case, i_grid, i_pressure, composition, Nx, Ny, Nz, Nt, t_h: (t0, t1),
    x_range, y_range, z_range, when, f107, lines}``.  A count, a range or ``i_grid``
    the block does not state reads None ((None, None) for a pair); ``i_pressure``
    and ``composition`` read 0 when absent; ``lines`` are the three lines with
    their padding removed."""
    raw = bytes(b240[:HEADER_BYTES])
    if len(raw) < HEADER_BYTES:
        raise ValueError("lattice block: %d bytes, %d required"
                         % (len(raw), HEADER_BYTES))
    text = raw.decode("latin-1")
    lower = text.lower()
    grid = get_value(lower, "grid")
    return {"case": _case(text),
            "i_grid": None if grid is None else int(grid),
            "i_pressure": _flag(lower, "pressure"),
            "composition": _flag(lower, "composition"),
            "Nx": _count(lower, "nxwind"), "Ny": _count(lower, "nywind"),
            "Nz": _count(lower, "nzwind"), "Nt": _count(lower, "ntwind"),
            "t_h": get_value(lower, "time", two=True),
            "x_range": get_value(lower, "x_range", two=True),
            "y_range": get_value(lower, "y_range", two=True),
            "z_range": get_value(lower, "z_range", two=True),
            "when": _when(text, lower), "f107": _f107(lower),
            "lines": [ln.rstrip() for ln in text.split("\n")[:3]]}


def n_coord(n, lo, hi):
    """The explicit-axis values written for one axis (``wind_header.f``'s rule): n when
    the axis has more than one node and its range is absent or not ascending, else 0."""
    if n is not None and n > 1 and (lo is None or hi is None or hi <= lo):
        return n
    return 0


def _x_range(H):
    """The x range as the explicit-axis test reads it: unwrapped across the date line
    on a latitude-longitude frame."""
    lo, hi = H["x_range"]
    if (H["i_grid"] is not None and H["i_grid"] < 0 and (H["Nx"] or 0) > 1
            and lo is not None and hi is not None and hi < lo):
        hi += 360.0
    return lo, hi


def _windfile_of(nf):
    """A '#neutral lattice' read by read_neutral as a :class:`WindFile` (the block's
    tokens under parse_header's names, the stored body)."""
    H = parse_header(nf.block)
    H["hdr"] = nf.hdr
    names = ["U", "V", "T", "P"]
    coords = {a: nf.coords[a] for a in nf.explicit_axes}
    t0, t1 = nf.block_tokens["time_h"]
    nt = nf.block_tokens["Ntwind"]
    t_h = (np.array([t0]) if nt == 1 else
           t0 + (t1 - t0) / (nt - 1) * np.arange(nt, dtype=np.float64))
    return WindFile(H, nf.coords["z"], t_h, names, nf.stored, coords)


def read_lattice(path):
    """A lattice background.neutral as a :class:`WindFile`, through :func:`read_neutral`
    (every stop applies); a column file and any file whose line 1 is not
    '#neutral lattice hdr=...' are refused naming what they are.  The reader of the
    stage's tools."""
    with open(path, "rb") as f:
        head = f.read(64)
    if head.startswith(b"#neutral lattice"):
        return _windfile_of(read_neutral(path))
    if head.startswith(b"#neutral"):
        raise ValueError("%s: a background.neutral column file, not a lattice" % path)
    raise ValueError("%s: line 1: not a lattice background.neutral (line 1 is not "
                     "'#neutral lattice hdr=' with eight digits)" % path)


def solver_header(wf):
    """The block of a read lattice (:func:`read_lattice`) under the names the solver
    gives it in ``wind_header.f wind_header()``:
    ``{Nxwind, Nywind, Nzwind, Ntwind, i_wind_grid,
    n_wind_grid, t0_wind, t1_wind, dt_wind, frame_times, z_levels}`` -- the times in
    seconds (t0 and t1 the Time range times SCALE_TIME, dt_wind = (t1 - t0)/(Ntwind
    - 1), 1e9 for one frame, as the routine sets it; ``frame_times`` the file's frame
    times t0 + (n - 1) dt_wind),
    ``n_wind_grid`` the count of the explicit axes and ``z_levels`` the level
    heights [m]."""
    H = wf.header
    t0, t1 = (0.0 if v is None else v * SCALE_TIME for v in H["t_h"])
    nt = H["Nt"]
    dt = (t1 - t0) / (nt - 1) if nt > 1 else 1e9
    n_grid = (n_coord(H["Nx"], *_x_range(H)) + n_coord(H["Ny"], *H["y_range"])
              + n_coord(H["Nz"], *H["z_range"]))
    return {"Nxwind": H["Nx"], "Nywind": H["Ny"], "Nzwind": H["Nz"], "Ntwind": nt,
            "i_wind_grid": 0 if H["i_grid"] is None else H["i_grid"],
            "n_wind_grid": n_grid, "t0_wind": t0, "t1_wind": t1, "dt_wind": dt,
            "frame_times": wf.t_h * SCALE_TIME,
            "z_levels": wf.z_m}


def column(wf, i=None, j=None):
    """Each variable's column of a read lattice at horizontal node (i, j) (0-based;
    None takes the centre node Nx // 2, Ny // 2, the only one of a one-column file):
    ``{name: float64 array (Nt, Nz)}`` over every frame, with the lowest level's
    missing values (below -200) replaced by level 2 as
    ``read_background_wind.f read_background_wind()`` replaces them.  A value that is
    not finite, or a temperature outside T_RANGE (no atmosphere's, so the bytes are not
    those of the solver's float32), is refused (ValueError), naming the frame and the
    level, and naming the other byte order where the temperatures read in it."""
    nt, nvar, nz, ny, nx = wf.body.shape
    i = nx // 2 if i is None else int(i)
    j = ny // 2 if j is None else int(j)
    raw = np.array(wf.body[:, :, :, j, i])
    out = raw.astype(np.float64)
    if nz > 1:
        low = out[:, :, 0] < -200.0
        out[:, :, 0][low] = out[:, :, 1][low]
    lo, hi = T_RANGE
    bad = ~np.isfinite(out)
    t = out[:, wf.names.index("T"), :]
    odd = np.isfinite(t) & ((t <= lo) | (t >= hi))
    if bad.any() or odd.any():
        if bad.any():
            n, v, k = (int(a[0]) for a in np.nonzero(bad))
            what = "%s is not finite" % wf.names[v]
        else:
            n, k = (int(a[0]) for a in np.nonzero(odd))
            what = "T = %g K, outside %g to %g K" % (t[n, k], lo, hi)
        msg = "column (%d, %d) of the file, frame %d, level %d: %s" % (i, j, n + 1, k + 1,
                                                                        what)
        ts = raw[:, wf.names.index("T"), 1 if nz > 1 else 0:].byteswap()
        ts = ts.astype(np.float64)
        if np.all(np.isfinite(ts)) and np.all((ts > lo) & (ts < hi)):
            msg += ("; the temperatures read in the other byte order, so the file was "
                    "written on a machine of the other endianness")
        raise ValueError(msg)
    return {name: out[:, v, :] for v, name in enumerate(wf.names)}


# ------------------------------------------------------------------------------ check

def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Read a background.neutral strictly and "
                                 "print OK or its stop.")
    ap.add_argument("cmd", choices=["check"])
    ap.add_argument("file")
    ap.add_argument("--faces", nargs=2, type=float, metavar=("Z_B", "Z_T"),
                    help="the column ladder's bottom and top faces [m]")
    a = ap.parse_args(argv)
    try:
        nf = read_neutral(a.file, faces=a.faces)
    except NeutralError as e:
        print(e)
        return 1
    what = nf.layout if nf.form == "column" else "%dx%dx%dx%d" % tuple(
        nf.block_tokens[k] for k in ("Nxwind", "Nywind", "Nzwind", "Ntwind"))
    if nf.form == "lattice" and nf.block_tokens["when_date"] is not None:
        what += ", block when date %d UT %d s" % (nf.block_tokens["when_date"],
                                                   nf.block_tokens["when_ut_s"])
    print("OK: %s: %s, %s, gravity %s, %d composition row(s)" % (
        a.file, nf.form, what, nf.gravity["law"], len(nf.composition["z"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
