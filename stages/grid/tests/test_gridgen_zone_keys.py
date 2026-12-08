"""grid_generation and check_grid_inp.py read the zone keys of grid.inp alike, and a key stated
at the value the program takes without it means what its absence means.

Recurring task served: any edit of the zone rules of grid_cartesian.f (gcrt_build()'s
zone_count and multizone_count blocks, gcrt_d0(), gcrt_zones(), the stretched-zone rules of
outline_s()) or of their mirror in skill/stages/grid/scripts/check_grid_inp.py.  A fixed
matrix of one-axis box decks, one to five zones of x on 0 .. 12 km, each direction key
i_sdx<k>, spacing key dx<k> and transition key x_trans<k> absent, stated, or stated at its
default, a count given or not and dx0 stated or not, drawn from a seeded generator, runs
through the program compiled from the live source (gridgen_case.program) and the checker:

  * the checker refuses a deck exactly when the program does, except for the refusals its
    docstring lists as not mirrored (a stretched zone that no whole count grows or shrinks
    from its spacing within sf<a>_max, and a rule on a zone whose end spacing the solve of
    the zone before it sets), named here by the program's words;
  * a direction key stated at the value the program takes without it (from the zone's two
    stated end spacings, else the 3- and 5-zone default -1, 0, 1, 0, 1, else 0 for dx0 on
    one zone) gives the outcome of the deck without the line: the same grid.dat, or the
    same refusal; and a transition stated at the sentinel -9999.0 after the given ones
    gives the outcome of the deck without it, the required check included.

The full matrix of the landing (2520 decks, both postures, against the earlier builds) is a
reproduction input of issue #1081, not a test.  Without a Fortran compiler the module skips,
naming the reason; under checks.sh on a site whose file names WARMX_MODULES it fails instead
(gridgen_case.program()).
"""
import hashlib
import importlib.util
import os
import random

import pytest

import gridgen_case as gc

CHECKER = os.path.join(gc.SCRIPTS, "check_grid_inp.py")
BASE = ("Ny 1\ny0 -500.0\ny1 500.0\nNz 4\nz0 0.0\nz1 4000.0\nx0 0.0\nx1 12000.0\n")
TRANS = {1: [], 2: [4000.0], 3: [3000.0, 9000.0], 4: [3000.0, 6000.0, 9000.0],
         5: [2000.0, 5000.0, 7000.0, 10000.0]}
SD_DEFAULT = {1: -1, 2: 0, 3: 1, 4: 0, 5: 1}
#: the program's words of the refusals the checker does not mirror
UNMIRRORED = ("cannot grow from its spacing", "cannot shrink from its spacing")
PER_LAYOUT = 40


@pytest.fixture(scope="module")
def prog(tmp_path_factory):
    return gc.program(tmp_path_factory)


@pytest.fixture(scope="module")
def checker():
    spec = importlib.util.spec_from_file_location("cgi_zone_keys", CHECKER)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _pick(rng, table):
    r, acc = rng.random(), 0.0
    for v, p in table:
        acc += p
        if r < acc:
            return v
    return table[-1][0]


def _deck(rng, n):
    """One deck of n zones as an ordered {key: value text}."""
    keys = {"x_trans%d" % i: "%.1f" % v for i, v in enumerate(TRANS[n], 1)}
    m = rng.random()
    if n > 1 and m < 0.1:
        keys["x_trans%d" % (n - 1)] = "-9999.0"         # the last one at the sentinel
    elif n <= 4 and m < 0.2:
        keys["x_trans%d" % n] = "-9999.0"               # the next one at the sentinel
    elif n <= 3 and m < 0.3:
        keys["x_trans%d" % (n + 1)] = "11000.0"         # one after an absent one
    count = rng.random() < 0.2
    if count:
        keys["Nx"] = "48"
        if n > 1:
            keys["i_type_x"] = "1"
    d0 = _pick(rng, [(None, 0.6), ("250.0", 0.28), ("400.0", 0.12)])
    if d0:
        keys["dx0"] = d0
    for k in range(1, n + 2):
        v = _pick(rng, [(None, 0.5), ("250.0", 0.2), ("400.0", 0.2), ("0.0", 0.1)])
        if v:
            keys["dx%d" % k] = v
    for k in range(1, n + 1):
        v = _pick(rng, [(None, 0.5), (-1, 0.1), (0, 0.15), (1, 0.1), (-9, 0.05),
                        ("default", 0.1)])
        if v == "default":
            v = SD_DEFAULT[k] if n in (3, 5) else None
        if v is not None:
            keys["i_sdx%d" % k] = str(v)
    if not count and rng.random() < 0.15:
        keys["i_fac_x"] = "4"
    return keys


