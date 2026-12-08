#!/usr/bin/env python3
"""build_corpus.py - write the background.neutral test corpus and its expected.json.

Recurring task: after a change of the specification
(skill/stages/assimilation/reference/background-neutral.md), regenerate the corpus that
every reader of background.neutral is tested against, then commit the script and its
output together; tests/test_neutral_corpus.py checks that this script rewrites the
committed corpus byte for byte.

The script is standalone: plain string formatting, decimal and struct, and no reader or
writer of the repository.  It writes

* known-value files (kv_*.neutral and the two valid bases base_*.neutral): small and
  asymmetric (a different size on every axis, non-uniform nodes, a different closed
  form in every column, record and frame), every value a closed form of its indices;
* malformed files (bad_*.neutral): each differs from a valid base in one respect and
  breaks one rule of the specification's stop table;
* expected.json: for each known-value file its closed forms and the values a reader
  returns (shortest round-trip decimal strings, each naming one binary64 exactly), and
  for each malformed file the rule it breaks, its location text and the words its
  message contains.

The composition values between table nodes (composition_at) come from this script's
own transcription of spline_subs.f spline(), tridag() and splint() (solver_spline(),
solver_splint() below), written from the Fortran source and not from any reader.

Usage: build_corpus.py [--out DIR]     (default: the directory of this script)
"""
import argparse
import json
import os
import struct
from decimal import Decimal as D

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = "skill/stages/assimilation/reference/background-neutral.md"


# ----------------------------------------------------------------- numbers and text

def val(token):
    """The binary64 a token names, as its shortest round-trip decimal string."""
    return repr(float(token))


def plain(d):
    """A Decimal as a fixed-point token with at least one fraction digit."""
    s = format(d.normalize(), "f")
    return s if "." in s else s + ".0"


def spelled(d, which):
    """The Decimal d written in one of four admitted spellings (each names exactly d)."""
    which %= 4
    if which == 0 or d == 0:
        return plain(d)
    n = d.normalize()
    sci = format(n, ".%dE" % max(len(n.as_tuple().digits) - 1, 0))   # e.g. 2.914E+2
    if which == 1:
        return sci
    if which == 2:
        low = sci.lower()
        return low if low.startswith("-") else "+" + low   # e.g. +2.914e+2
    if d == d.to_integral_value():
        return plain(d)[:-1]                               # e.g. 300.
    if abs(d) < 1:
        return plain(d).replace("0.", ".", 1)              # e.g. -.25
    return plain(d)


def row(tokens):
    return " " + " ".join(tokens)


def text(lines):
    return ("\n".join(lines) + "\n").encode("ascii")


# ----------------------------------------------------------------- the composition spline

def solver_spline(x, y):
    """spline_subs.f spline() as atmos_master.f calls it (both end flags 0, both end
    parameters 0.0), followed by spline_subs.f tridag(), transcribed operation for
    operation from the Fortran source in binary64 (one rounding per operation, the
    order of the source, no fused multiply-add: the production posture's -O1)."""
    n = len(x)
    c6 = 1.0 / 6.0
    a, b, c, r = [0.0] * n, [0.0] * n, [0.0] * n, [0.0] * n
    for i in range(1, n + 1):
        ip1, im1 = i + 1, i - 1
        if i == 1:
            im1 = n - 1
            delta_m = x[n - 1] - x[n - 2]
            delta_0 = x[ip1 - 1] - x[i - 1]
        elif i == n:
            ip1 = 2
            delta_m = x[i - 1] - x[im1 - 1]
            delta_0 = x[1] - x[0]
        else:
            delta_m = x[i - 1] - x[im1 - 1]
            delta_0 = x[ip1 - 1] - x[i - 1]
        a[i - 1] = c6 * delta_m
        c[i - 1] = c6 * delta_0
        b[i - 1] = 2.0 * (a[i - 1] + c[i - 1])
        r[i - 1] = (y[ip1 - 1] - y[i - 1]) / delta_0 - (y[i - 1] - y[im1 - 1]) / delta_m
    p1 = p2 = 0.0
    a[0], b[0], c[0], r[0] = 0.0, 1.0, -p1, 0.0
    a[n - 1], b[n - 1], c[n - 1], r[n - 1] = -p2, 1.0, 0.0, 0.0
    # tridag(a, b, c, r, n)
    w, u = [0.0] * n, [0.0] * n
    b_inv = 1.0 / b[0]
    u[0] = r[0] * b_inv
    for i in range(2, n + 1):
        w[i - 1] = c[i - 2] * b_inv
        b_inv = 1.0 / (b[i - 1] - a[i - 1] * w[i - 1])
        u[i - 1] = (r[i - 1] - a[i - 1] * u[i - 2]) * b_inv
    r[n - 1] = u[n - 1]
    for i in range(n - 1, 0, -1):
        r[i - 1] = u[i - 1] - w[i] * r[i]
    return r


def solver_splint(xa, ya, y2a, x):
    """spline_subs.f splint(): the value y at x, transcribed as solver_spline() is
    (a**3 as (a*a)*a, the sum left to right, |y| < 1e-16 set to 0)."""
    n = len(xa)
    if x < xa[0]:
        klo, khi = 1, 2
    else:
        klo, khi = 1, n
        while khi - klo > 1:
            k = (khi + klo) // 2
            if xa[k - 1] > x:
                khi = k
            else:
                klo = k
    h = xa[khi - 1] - xa[klo - 1]
    assert h != 0.0
    fac1 = h / 6.0
    fac2 = h * fac1
    fac3 = 1.0 / h
    aa = (xa[khi - 1] - x) * fac3
    bb = (x - xa[klo - 1]) * fac3
    cc = ((aa * aa) * aa - aa) * fac2
    dd = ((bb * bb) * bb - bb) * fac2
    y = aa * ya[klo - 1] + bb * ya[khi - 1] + cc * y2a[klo - 1] + dd * y2a[khi - 1]
    if abs(y) < 1.0e-16:
        y = 0.0
    return y


def composition_at(z, gamma, r):
    """Composition values at heights around and between the nodes of a table (strings
    of binary64 values): one row returns the row; two or more rows return
    solver_splint() of solver_spline() at each height."""
    z, gamma, r = [float(t) for t in z], [float(t) for t in gamma], [float(t) for t in r]
    if len(z) == 1:
        return [{"z": h, "gamma": repr(gamma[0]), "R": repr(r[0])}
                for h in ("-1.0e5", "0.0", "123456.789", "5.0e5")]
    hs = {z[0] - 100000.0, z[0] - 1000.0, 0.0, z[-1] + 1000.0, z[-1] + 100000.0}
    for i in range(len(z) - 1):
        d = z[i + 1] - z[i]
        hs |= {z[i], z[i] + d / 4.0, z[i] + d / 2.0, z[i] + 3.0 * d / 4.0}
    hs.add(z[-1])
    g2, r2 = solver_spline(z, gamma), solver_spline(z, r)
    return [{"z": repr(h), "gamma": repr(solver_splint(z, gamma, g2, h)),
             "R": repr(solver_splint(z, r, r2, h))} for h in sorted(hs)]


