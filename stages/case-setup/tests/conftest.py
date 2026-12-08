"""pytest fixtures/config for the case-setup deck-validation tests.

Adds ../scripts to sys.path so the tests import validate_deck / schema_io /
gen_deck directly, and skill/warmx/scripts so they find a solver source by its
base name through src_tree (never by joining src/ with a name); and locates the
shipped example decks used by the regression gate. No fixture data is
committed: the example-deck tests SKIP (module-level) when the example tree is
absent, so the suite still runs green on a machine that only carries the
scripts.  A test that reads a solver source skips only when no source tree
exists at all (src_tree.present() is False); a tree without the file fails.

Run one file from the repository root (the interpreter is the site file's
WARMX_PYTHON):
    bash skill/stages/develop/scripts/checks.sh file skill/stages/case-setup/tests/<file>
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
WARMX_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", "..", "warmx",
                                              "scripts"))
if WARMX_SCRIPTS not in sys.path:
    sys.path.append(WARMX_SCRIPTS)

# The shipped, run-verified example decks (input-only; never modified here).
EXAMPLES = os.path.normpath(os.path.join(HERE, "..", "..", "..", "examples"))


# Directory names the example walk never descends into.
_SKIP_DIRS = ("__pycache__",)


def _mesh_for(deck):
    """The grid.inp a deck is validated against: its own directory first,
    then the nearest ANCESTOR that carries one, bounded at examples/. A
    multi-case example keeps one shared mesh deck at the group root, any number
    of levels up (NZ2D/W3_1536/<variant>/<direction>/warmx.inp is two levels down,
    NZ2D/<window>/<direction>/<posture>/warmx.inp three). Mirrors
    gen_deck._sibling_mesh."""
    d = os.path.dirname(os.path.abspath(deck))
    root = os.path.abspath(EXAMPLES)
    while True:
        cand = os.path.join(d, "grid.inp")
        if os.path.isfile(cand):
            return cand
        if d == root:
            return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def example_decks():
    """[(name, warmx.inp, grid.inp-or-None), ...] for every shipped example.

    Walks examples/ to ANY depth: a directory that holds a warmx*.inp is a case
    and is not descended into further; every other directory is descended. The
    depth is a property of the example group, not of the gate -- a two-level
    scan left the deeper cases of a nested group (NZ2D/W3_1536/<variant>/<direction>,
    NZ2D/<window>/<direction>/<posture>) outside the regression gate exactly as
    the one-level scan of issue #212 did before it.
    """
    out = []
    if not os.path.isdir(EXAMPLES):
        return out
    return _walk_examples("", EXAMPLES)


def _walk_examples(name, d):
    """Cases at or below directory `d`, labelled by their path below examples/."""
    here = _decks_in(name, d) if name else []
    if here:
        return here
    out = []
    for sub in sorted(os.listdir(d)):
        if sub.startswith(".") or sub in _SKIP_DIRS:
            continue
        full = os.path.join(d, sub)
        if not os.path.isdir(full):
            continue
        out.extend(_walk_examples("%s/%s" % (name, sub) if name else sub, full))
    return out


def _decks_in(name, d):
    """Every shipped deck of one example directory: warmx.inp under the
    example's own name, and a sibling variant (IonoTID's warmx_2w.inp, the
    two-way leg of the same case) under '<name>/<stem>'."""
    if not os.path.isdir(d):
        return []
    out = []
    for fn in sorted(os.listdir(d)):
        if not (fn.startswith("warmx") and fn.endswith(".inp")):
            continue
        deck = os.path.join(d, fn)
        label = name if fn == "warmx.inp" else "%s/%s" % (name, fn[:-4])
        out.append((label, deck, _mesh_for(deck)))
    return out


def example_specs():
    """[(name, case-spec.json), ...] for every shipped case spec, at any depth."""
    out = []
    if not os.path.isdir(EXAMPLES):
        return out
    for name, deck, _mesh in example_decks():
        spec = os.path.join(os.path.dirname(deck), "case-spec.json")
        if os.path.isfile(spec):
            out.append((name, spec))
    return out


# --------------------------------------------------------------------------
# A planted background.neutral (the rules keyed on the staged file).
# --------------------------------------------------------------------------
_ASSIM = os.path.normpath(os.path.join(HERE, "..", "..", "assimilation", "scripts"))
_GRAVITY = {"default": None, "stated": {"g0": 9.81, "reff": 1.0e22},
            "zero": {"g0": 0}}


def plant_neutral(directory, form="column", law="default", records=None,
                  comp_rows=1, nt=1, i_grid=-1, nx=1, name="background.neutral"):
    """Write a small background.neutral into `directory` through the one
    Python writer (assimilation/scripts/wind_file.py) and return its path.

    `form` 'column' or 'lattice'; `law` 'default', 'stated' or 'zero' (the
    #gravity line); `records` None (a static column), 'T' (static u, v with
    T records) or 'Tuv' (T, u and v records), two records each; `comp_rows`
    the rows of the #composition table; on a lattice `nt` frames of the four
    blocks U, V, T and p, `i_grid` its grid code and `nx` its x nodes (one
    y node); `name` the file's name in `directory`."""
    if _ASSIM not in sys.path:
        sys.path.append(_ASSIM)
    import numpy as np
    import wind_file
    comp = [(0.0, 1.4, 287.0)] if comp_rows == 1 else [
        (0.0, 1.4, 287.0), (500000.0, 1.6, 400.0)][:comp_rows]
    grav = _GRAVITY[law]
    path = os.path.join(str(directory), name)
    z = [-1000.0, 0.0, 100000.0, 600000.0]
    if form == "column":
        T = [290.0, 288.0, 200.0, 900.0]
        static = recs = None
        if records is None:
            static = (("z", "u", "v", "T"),
                      [(zz, 5.0, 0.0, t) for zz, t in zip(z, T)])
        elif records == "T":
            static = (("z", "u", "v"), [(zz, 5.0, 0.0) for zz in z])
            recs = (("z", "T"), [(tt, [(zz, t + tt / 3600.0)
                                       for zz, t in zip(z, T)])
                                 for tt in (0.0, 3600.0)])
        else:
            recs = (("z", "T", "u", "v"),
                    [(tt, [(zz, t, 5.0 + tt / 3600.0, 0.0)
                           for zz, t in zip(z, T)]) for tt in (0.0, 3600.0)])
        wind_file.write_column(path, comp, static=static, records=recs,
                               gravity=grav)
        return path
    nz = 4
    blk = wind_file.lattice_block("PLANT", i_grid,
                                  (0.0, float(max(nt - 1, 0))), (nx, 1, nz, nt),
                                  ((170.1, 170.1 + 0.1 * (nx - 1)), (-43.6, -43.6),
                                   (0.0, 3.0)))
    head = wind_file.lattice_text(blk, comp, gravity=grav)
    frames = np.zeros((nt, 4, nz, 1, nx))
    for k in range(nz):
        frames[:, :, k, 0, :] = np.array(
            [10.0, -1.0, 250.0 + 10.0 * k, 1.0e5 / (k + 1)])[:, None]
    wind_file.write_lattice(path, head, [], frames)
    return path