def _zones(keys):
    n = 1
    while n <= 4 and keys.get("x_trans%d" % n, "-9999.0") != "-9999.0":
        n += 1
    return n


def _assumed(keys, n, k):
    """The direction of zone k the program takes when i_sdx<k> is absent, or None."""
    a, b = keys.get("dx%d" % k), keys.get("dx%d" % (k + 1))
    if a is not None and b is not None:
        diff = float(b) - float(a)
        return -1 if diff < 0 else (0 if diff == 0 else 1)
    if n in (3, 5):
        return SD_DEFAULT[k]
    if n == 1 and "dx0" in keys:
        return 0
    return None


def _matrix():
    """[(id, keys, twin of)]: the decks and their stated-default twins."""
    rng = random.Random(20261130)
    rows = []
    for n in range(1, 6):
        for j in range(PER_LAYOUT):
            keys = _deck(rng, n)
            did = "n%d_%02d" % (n, j)
            rows.append((did, keys, None))
            ne = _zones(keys)
            for k in range(1, ne + 1):
                v = None if "i_sdx%d" % k in keys else _assumed(keys, ne, k)
                if v is not None:
                    rows.append(("%s_sd%d" % (did, k), dict(keys, **{"i_sdx%d" % k: str(v)}),
                                 did))
                    break
            last = "x_trans%d" % n
            if n <= 4 and keys.get(last) == "-9999.0" and _zones(keys) == n:
                rows.append(("%s_tr" % did, {a: b for a, b in keys.items() if a != last},
                             did))
    return rows


def _outcome(r):
    """(exit status, md5 of grid.dat, the refusal line)."""
    g = os.path.join(r.dir, "grid.dat")
    md5 = hashlib.md5(open(g, "rb").read()).hexdigest() if os.path.exists(g) else None
    line = next((" ".join(ln.split()) for ln in r.out.splitlines()
                 if ln.strip()[:5].upper() == "ERROR" or ln.strip().startswith("Error")),
                None)
    return r.rc, md5, line


def test_the_zone_key_matrix(prog, checker, tmp_path):
    out = {}
    disagree, twins_differ = [], []
    for did, keys, parent in _matrix():
        text = BASE + "".join("%s %s\n" % kv for kv in keys.items())
        r = gc.run(prog, tmp_path / did, text)
        assert r.rc in (0, 1), (did, r.out[-2000:])
        out[did] = _outcome(r)
        errors, _w, _i, _p = checker.check(os.path.join(r.dir, "grid.inp"))
        refused = r.rc != 0
        if refused != bool(errors) and not (
                refused and any(u in (out[did][2] or "") for u in UNMIRRORED)):
            disagree.append((did, out[did], errors[:1]))
        if parent is not None and out[did] != out[parent]:
            twins_differ.append((did, out[did], out[parent]))
    assert not disagree, disagree[:5]
    assert not twins_differ, twins_differ[:5]


@pytest.mark.parametrize("trans", ["", "x_trans1 -9999.0\n",
                                   "x_trans1 -9999.0\nx_trans2 -9999.0\n"],
                         ids=["absent", "first-at-sentinel", "both-at-sentinel"])
def test_a_transition_at_the_sentinel_is_missing_where_required(prog, checker,
                                                                tmp_path, trans):
    """One zone of 30 cells of 200 m on 12 km covers part of the axis, so the program
    requires x_trans1 and x_trans2 (gcrt_d0()); a transition stated at -9999.0 is
    absent for that check as for every other, so the three decks get one refusal,
    the first required key in table order, and the checker refuses each."""
    text = BASE + "Nx 30\ndx0 200.0\n" + trans
    r = gc.run(prog, tmp_path / "run", text)
    assert r.rc == 1 and _outcome(r)[2] == "Error: Required input x_trans1 is missing", \
        r.out[-2000:]
    errors, _w, _i, _p = checker.check(os.path.join(r.dir, "grid.inp"))
    assert any("requires both x_trans1 and x_trans2" in e for e in errors), errors