def poly(c0, c1=0, c2=0):
    """k -> c0 + c1 (k - 1) + c2 (k - 1)^2 as Decimals, and its closed form."""
    c0, c1, c2 = D(str(c0)), D(str(c1)), D(str(c2))

    def f(k):
        return c0 + c1 * (k - 1) + c2 * (k - 1) ** 2
    form = "%s + %s (k-1) + %s (k-1)^2" % (c0, c1, c2)
    return f, form


# ----------------------------------------------------------------- the column form

class Column:
    """A column file: its blocks as Decimal tables and the text a writer gives them."""

    def __init__(self, name, *, provenance=None, gravity=None, comp, static=None,
                 records=None, spell=False, faces=None, count_text=None, tokens=None,
                 note=""):
        self.name, self.provenance, self.gravity = name, provenance, gravity
        self.count_text = count_text
        self.tokens = tokens or {}       # {(block, k, column): the token written there}
        self.comp, self.static, self.records = comp, static, records
        self.spell, self.faces, self.note = spell, faces, note

    def _tok(self, tag, d, r, c, name):
        if (tag, r, name) in self.tokens:
            return self.tokens[(tag, r, name)]
        return spelled(d, r + c) if self.spell else plain(d)

    def _rows(self, tag, names, cols, n):
        out = []
        for k in range(1, n + 1):
            out.append(row([self._tok(tag, cols[c][0](k), k, i, c)
                            for i, c in enumerate(names)]))
        return out

    def lines(self):
        L = ["#neutral column"]
        if self.provenance:
            L.append("#provenance " + " ".join("%s=%s" % kv for kv in self.provenance))
        if self.gravity:
            L.append("#gravity " + self.gravity)
        names, cols, n = self.comp
        L += ["#composition", "# " + " ".join(names)] + self._rows("composition", names,
                                                                    cols, n)
        if self.static:
            names, cols, n = self.static
            L += ["#static", "# " + " ".join(names)] + self._rows("static", names, cols, n)
        if self.records:
            names, times, blocks = self.records
            count = self.count_text or "%d" % len(times)
            assert int(count) == len(times)
            L += ["#records " + count, "# " + " ".join(names)]
            for t, (cols, n) in zip(times, blocks):
                L.append("#t " + plain(D(t)))
                L += self._rows("t", names, cols, n)
        return L

    def data(self):
        return text(self.lines())

    def _block(self, tag, names, cols, n):
        out = {"names": list(names), "rows": n,
               "closed_form": {c: cols[c][1] for c in names}}
        for i, c in enumerate(names):
            out[c] = [val(self._tok(tag, cols[c][0](k), k, i, c)) for k in range(1, n + 1)]
        held = sorted((k, c, t) for (b, k, c), t in self.tokens.items() if b == tag)
        if held:
            out["tokens_held"] = [{"k": k, "column": c, "token": t} for k, c, t in held]
        return out

    def expected(self):
        e = {"form": "column", "note": self.note}
        st = self.static[0] if self.static else ()
        rc = self.records[0] if self.records else ()
        e["layout"] = {(4, 0): "static u v T", (3, 2): "static u v, T records",
                       (0, 4): "T, u and v records"}[(len(st), len(rc))]
        e["provenance"] = dict(self.provenance or [])
        g = self.gravity
        if g is None:
            e["gravity"] = {"law": "default"}
        elif g.strip() == "g0=0":
            e["gravity"] = {"law": "zero"}
        else:
            kv = dict(t.split("=") for t in g.split())
            e["gravity"] = {"law": "stated", "g0": val(kv["g0"]), "reff": val(kv["reff"])}
        e["composition"] = self._block("composition", *self.comp)
        e["composition_at"] = composition_at(e["composition"]["z"],
                                             e["composition"]["gamma"],
                                             e["composition"]["R"])
        if self.static:
            e["static"] = self._block("static", *self.static)
        if self.records:
            names, times, blocks = self.records
            e["records"] = {"count": len(times), "names": list(names),
                            "t": [val(plain(D(t))) for t in times],
                            "blocks": [self._block("t", names, cols, n)
                                       for cols, n in blocks]}
        if self.faces:
            e["faces_m"] = self.faces
        return e


def col_k1():
    comp = (("z", "gamma", "R"),
            {"z": poly(-2000, 31000, 1500), "gamma": poly("1.4015", 0, "-0.0125"),
             "R": poly("287.11", "3.7", "0.45")}, 4)
    static = (("z", "u", "v", "T"),
              {"z": poly(-3000, 18000, 800), "u": poly("12.5", "-3.25", "0.4"),
               "v": poly("-4.75", "1.5", "0.05"), "T": poly("291.4", "-21.3", "5.05")}, 6)
    return Column("kv_column_static.neutral",
                  provenance=[("when", "2022-01-17T16:43"), ("f107", "152.3"),
                              ("f107a", "139.8"), ("ap", "12"), ("lat", "-12.05"),
                              ("lon", "-75.33")],
                  comp=comp, static=static, spell=True, faces=[-1000.0, 100000.0],
                  note="layout static u v T; the default gravity law; a varying "
                       "four-row composition table; every provenance key")


def col_k2():
    comp = (("z", "gamma", "R"),
            {"z": poly(-1200, 21600, 21000), "gamma": poly("1.4", "-0.01", "-0.015"),
             "R": poly("287.0", "1.25", "2.5")}, 3)
    static = (("z", "u", "v"),
              {"z": poly(-1500, 20000, 8000), "u": poly("3.375", "-0.875", "0.625"),
               "v": poly("-0.8", "-1.1", "0.35")}, 4)
    blocks = []
    for n, (m, dz) in enumerate(((3, 63000), (5, 30000), (4, 41000)), start=1):
        t0 = D("250") + 10 * n
        blocks.append(({"z": poly(-1000 - 250 * (n - 1), dz, 500),
                        "T": poly(t0 + D("6.75"), "6.25", "-0.5")}, m))
    records = (("z", "T"), ["0.0", "1800.0", "5400.0"], blocks)
    return Column("kv_column_records_T.neutral",
                  gravity="g0=9.80665 reff=6371008.8", comp=comp, static=static,
                  records=records, spell=True, faces=[-900.0, 125000.0],
                  note="layout static u v with T records (3 records of 3, 5 and 4 rows "
                       "at non-uniform times); a stated gravity law; a varying "
                       "three-row composition table; record n: z = -1000 - 250 (n-1) "
                       "+ D_n (k-1) + 500 (k-1)^2 with D = 63000, 30000, 41000 and "
                       "T = 250 + 10 n + 6.75 + 6.25 (k-1) - 0.5 (k-1)^2")


def col_k3():
    comp = (("z", "gamma", "R"),
            {"z": poly("0.0"), "gamma": poly("1.4"), "R": poly("287.0")}, 1)
    blocks = []
    for n, (m, dz) in enumerate(((4, 17000), (3, 26000)), start=1):
        blocks.append(({"z": poly(-100 + 50 * (n - 1), dz, 100 * (2 - n)),
                        "T": poly(D("298.25") - D("0.125") * n, "-1.75", "1.75"),
                        "u": poly(D("2.5") * n - D("1.17"), "-1.14", "0.03"),
                        "v": poly(D("-1.6") + D("0.7") * n + D("0.45"), "0.45")}, m))
    records = (("z", "T", "u", "v"), ["-600.0", "2400.5"], blocks)
    return Column("kv_column_records_Tuv.neutral",
                  provenance=[("when", "2021-12-31T23:59")], gravity="g0=0",
                  comp=comp, records=records, spell=True, faces=[0.0, 50000.0],
                  note="layout T, u and v records (2 records of 4 and 3 rows, the first "
                       "at a negative model time); the zero gravity law; a one-row "
                       "composition table, returned exactly at every height")


def col_k4():
    comp = (("z", "gamma", "R"),
            {"z": poly(-2000, 100000), "gamma": poly("1.4"), "R": poly("287.0")}, 2)
    static = (("z", "u", "v"),
              {"z": poly(-2000, 49000, 1000), "u": poly("9.75", "-0.5"),
               "v": poly("0.0625", "0.125", "0.0625")}, 3)
    records = (("z", "T"), ["120.0"],
               [({"z": poly(-2000, 102000), "T": poly("325.0", "25.0")}, 2)])
    return Column("kv_column_records1.neutral",
                  gravity="g0=9.81 reff=1e+22", comp=comp, static=static,
                  records=records, spell=False, faces=[-2000.0, 98000.0],
                  note="layout static u v with one T record (held at every time); a "
                       "uniform stated gravity law; a two-row table of equal rows (no "
                       "varying table, so no coverage rule); no provenance")


def base_column():
    comp = (("z", "gamma", "R"),
            {"z": poly("-1500.0", "121500.0"), "gamma": poly("1.4", "-0.02"),
             "R": poly("287.0", "8.5")}, 2)
    static = (("z", "u", "v", "T"),
              {"z": poly("-2000.0", "20500.0", "21500.0"),
               "u": poly("3.5", "23.25", "-14.0"), "v": poly("-1.25", "5.125", "0.125"),
               "T": poly("290.0", "-129.125", "94.625")}, 3)
    return Column("base_column.neutral",
                  provenance=[("when", "2024-03-09T06:30"), ("f107", "101.5")],
                  gravity="g0=9.81 reff=6371000.0", comp=comp, static=static,
                  faces=[-1000.0, 120000.0],
                  note="the valid base of the malformed column files (layout static "
                       "u v T)")


def base_records(name="base_records.neutral", count_text=None,
                 note="the valid base of the malformed records files (layout T, u "
                      "and v records)"):
    comp = (("z", "gamma", "R"),
            {"z": poly("0.0"), "gamma": poly("1.4"), "R": poly("287.0")}, 1)
    b1 = ({"z": poly("-500.0", "70500.0", "-10000.0"), "T": poly("280.0", "-124.0", "74.5"),
           "u": poly("1.0", "31.25", "-17.0"), "v": poly("-2.0", "5.125", "-0.125")}, 3)
    b2 = ({"z": poly("-500.0", "101000.0"), "T": poly("282.0", "53.0"),
           "u": poly("1.5", "-5.5"), "v": poly("-2.5", "10.5")}, 2)
    records = (("z", "T", "u", "v"), ["0.0", "3600.0"], [b1, b2])
    return Column(name, comp=comp, records=records, faces=[0.0, 100000.0],
                  count_text=count_text, note=note)


def col_k5():
    return base_records("kv_column_records_zeros.neutral", count_text="0000000002",
                        note="base_records.neutral with its #records count written "
                             "0000000002: leading zeros are admitted, the count is 2")


def col_k6():
    b = base_column()
    return Column("kv_column_tokens.neutral", provenance=b.provenance, gravity=b.gravity,
                  comp=b.comp, static=b.static, faces=b.faces,
                  tokens={("static", 2, "u"): "2.2250738585072013830902327173324040642192"
                                              "159804623318306e-308",
                          ("static", 3, "v"): "0e-99999999999999999999999",
                          ("static", 1, "u"): "-0.0e99999999999"},
                  note="base_column.neutral with three static tokens written in long "
                       "forms (tokens_held): u at row 2 a 56-digit token just above "
                       "2**-1022 (a number, read as 2.2250738585072014e-308), v at row 3 "
                       "a zero with a 23-digit negative exponent and u at row 1 a "
                       "negative zero with an 11-digit exponent (both read as zero)")


# ----------------------------------------------------------------- the lattice form

def f72(x):
    s = "%7.2f" % x
    assert len(s) == 7, x
    return s


#: the substrings a case name may not hold (get_wind_header.f get_wind_header())
GUARD = ("nxwind", "nywind", "nzwind", "ntwind", "time", "pressure", "grid", "range",
         "composition", "f107", "when=")


def block240(case, grid, t_h, ranges, dims, when=None, f107=None):
    """The 240-byte block in the form get_wind_header.f get_wind_header() writes it
    (its pressure flag 1)."""
    nx, ny, nz, nt = dims
    low = case.lower()
    assert not any(t in low for t in GUARD), case
    l1 = ("# Case = " + case.ljust(16)[:16] + "i_grid = " + str(grid).ljust(4) +
          "i_pressure = " + "1".ljust(4) + "Time" +
          "[" + f72(t_h[0]) + ":" + f72(t_h[1]) + "] " + " |")
    legacy = ("# Nxwind = " + str(nx).ljust(8) + "Nywind = " + str(ny).ljust(8) +
              "Nzwind = " + str(nz).ljust(8) + "Ntwind = " + str(nt).ljust(8) +
              "        |")
    c_when = "when=" + when if when else ""
    c_f107 = "f107=%.1f" % f107 if f107 else ""
    if c_when or c_f107:
        c_prov = (c_when + " " + c_f107).rstrip()
        l2 = "# Nxwind=%d Nywind=%d Nzwind=%d Ntwind=%d" % dims + " " + c_prov
        if len(l2) > 79:
            l2 = legacy
    else:
        l2 = legacy

    def rng(r):
        return " " * 18 if r is None else "[" + f72(r[0]) + ":" + f72(r[1]) + "] "
    l3 = ("# x_range" + rng(ranges[0]) + "y_range" + rng(ranges[1]) +
          "z_range" + rng(ranges[2]) + " |")
    b = (l1 + "\n" + l2 + "\n" + l3 + "\n").encode("ascii")
    assert len(b) <= 240
    return b + b" " * (240 - len(b)), [l1, l2, l3]


CLOSED = {
    "U": ("100 n + 10 i + j + 0.125 k",
          lambda n, i, j, k: 100 * n + 10 * i + j + 0.125 * k),
    "V": ("-(50 n + 7 i + 3 j + 0.25 k)",
          lambda n, i, j, k: -(50 * n + 7 * i + 3 * j + 0.25 * k)),
    "T": ("200 + 30 n + 4 i + 1.5 j + 9 k",
          lambda n, i, j, k: 200 + 30 * n + 4 * i + 1.5 * j + 9 * k),
    "p": ("100000 / 2^(k-1) + 1000 n + 100 i + 10 j",
          lambda n, i, j, k: 100000.0 / 2 ** (k - 1) + 1000 * n + 100 * i + 10 * j),
}


class Lattice:
    def __init__(self, name, *, preamble, case, grid, t_h, dims, ranges, axes,
                 when=None, f107=None, fills=(), block_lines=None, note=""):
        self.name, self.preamble, self.case, self.grid = name, preamble, case, grid
        self.block_lines = block_lines
        self.t_h, self.dims, self.ranges = t_h, dims, ranges
        self.axes, self.when, self.f107 = axes, when, f107
        self.fills, self.note = fills, note
        self.vars = ["U", "V", "T", "p"]

    def stored(self, v, n, i, j, k):
        for (fn, fv, fi, fj, fk, x) in self.fills:
            if (fn, fv, fi, fj, fk) == (n, v, i, j, k):
                return x
        return CLOSED[v][1](n, i, j, k)

    def returned(self, v, n, i, j, k):
        x = self.stored(v, n, i, j, k)
        if k == 1 and x < -200.0:
            return self.stored(v, n, i, j, 2)
        return x

    def parts(self):
        if self.block_lines:
            lines = list(self.block_lines)
            blk = ("\n".join(lines) + "\n").encode("ascii")
            assert len(blk) <= 240
            blk += b" " * (240 - len(blk))
        else:
            blk, lines = block240(self.case, self.grid, self.t_h, self.ranges,
                                  self.dims, self.when, self.f107)
        pre = text(self.preamble)
        hdr = 30 + len(pre) + 240
        head = ("#neutral lattice hdr=%08d\n" % hdr).encode("ascii") + pre
        return head, blk, lines, hdr

    def body(self):
        nx, ny, nz, nt = self.dims
        out = bytearray()
        for a in "xyz":
            if a in self.axes:
                for x in self.axes[a]:
                    assert struct.unpack("<f", struct.pack("<f", x))[0] == x
                out += struct.pack("<%df" % len(self.axes[a]), *self.axes[a])
        for n in range(1, nt + 1):
            for v in self.vars:
                for k in range(1, nz + 1):
                    for j in range(1, ny + 1):
                        for i in range(1, nx + 1):
                            x = self.stored(v, n, i, j, k)
                            assert struct.unpack("<f", struct.pack("<f", x))[0] == x
                            out += struct.pack("<f", x)
        return bytes(out)

    def data(self):
        head, blk, _lines, _hdr = self.parts()
        return head + blk + self.body()

    def coords(self):
        """The solver's node coordinates: degrees on a latitude-longitude lattice, m on
        an x-y lattice for x and y; m for z (wind_header.f, read_background_wind.f)."""
        nx, ny, nz, nt = self.dims
        out = {}
        for a, n, r in zip("xyz", (nx, ny, nz), self.ranges):
            if a in "xy" and nx == 1 and ny == 1:
                out[a] = None          # one column: no horizontal coordinate is read
                continue
            if a in self.axes:
                out[a] = [repr(float(x)) for x in self.axes[a]]
                continue
            lo, hi = float(f72(r[0])), float(f72(r[1]))
            if a == "x" and self.grid < 0 and n > 1 and lo > hi:
                hi += 360
            if a == "z" or self.grid > 0:
                lo, hi = lo * 1000.0, hi * 1000.0
            d = (hi - lo) / (n - 1) if n > 1 else 0.0
            out[a] = [repr(lo + d * (i - 1)) for i in range(1, n + 1)]
        return out

    def expected(self):
        head, blk, lines, hdr = self.parts()
        nx, ny, nz, nt = self.dims
        t0, t1 = (float(f72(t)) * 3600.0 for t in self.t_h)
        dt = (t1 - t0) / (nt - 1) if nt > 1 else None
        e = {"form": "lattice", "note": self.note, "hdr": hdr,
             "preamble_lines": [l.decode() for l in head.split(b"\n")[:-1]],
             "block_lines": lines,
             "block": {"Nxwind": nx, "Nywind": ny, "Nzwind": nz, "Ntwind": nt,
                       "i_grid": self.grid, "pressure": 1,
                       "time_h": [val(f72(t)) for t in self.t_h],
                       "when": self.when,
                       "when_date": None if self.when is None else
                       10000 * int(self.when[0:4]) + 100 * int(self.when[5:7])
                       + int(self.when[8:10]),
                       "when_ut_s": None if self.when is None else
                       3600 * int(self.when[11:13]) + 60 * int(self.when[14:16]),
                       "f107": None if self.f107 is None
                       else val("%.1f" % self.f107)},
             "explicit_axes": [a for a in "xyz" if a in self.axes],
             "coords": self.coords(),
             "dt_wind_s": None if dt is None else repr(dt),
             "block_times_s": None if dt is None
             else [repr(t0 + dt * m) for m in range(nt)],
             "block_times_note": "the block's Time axis in seconds, 3600 t0 + dt_wind_s "
                                 "(m-1) for frame m, null on a static lattice (its Time "
                                 "pair is not used); not the model time of frame m, which "
                                 "t_adjust_wind and n_frame0_w set",
             "variables": self.vars,
             "closed_form": {v: CLOSED[v][0] for v in self.vars},
             "index_note": "values keyed 'n,var,i,j,k' (1-based frame, variable, x, y "
                           "and z index), as a reader returns them after the level-1 "
                           "fill",
             "fills": [{"n": fn, "var": fv, "i": fi, "j": fj, "k": fk,
                        "stored": repr(float(x)),
                        "returned": repr(float(self.returned(fv, fn, fi, fj, fk)))}
                       for (fn, fv, fi, fj, fk, x) in self.fills],
             "size": len(self.data())}
        vals = {}
        for n in range(1, nt + 1):
            for v in self.vars:
                for k in range(1, nz + 1):
                    for j in range(1, ny + 1):
                        for i in range(1, nx + 1):
                            vals["%d,%s,%d,%d,%d" % (n, v, i, j, k)] = \
                                repr(float(self.returned(v, n, i, j, k)))
        e["values"] = vals
        pre = {}
        for l in e["preamble_lines"]:
            if l.startswith("#provenance "):
                pre["provenance"] = dict(t.split("=") for t in l.split()[1:])
            if l.startswith("#gravity "):
                pre["gravity"] = l[len("#gravity "):]
        e["provenance"] = pre.get("provenance", {})
        g = pre.get("gravity")
        if g is None:
            e["gravity"] = {"law": "default"}
        elif g == "g0=0":
            e["gravity"] = {"law": "zero"}
        else:
            kv = dict(t.split("=") for t in g.split())
            e["gravity"] = {"law": "stated", "g0": val(kv["g0"]), "reff": val(kv["reff"])}
        comp = [l.split() for l in e["preamble_lines"]
                if l and not l.startswith("#")]
        e["composition"] = {"z": [val(r[0]) for r in comp],
                            "gamma": [val(r[1]) for r in comp],
                            "R": [val(r[2]) for r in comp]}
        e["composition_at"] = composition_at(e["composition"]["z"],
                                             e["composition"]["gamma"],
                                             e["composition"]["R"])
        return e


def lat_l1():
    pre = ["#gravity g0=9.81 reff=1e+22", "#composition", "# z gamma R",
           " -1000.0 1.4 287.0", " 95000.0 1.39 289.5"]
    return Lattice("kv_lattice_static_p.neutral", preamble=pre, case="KV-STATIC-P",
                   grid=1, t_h=(0.0, 0.0), dims=(3, 2, 4, 1),
                   ranges=((0.0, 20.0), (-5.0, 7.5), (0.0, 90.0)), axes={},
                   fills=[(1, "U", 2, 1, 1, -999.0)],
                   note="a static x-y lattice (i_grid 1, ranges in km), no explicit "
                        "axis, the block's line 2 without provenance, a stated gravity "
                        "law and a varying two-row table; U at (n,i,j,k) = (1,2,1,1) is "
                        "stored below -200 and filled from k = 2")


def lat_l2():
    pre = ["#provenance when=2023-11-05T09:15 f107=90.2 f107a=95.0 ap=7 lat=-44.0 "
           "lon=170.0", "#composition", "# z gamma R", " 0.0 1.4 287.0"]
    axes = {"x": [165 + 1.25 * i + 0.25 * i * i for i in range(1, 5)],
            "y": [-47 + 0.5 * j + 0.75 * j * j for j in range(1, 4)],
            "z": [-500 + 4000 * (k - 1) + 1500 * (k - 1) ** 2 for k in range(1, 6)]}
    return Lattice("kv_lattice_static_axes.neutral", preamble=pre, case="KV-AXES",
                   grid=-1, t_h=(0.0, 0.0), dims=(4, 3, 5, 1),
                   ranges=(None, None, None), axes=axes, when="2023-11-05T12:00",
                   f107=88.4,
                   note="a static latitude-longitude lattice with explicit x, y and z "
                        "axes (x = 165 + 1.25 i + 0.25 i^2 deg, y = -47 + 0.5 j + 0.75 "
                        "j^2 deg, z = -500 + 4000 (k-1) + 1500 (k-1)^2 m), every "
                        "provenance key and a one-row table")


def lat_l3():
    pre = ["#composition", "# z gamma R", " -500.0 1.4015 287.11",
           " 30000.0 1.4 287.5", " 200000.0 1.37 301.25"]
    axes = {"z": [2500 * (k - 1) + 250 * (k - 1) ** 2 for k in range(1, 7)]}
    return Lattice("kv_lattice_time_p_axes.neutral", preamble=pre, case="KV-CLOCK-P",
                   grid=-1, t_h=(0.0, 6.0), dims=(2, 3, 6, 3),
                   ranges=((179.5, -179.5), (-44.5, -43.0), None), axes=axes,
                   when="2025-06-25T00:00", fills=[(2, "T", 1, 3, 1, -300.5)],
                   note="a time-dependent latitude-longitude lattice, an x range "
                        "across the date line (unwrapped to 180.5), an explicit z axis "
                        "(z = 2500 (k-1) + 250 (k-1)^2 m), when= alone in the block, the "
                        "default gravity law and a varying three-row table; T at "
                        "(2,1,3,1) is stored below -200 and filled from k = 2")


def lat_l4():
    pre = ["#gravity g0=0", "#composition", "# z gamma R", " 0.0 1.4 287.0"]
    return Lattice("kv_lattice_time_range.neutral", preamble=pre, case="KV-CLOCK",
                   grid=2, t_h=(1.5, 2.0), dims=(5, 1, 3, 2),
                   ranges=((-10.0, 30.0), (4.0, 4.0), (0.0, 60.0)), axes={},
                   f107=95.5,
                   note="a time-dependent x-y lattice (i_grid 2), ranges on every "
                        "axis (y degenerate, Nywind 1), f107= "
                        "alone in the block (two blanks before it, as the writer forms "
                        "it), the zero gravity law and a one-row table")


def lat_l5():
    """One column (Nx = Ny = 1) in the spacing of the converted lattices: three lines of
    79 characters closed by ' |', no padding, integer x fields, and an x range outside
    the latitude-longitude bounds that a one-column lattice neither scales nor checks."""
    def line(t):
        t = t.ljust(77) + " |"
        assert len(t) == 79, t
        return t
    lines = [line("# Case = KV-COLUMN       i_grid =-1   i_pressure = 1   "
                  "Time[   0.00:   0.50]"),
             line("# Nxwind =     1   Nywind =     1   Nzwind =     4   Ntwind =     2"),
             line("# x_range[   -190:   -190] y_range[ -43.60: -43.60] "
                  "z_range[   0.00:   0.00]")]
    pre = ["#composition", "# z gamma R", " 0.0 1.4 287.0"]
    axes = {"z": [1000 * (k - 1) + 2000 * (k - 1) ** 2 for k in range(1, 5)]}
    return Lattice("kv_lattice_column.neutral", preamble=pre, case="KV-COLUMN",
                   grid=-1, t_h=(0.0, 0.5), dims=(1, 1, 4, 2),
                   ranges=((-190.0, -190.0), (-43.6, -43.6), (0.0, 0.0)), axes=axes,
                   block_lines=lines,
                   note="a one-column (Nx = Ny = 1) time-dependent latitude-longitude "
                        "lattice, its block in the spacing of the "
                        "converted lattices (three 79-character lines closed by ' |', "
                        "no padding); its x range [-190:-190] lies outside the "
                        "latitude-longitude bounds and is neither scaled nor checked, so "
                        "no x or y coordinate is returned; a degenerate z range, so an "
                        "explicit z axis (z = 1000 (k-1) + 2000 (k-1)^2 m); the default "
                        "gravity law and a one-row table")


def base_lattice():
    pre = ["#provenance when=2025-06-25T17:00 f107=116.9", "#composition",
           "# z gamma R", " 0.0 1.4015 287.11"]
    return Lattice("base_lattice.neutral", preamble=pre, case="BASE", grid=-1,
                   t_h=(0.0, 1.0), dims=(2, 1, 3, 2),
                   ranges=((170.25, 170.75), (-43.6, -43.6), None),
                   axes={"z": [0.0, 5000.0, 15000.0]}, when="2025-06-25T00:00",
                   f107=116.9,
                   note="the valid base of the malformed lattice files")


# ----------------------------------------------------------------- malformed files

def edit_line(data, n, new):
    lines = data.split(b"\n")
    lines[n - 1] = new.encode("latin-1") if isinstance(new, str) else new
    return b"\n".join(lines)


def get_line(data, n):
    return data.split(b"\n")[n - 1].decode("latin-1")


def sub_line(data, n, old, new):
    s = get_line(data, n)
    assert old in s, (n, old, s)
    return edit_line(data, n, s.replace(old, new, 1))


def column_malformed(bc, br):
    c, r = bc.data(), br.data()
    out = []

    def add(name, data, rule, change, loc, base="base_column.neutral", extra=(),
            context=None):
        e = {"rule": rule, "base": base, "change": change, "location": loc,
             "contains": [name, loc, "rule " + rule] + list(extra)}
        if context:
            e["context"] = context
        out.append((name, data, e))

    add("bad_line1_word.neutral", edit_line(c, 1, "#neutral columns"), "line1",
        "line 1 reads '#neutral columns'", "line 1")
    add("bad_line1_empty.neutral", b"", "line1", "the file is empty", "line 1")
    add("bad_cr.neutral", edit_line(c, 3, get_line(c, 3) + "\r"), "cr",
        "a carriage return ends line 3 before its line feed", "line 3")
    add("bad_tab.neutral", sub_line(c, 11, " 12.75", "\t12.75"), "tab",
        "a tab separates two tokens of line 11", "line 11")
    add("bad_byte.neutral", sub_line(c, 11, " 12.75", "\x7f12.75"), "byte",
        "a byte 0x7F separates two tokens of line 11", "line 11")
    add("bad_length.neutral", edit_line(c, 10, " " * 600 + get_line(c, 10)), "length",
        "line 10 carries 600 leading blanks (over 512 bytes)", "line 10")
    add("bad_blank.neutral", c + b"\n", "blank",
        "an empty line follows the last row", "line 13")
    add("bad_eol.neutral", c[:-1], "eol", "the last line feed is missing", "line 12")
    add("bad_tag.neutral", sub_line(c, 2, "#provenance", "# provenance"), "tag",
        "line 2 opens '# provenance' (a blank after #)", "line 2")
    lines = c.split(b"\n")
    lines[1], lines[2] = lines[2], lines[1]
    add("bad_order.neutral", b"\n".join(lines), "order",
        "#gravity stands before #provenance", "line 3")
    add("bad_tag_args.neutral", edit_line(c, 4, "#composition 2"), "tag-args",
        "line 4 reads '#composition 2'", "line 4")
    add("bad_names.neutral", edit_line(c, 9, "# z u v t"), "names",
        "the names line of #static reads '# z u v t'", "line 9")
    add("bad_row.neutral", edit_line(r, 6, get_line(r, 6) + "\n -500.0 280.0 1.0 -2.0"),
        "row", "a row stands between the names line of #records and the first #t",
        "line 7", base="base_records.neutral")
    rl = r.split(b"\n")
    del rl[12]
    add("bad_rows.neutral", b"\n".join(rl), "rows",
        "record 2 holds one row", "line 11", base="base_records.neutral")
    s = get_line(c, 11)
    add("bad_tokens.neutral", edit_line(c, 11, s[:s.rindex(" ")]), "tokens",
        "line 11 lacks its last token", "line 11")
    add("bad_comma.neutral", sub_line(c, 11, "12.75", "12,75"), "comma",
        "the token 12.75 of line 11 reads 12,75", "line 11")
    add("bad_slash.neutral", sub_line(c, 11, " 4.0", " /"), "slash",
        "the token 4.0 of line 11 reads /", "line 11")
    add("bad_asterisk.neutral", sub_line(c, 11, "255.5", "1*255.5"), "asterisk",
        "the token 255.5 of line 11 reads 1*255.5", "line 11")
    add("bad_d_exponent.neutral", sub_line(c, 7, "295.5", "2.955D+02"), "d-exponent",
        "the token 295.5 of line 7 reads 2.955D+02", "line 7")
    add("bad_number.neutral", sub_line(c, 10, " 3.5", " 3.5x"), "number",
        "the token 3.5 of line 10 reads 3.5x", "line 10")
    add("bad_finite_nan.neutral", sub_line(c, 12, "-6.0", "NaN"), "finite",
        "the token -6.0 of line 12 reads NaN", "line 12")
    add("bad_finite_overflow.neutral", sub_line(c, 12, " 9.5", " 9.5e999"), "finite",
        "the token 9.5 of line 12 reads 9.5e999 (beyond binary64)", "line 12")
    add("bad_temperature.neutral", sub_line(c, 11, "255.5", "0.0"), "temperature",
        "the temperature of line 11 reads 0.0", "line 11")
    add("bad_gamma_negative.neutral", sub_line(c, 6, " 1.4 ", " -1.4 "), "gamma",
        "the gamma of line 6 reads -1.4", "line 6")
    add("bad_gamma_one.neutral", sub_line(c, 6, " 1.4 ", " 1.0 "), "gamma",
        "the gamma of line 6 reads 1.0", "line 6")
    add("bad_gas_constant.neutral", sub_line(c, 7, "295.5", "0.0"), "gas-constant",
        "the R of line 7 reads 0.0", "line 7")
    add("bad_increasing_static.neutral", sub_line(c, 11, " 40000.0", " -2000.0"),
        "increasing", "the z of line 11 repeats the z of line 10", "line 11")
    add("bad_increasing_composition.neutral", sub_line(c, 7, "120000.0", "-1600.0"),
        "increasing", "the z of line 7 lies below the z of line 6", "line 7")
    add("bad_times.neutral", edit_line(r, 11, "#t 0.0"), "times",
        "the second #t repeats the time of the first", "line 11",
        base="base_records.neutral")
    add("bad_count_fewer.neutral", edit_line(r, 5, "#records 3"), "count",
        "#records 3 over two #t blocks", "line 5", base="base_records.neutral")
    add("bad_count_more.neutral", edit_line(r, 5, "#records 1"), "count",
        "#records 1 over two #t blocks", "line 11", base="base_records.neutral")
    add("bad_layout_T_twice.neutral",
        c + text(["#records 1", "# z T", "#t 0.0", " -2000.0 290.0", " 125000.0 410.0"]),
        "layout", "a #records block of T follows a #static block of u, v and T",
        "line 14")
    rl = r.split(b"\n")
    rl[4:4] = [b"#static", b"# z u v", b" -500.0 1.0 -2.0", b" 101000.0 -4.5 7.75"]
    add("bad_layout_uv_twice.neutral", b"\n".join(rl), "layout",
        "a #static block of u and v precedes #records of T, u and v", "line 10",
        base="base_records.neutral")
    cl = c.split(b"\n")
    cl[8] = b"# z u v"
    for n in (9, 10, 11):
        cl[n] = cl[n][:cl[n].rindex(b" ")]
    add("bad_layout_T_absent.neutral", b"\n".join(cl), "layout",
        "the static block states z u v and no block states T", "line 12")
    rl = r.split(b"\n")
    rl[5] = b"# z T"
    for n in (7, 8, 9, 11, 12):
        rl[n] = b" ".join(rl[n].split(b" ")[:3])
    add("bad_layout_uv_absent.neutral", b"\n".join(rl), "layout",
        "the records state z T and no block states u and v", "line 13",
        base="base_records.neutral")
    cl = c.split(b"\n")
    del cl[3:7]
    add("bad_composition.neutral", b"\n".join(cl), "composition",
        "the #composition block is absent", "line 4")
    add("bad_provenance.neutral", sub_line(c, 2, "2024-03-09", "2024-3-09"),
        "provenance", "when= reads 2024-3-09T06:30", "line 2")
    add("bad_gravity.neutral", sub_line(c, 3, "g0=", "g="), "gravity",
        "#gravity states g=9.81", "line 3")
    add("bad_g0_reff_zero.neutral", sub_line(c, 3, "g0=9.81", "g0=0"), "g0-reff",
        "#gravity states g0=0 with reff=", "line 3")
    add("bad_g0_reff_missing.neutral", edit_line(c, 3, "#gravity g0=9.81"), "g0-reff",
        "#gravity states g0=9.81 without reff=", "line 3")
    add("bad_g0_range.neutral", sub_line(c, 3, "g0=9.81", "g0=0.5"), "g0-range",
        "#gravity states g0=0.5", "line 3")
    add("bad_reff_range.neutral", sub_line(c, 3, "reff=6371000.0", "reff=1000000.0"),
        "reff-range", "#gravity states reff=1000000.0 (the bound 1e6 is excluded)",
        "line 3")
    add("bad_top_face.neutral", sub_line(c, 12, "125000.0", "110000.0"), "top-face",
        "the last node of #static lies 10 km below the top face", "line 12",
        context={"faces_m": bc.faces})
    add("bad_faces.neutral", sub_line(r, 12, "-500.0", "500.0"), "faces",
        "the first node of record 2 lies 500 m above the bottom face", "line 11",
        base="base_records.neutral", context={"faces_m": br.faces})
    add("bad_coverage.neutral", sub_line(c, 7, "120000.0", "100000.0"), "coverage",
        "the varying composition table ends 20 km below the top face", "line 7",
        context={"faces_m": bc.faces})
    add("bad_gravity_value.neutral", sub_line(c, 3, "g0=9.81", "g0=NaN"), "finite",
        "#gravity states g0=NaN (a value takes the number classes)", "line 3")
    add("bad_provenance_value.neutral", sub_line(c, 2, "f107=101.5", "f107=101,5"),
        "comma", "#provenance states f107=101,5 (a value takes the number classes)",
        "line 2")
    add("bad_records_count_ten.neutral", edit_line(r, 5, "#records 1000000000"), "count",
        "#records 1000000000 (ten significant digits) over two #t blocks", "line 5",
        base="base_records.neutral")
    add("bad_composition_end.neutral", b"\n".join(c.split(b"\n")[:3]) + b"\n",
        "composition", "the text ends after #gravity, with no #composition", "line 3")
    add("bad_length_byte.neutral", edit_line(c, 10, get_line(c, 10) + " " * 520 + "\t"),
        "length", "line 10 carries 520 trailing blanks and then a tab (byte 545): the "
        "byte rules read the first 512 bytes", "line 10")
    add("bad_t_args_count.neutral", edit_line(edit_line(r, 5, "#records 1"), 11, "#t"),
        "tag-args", "#records 1, and the second #t (beyond the count) carries no time",
        "line 11", base="base_records.neutral")
    add("bad_g0_reff_token.neutral", edit_line(c, 3, "#gravity g0=0 reff=abc"),
        "g0-reff", "#gravity states g0=0 and a reff= token whose value is not a number",
        "line 3")
    add("bad_subnormal.neutral", sub_line(c, 11, "12.75", "1.0e-310"), "number",
        "the token 12.75 of line 11 reads 1.0e-310 (nonzero, below the smallest normal "
        "binary64)", "line 11")
    long_below = "2.2250738585072013830902327173324040642192159804623318305e-308"
    add("bad_subnormal_long.neutral", sub_line(c, 11, "12.75", long_below), "number",
        "the token 12.75 of line 11 reads a 56-digit token just below 2**-1022 (every "
        "digit decides it)", "line 11")
    add("bad_subnormal_exponent_long.neutral",
        sub_line(c, 11, "12.75", "1e-99999999999999999999999"), "number",
        "the token 12.75 of line 11 reads 1e-99999999999999999999999 (a 23-digit "
        "exponent; nonzero, below 2**-1022)", "line 11")
    add("bad_subnormal_exponent_m1000027.neutral", sub_line(c, 11, "12.75", "1e-1000027"),
        "number", "the token 12.75 of line 11 reads 1e-1000027 (nonzero, below "
        "2**-1022)", "line 11")
    add("bad_finite_exponent_long.neutral",
        sub_line(c, 12, " 9.5", " 1e99999999999999999999999"), "finite",
        "the token 9.5 of line 12 reads 1e99999999999999999999999 (a 23-digit exponent; "
        "beyond binary64)", "line 12")
    add("bad_finite_exponent_p1000000.neutral", sub_line(c, 12, " 9.5", " 1e1000000"),
        "finite", "the token 9.5 of line 12 reads 1e1000000 (beyond binary64)", "line 12")
    add("bad_gravity_exponent_long.neutral", edit_line(c, 3, "#gravity g0=1e-9999999999"),
        "number", "#gravity states g0=1e-9999999999 (nonzero, below 2**-1022: a number "
        "stop, never the zero law)", "line 3")
    return out


def lattice_malformed(bl):
    head, blk, lines, hdr = bl.parts()
    body = bl.body()
    whole = head + blk + body
    out = []

    def add(name, data, rule, change, loc, extra=()):
        e = {"rule": rule, "base": "base_lattice.neutral", "change": change,
             "location": loc, "contains": [name, loc, "rule " + rule] + list(extra)}
        out.append((name, data, e))

    def with_block(old, new):
        b = blk.replace(old.encode(), new.encode(), 1)
        assert b != blk and len(b) == 240
        return head + b + body

    def with_hdr(h, pre):
        return ("#neutral lattice hdr=%08d\n" % h).encode() + pre

    def with_block_lines(old, new):
        b = blk.rstrip(b" ").replace(old.encode(), new.encode(), 1)
        assert b.endswith(b"\n") and len(b) <= 240
        return head + b + b" " * (240 - len(b)) + body

    pre = head[30:]
    add("bad_lattice_line1.neutral",
        b"#neutral lattice hdr=%07d\n" % hdr + pre + blk + body, "line1",
        "line 1 states hdr= in seven digits", "line 1")
    add("bad_lattice_hdr_plus.neutral", with_hdr(hdr + 1, pre) + blk + body, "hdr",
        "hdr= states one byte more than the header holds", "line 1")
    add("bad_lattice_hdr_minus.neutral", with_hdr(hdr - 1, pre) + blk + body, "hdr",
        "hdr= states one byte less than the header holds", "line 1")
    add("bad_lattice_cr.neutral", head.replace(b"\n 0.0 1.4015", b"\n\r0.0 1.4015")
        + blk + body, "cr", "a carriage return opens line 5 (the composition row)",
        "line 5")
    extra = text(["#static", "# z u v", " 0.0 1.0 2.0", " 1.0 1.0 2.0"])
    add("bad_lattice_tag.neutral", with_hdr(hdr + len(extra), pre + extra) + blk + body,
        "tag", "a #static block stands in the preamble (hdr restated)", "line 6")
    nl = blk.index(b"\n", blk.index(b"\n") + 1)
    add("bad_lattice_block.neutral", head + blk[:nl] + b" " + blk[nl + 1:] + body,
        "block", "the line feed that ends the block's line 2 is a blank", "line 6")
    add("bad_lattice_block_number.neutral", with_block("Nzwind=3", "Nzwind=-"),
        "block-number", "the block states Nzwind=-", "line 7")
    add("bad_lattice_dims.neutral", with_block("Nzwind=3", "Nzwind=1"), "dims",
        "the block states Nzwind=1", "line 7")
    add("bad_lattice_time_range.neutral", with_block("   1.00]", "   0.00]"),
        "time-range", "the block states Time[0.00:0.00] over two frames", "line 6")
    add("bad_lattice_grid.neutral", with_block("i_grid = -1  ", "i_grid = 0   "), "grid",
        "the block states i_grid = 0", "line 6")
    add("bad_lattice_pressure_flag.neutral",
        with_block("i_pressure = 1   ", "i_pressure = 0   "), "pressure-flag",
        "the block states i_pressure = 0", "line 6",
        extra=("the pressure flag is not 1",))
    add("bad_lattice_latlon.neutral", with_block("[ 170.25:", "[-190.25:"), "latlon",
        "the block states x_range[-190.25: 170.75] on a latitude-longitude lattice",
        "line 8")
    n = len(whole)
    add("bad_lattice_size_short.neutral", whole[:-1], "size",
        "the last byte of the body is missing", "bytes %d found, %d expected" % (n - 1, n))
    add("bad_lattice_size_long.neutral", whole + b"\n", "size",
        "one byte (a line feed) follows the body",
        "bytes %d found, %d expected" % (n + 1, n))
    zax = struct.pack("<3f", 0.0, 5000.0, 5000.0)
    add("bad_lattice_increasing.neutral", head + blk + zax + body[12:], "increasing",
        "the explicit z axis repeats 5000 m at node 3", "z axis")
    # the axis branch of the byte-order rule: the explicit z axis 0, 5000, 10000 m
    # written in the other byte order is not increasing as stored, and is when swapped
    zsw = b"".join(struct.pack("<f", z)[::-1] for z in (0.0, 5000.0, 10000.0))
    add("bad_lattice_axis_byte_order.neutral", head + blk + zsw + body[12:], "byte-order",
        "the explicit z axis 0, 5000, 10000 m is written in the other byte order",
        "z axis")
    sw = b"".join(body[m:m + 4][::-1] for m in range(0, len(body), 4))
    add("bad_lattice_byte_order.neutral", head + blk + sw, "byte-order",
        "every float of the axes and the body is written in the other byte order",
        "frame 1")
    nx, ny, nz, nt = bl.dims
    nv = len(bl.vars)

    def at(n, v, i, j, k):
        off = 12 + 4 * (((n - 1) * nv + bl.vars.index(v)) * nx * ny * nz
                        + (k - 1) * nx * ny + (j - 1) * nx + (i - 1))
        return off

    def poke(n, v, i, j, k, x):
        b = bytearray(body)
        o = at(n, v, i, j, k)
        b[o:o + 4] = struct.pack("<f", x)
        return head + blk + bytes(b)
    add("bad_lattice_finite.neutral", poke(2, "V", 1, 1, 2, float("nan")), "finite",
        "V at (n,i,j,k) = (2,1,1,2) is NaN", "frame 2 V node (1,1,2)")
    add("bad_lattice_temperature.neutral", poke(1, "T", 2, 1, 2, 0.5), "temperature",
        "T at (n,i,j,k) = (1,2,1,2) is 0.5 K", "frame 1 T node (2,1,2)")
    add("bad_lattice_pressure.neutral", poke(2, "p", 1, 1, 3, -5.0), "pressure",
        "p at (n,i,j,k) = (2,1,1,3) is -5 Pa", "frame 2 p node (1,1,3)")

    # the byte-order test precedes the frame's value rules: U at (1,1,1,2) stored as the
    # binary32 0x42C080FF (96.25...), whose bytes in the other order read as a NaN
    b = bytearray(body)
    o = at(1, "U", 1, 1, 2)
    b[o:o + 4] = struct.pack("<I", 0x42C080FF)
    sw = b"".join(bytes(b[m:m + 4])[::-1] for m in range(0, len(b), 4))
    u = struct.unpack("<f", sw[o:o + 4])[0]
    assert u != u, u
    add("bad_lattice_byte_order_u.neutral", head + blk + sw, "byte-order",
        "every float of the axes and the body is written in the other byte order, U at "
        "(n,i,j,k) = (1,1,1,2) being the binary32 0x42C080FF, whose stored bytes read "
        "little-endian are a NaN", "frame 1")
    b = bytearray(blk)
    assert b[-3:] == b"   "
    b[-3] = 9
    add("bad_lattice_block_padding.neutral", head + bytes(b) + body, "tab",
        "a tab stands in the blank padding of the 240-byte block (its third line)",
        "line 8")
    add("bad_lattice_block_two.neutral",
        with_block("i_grid = -1  i_pressure = 1   ", "i_grid = 5   i_pressure = 2   "),
        "pressure-flag", "the block states i_grid = 5 and i_pressure = 2 (the pressure "
        "flag is read and checked before grid)", "line 6",
        extra=("the pressure flag is not 1",))
    add("bad_lattice_dims_big.neutral",
        with_block_lines("Nxwind=2 ", "Nxwind=2147483648 "), "dims",
        "the block states Nxwind=2147483648 (2**31, above 2**31-1)", "line 7")
    add("bad_lattice_dims_run.neutral", with_block_lines("Nxwind=2 ", "Nxwind=2.0 "),
        "dims", "the block states Nxwind=2.0 (a count is a run of digits only)", "line 7")
    p2 = pre.split(b"#composition")[0] + b"#composition\n"
    add("bad_lattice_names_end.neutral", with_hdr(30 + len(p2) + 240, p2) + blk + body,
        "names", "the preamble ends with #composition and no names line (hdr restated)",
        "line 3")
    return out


NOT_IN_CORPUS = [
    ("absent", "no file: background.neutral is not staged; read by a run without it"),
    ("reach", "depends on the mesh's horizontal edges and the file's end node "
              "intervals; read by a refusal row"),
    ("z0-rows", "depends on the deck's z0 and the mesh rows"),
    ("z0-lattice", "depends on the deck's z0"),
    ("delivered", "depends on the interpolation to the mesh"),
    ("zero-law-ionosphere", "a deck rule (i_ionosphere) on the file's gravity law"),
    ("ramp-records", "a deck rule (i_damp_wind) on the file's layout"),
    ("records-envelope", "a deck and mesh rule on the records layout"),
    ("lattice-wave-source", "a deck rule (i_wave_source, i_restart) on the lattice form"),
    ("isothermal-bc", "a deck rule (the isothermal boundary keys) on a time-dependent "
                      "lattice"),
    ("restart-stamp", "a rule on a restart against another background.neutral"),
]


def build(out):
    files = {}
    known = {}
    cols = [col_k1(), col_k2(), col_k3(), col_k4(), base_column(), base_records(),
            col_k5(), col_k6()]
    lats = [lat_l1(), lat_l2(), lat_l3(), lat_l4(), lat_l5(), base_lattice()]
    for f in cols + lats:
        files[f.name] = f.data()
        known[f.name] = f.expected()
    malformed = {}
    for name, data, e in column_malformed(cols[4], cols[5]) + lattice_malformed(lats[-1]):
        assert name not in files and data not in files.values(), name
        files[name] = data
        malformed[name] = e
    exp = {
        "specification": SPEC,
        "generator": "skill/stages/assimilation/tests/fixtures/neutral/build_corpus.py",
        "numbers": "every value is the shortest decimal string that reads back to its "
                   "binary64 (Python repr); it names that binary64 exactly",
        "composition_at_note": "composition_at: gamma and R at heights z around and "
                               "between the table nodes; a one-row table returns its "
                               "row, a table of two or more rows the binary64 values "
                               "of spline_subs.f spline() (both end flags 0) and "
                               "splint() as atmos_master.f am_gas() calls them, from "
                               "build_corpus.py's own transcription of the Fortran "
                               "source",
        "contains_note": "contains[0] of a malformed entry is the path the reader was "
                         "given; a test that stages the file as background.neutral "
                         "substitutes that name",
        "known": known,
        "malformed": malformed,
        "not_in_corpus": [{"rule": r, "reason": why} for r, why in NOT_IN_CORPUS],
    }
    os.makedirs(out, exist_ok=True)
    for name, data in sorted(files.items()):
        with open(os.path.join(out, name), "wb") as f:
            f.write(data)
    with open(os.path.join(out, "expected.json"), "w", encoding="ascii") as f:
        json.dump(exp, f, indent=1, sort_keys=True)
        f.write("\n")
    return sorted(files) + ["expected.json"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=HERE, help="the directory to write (default: %(default)s)")
    a = ap.parse_args()
    names = build(a.out)
    print("build_corpus: %d files in %s" % (len(names), a.out))


if __name__ == "__main__":
    main()
