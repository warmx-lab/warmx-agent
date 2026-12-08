#!/usr/bin/env python3
"""launch_check.py - does a LAUNCHED rank count fit the deck's decomposition?

The run manifest states the allocation (resources.nodes x
resources.ntasks_per_node) and, separately, the rank count handed to the
launcher (resources.ranks, issue #350).  Only the second one has to satisfy the
solver's decomposition rule, and that rule is a property of the DECK, not of the
allocation -- which is why gen_batch.sh consults this module instead of
comparing the two resource keys with each other.

SCOPE.  This module answers ONE question: does the launched rank count FIT the
deck's decomposition -- the regime, the pencil product, the rank-count-dependent
ion y-row floor, and whether the resulting split is even?  Whether the DECK
itself is legal is a separate verdict and stays with case-setup's
validate_deck.py.  The two are disjoint by construction: the layout is a
function of the launched rank count, which no deck check sees.

The rule (set_pencil_dims.f set_pencil_dims(), set_range.f set_range(),
set_proc_ranges.f range(), check_inputs.f):

  * WARM-X never decomposes x.  Ranks form a y-z pencil grid,
    n_pencil_y x n_pencil_z = ranks, with myid = iz*n_pencil_y + iy.
  * i_decomp 1 is the z slab: n_pencil_y = 1 and n_pencil_z = ranks whatever the
    deck states.  i_decomp (default 2) is reverted to 1 for Ny = 1 and for the
    patch forest (i_amr >= 1).
  * The patch forest at Ny > 1 is decomposed in y by its y blocks (issue
    #640): a stated n_pencil_y > 1 is the block count under the forest's
    i_decomp 1, never selected, dividing Ny with at least two planes per block, and the
    ranks form n_pencil_y blocks of ranks/n_pencil_y z-slab ranks
    (forest_blocks() below).
  * At i_decomp 2 a pinned n_pencil_y (or n_pencil_z) fixes the factorization;
    with neither pinned the solver SELECTS one by a ghost-count metric that only
    PENALIZES an uneven split, so the selected pair can be uneven even when
    clean pairs exist.  select_pencils() below reproduces that argmin, and the
    pair this module judges is the SELECTED one, not the set of clean
    candidates.
  * A ZONED deck (a nonzero k_interface), and any ionosphere deck arming the
    ion-band cost-model partitioner (i_pencil_ion 1), gets NON-UNIFORM z
    pencils: at i_pencil_ion 1 from the exact ion-band partitioner, at
    i_pencil_ion 0 on a zoned deck from the per-zone greedy split (one
    pencil per zone, each further rank to the zone with the most cells per
    pencil, each zone's levels split by range()).  The Nz divisibility rule
    does not hold there; what is judged is whether the solver places the
    count at all, by the grid stage's mirror of both placements
    (stages/grid/scripts/check_decomp.py: zoned_factorizations() and
    zpart_feasible(), the one Python statement of them).  A zoned deck needs
    at least one rank per zone (check_inputs.f, num_procs >= zones); beyond
    that the zoned branch of set_pencil_dims.f accepts a factorization
    n_pencil_y x n_pencil_z (n_pencil_y = 1 at Ny = 1, a stated count
    matching, n_pencil_y dividing every zone's y count) whose z pencils the
    regime places -- the exact partitioner within min(n_pencil_zmin, zone
    levels) levels a pencil, a pencil in one zone, and f_pencil_ncap times
    the balanced cell count (so a deep fine zone needs enough ranks: the
    W3-1536 zoned deck is refused at 4 ranks), the greedy split with one
    to one-per-level pencils a zone -- and a count no factorization takes
    is refused, as is a stated count leaving fewer z pencils than zones.
    On an unzoned deck at i_pencil_ion 1 the factorization is the slab's or
    the pencil grid's below and the exact partition must place its z
    pencils.  The partitioner's admissibility needs neither the band weight
    nor the band's first level (zpart_feasible() states why), so it is
    decided from the deck alone; its cuts, and the solver's choice among
    several accepted factorizations at Ny > 1, depend on them and are not
    decided here (the note says so; check_decomp.py zones previews them and
    the run's layout echo states them).  Where an input the verdict needs
    is not in the deck (Nx on a zoned deck at i_pencil_ion 1, a bound that
    does not parse) the note says NOT DECIDED and names it.

ONE AUTHORITY.  This module is the decomposition rule of the skill tree: the
intake gate (warmx/scripts/spec_check.py, through values_of() and
check_values() on the spec's resolved image) and the post-run reading
(check-run/scripts/check_outputs.py, through layout_class() and check()) defer
to it, so a rank count is judged by one statement before the launch, at it and
after it.  What is REQUIRED is what the solver stops on (REFUSE); an uneven
split is ADVISED against (WARN), never required.

TWO NEGATIVE VERDICTS, because the solver itself draws that line: a layout the
solver STOPS on is refused, while a layout it runs with an uneven split --
range() in set_proc_ranges.f distributes the remainder one plane per rank --
is a performance property, so it warns and the batch script is still written.
On the patch forest the slab rule binds the base slab alone (the host of the
ion module's slab part); the leaves keep their own partition.

Usage:
    launch_check.py <run_dir> <deck> <ranks>

<deck> is the manifest's inputs.warmx_inp, resolved under <run_dir> when it is
relative (empty means warmx.inp).  Exit status:

    0   admissible (or could not be checked: the note then says so, and a
        decision not taken reads NOT DECIDED with the input it lacked); the
        lines on stdout are '#'-prefixed and are emitted into the generated
        batch script.
    3   REFUSED: the solver stops on this count -- nyp/nzp < 1 in set_range.f,
        a pinned pair whose product is not the rank count, fewer ranks than
        zones, a count the zoned split or the exact ion-band partitioner
        places no layout for (set_pencil_dims.f), the ion y-row floor or the
        i_slc_dev y rule of check_inputs.f.  The single line on stdout is the
        reason.
    4   WARNING: the run proceeds, but the split is uneven and load-imbalances
        silently.  The single line on stdout is the reason; gen_batch.sh emits
        it as a '# WARNING:' comment and still writes the script, and
        preflight.sh prints it as a warning.
    2   usage error.

Standard library only (with the grid stage's check_decomp.py and the
case-setup schema reader it imports, both standard library); the deck is read
with the one parser in the tree (recommend_ranks.parse_inp / get_int /
get_float, which carry the param_reader magnitude grammar).
"""
import collections
import os
import sys
import textwrap
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from recommend_ranks import (divisors, get_float, get_int,  # noqa: E402
                             parse_inp)

# The partition mirror of the grid stage (check_decomp.py: the solver's
# exact ion-band partitioner and per-zone greedy split, term for term), the
# one Python statement of the z placement; it imports the case-setup schema
# reader for the compiled defaults of f_pencil_ncap and n_pencil_zmin.
_GRID_SCRIPTS = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "grid",
    "scripts"))
if _GRID_SCRIPTS not in sys.path:
    sys.path.append(_GRID_SCRIPTS)
try:
    import check_decomp as _CD   # noqa: E402
except Exception:                # pragma: no cover - a tree without it
    _CD = None

REFUSE = 3
WARN = 4

Verdict = collections.namedtuple("Verdict", "status text")


def note(fmt, *a):
    """One statement, wrapped into the comment lines of a batch script."""
    return textwrap.wrap(fmt % a if a else fmt, width=76,
                         initial_indent="#   ", subsequent_indent="#   ",
                         break_on_hyphens=False, break_long_words=False)


def refuse(fmt, *a):
    """A layout the solver stops on: no lines, a REFUSE verdict."""
    return [], Verdict(REFUSE, fmt % a if a else fmt)


def warn(fmt, *a):
    """A layout the solver runs unevenly: no lines, a WARN verdict."""
    return [], Verdict(WARN, fmt % a if a else fmt)


def div_list(n):
    return " ".join(str(d) for d in divisors(n))


def factorizations(ranks, ny, nz):
    """The (n_pencil_y, n_pencil_z) splits of `ranks` that divide both counts."""
    return [(p, ranks // p) for p in divisors(ranks)
            if ny % p == 0 and nz % (ranks // p) == 0]


def select_pencils(ranks, ny, nz):
    """The (n_pencil_y, n_pencil_z) the solver SELECTS with neither pinned.

    The strict argmin, over the divisors of `ranks` in ascending order, of
    ghost = (Ny*n_pz + Nz*n_py)*fac_y*fac_z with fac = 1 + n_p/N on an
    indivisible count (set_pencil_dims.f set_pencil_dims(), the i_decomp 2
    branch with neither count found): the metric PENALIZES an uneven split, it
    does not exclude it, so this pair is not in general one of
    factorizations().  Ascending divisor order with a strict comparison
    reproduces the Fortran tie-break (the smallest n_pencil_y wins), and
    Fraction keeps the arithmetic exact, so this argmin cannot disagree with
    the Fortran's at a near-tie.  (The Fortran seeds its minimum at 1.0e+10;
    a deck every candidate of which scores above that -- it takes Ny*Nz of
    order 1e10 -- is outside this model.)
    """
    best = None
    for py in divisors(ranks):
        pz = ranks // py
        fy = 1 if ny % py == 0 else Fraction(ny + py, ny)
        fz = 1 if nz % pz == 0 else Fraction(nz + pz, nz)
        ghost = (ny * pz + nz * py) * fy * fz
        if best is None or ghost < best[0]:
            best = (ghost, py, pz)
    return best[1], best[2]


def pin_hint(ranks, ny, nz, iono, slc):
    """How to pin a clean layout, for the message of an uneven selection.

    Pinning n_pencil_y is what changes the solver's choice, so the message
    names a clean pair -- filtered by the rules the solver would then stop on,
    so the hint never names a layout check_inputs.f refuses: the ion 2-row y
    floor (Ny >= 2*n_pencil_y at i_ionosphere >= 1) and the i_slc_dev 1
    single-pencil rule.
    """
    clean = [f for f in factorizations(ranks, ny, nz)
             if not (iono >= 1 and f[0] > 1 and ny < 2 * f[0])
             and not (slc == 1 and f[0] > 1)]
    if not clean:
        return ("no admissible factorization of %d ranks divides both counts: "
                "change the rank count" % ranks)
    py, pz = clean[0]
    return ("pin n_pencil_y %d (its %d x %d grid divides both counts)"
            % (py, py, pz))



def forest_blocks(deck, ranks, ny, nz, npy, npz, zpart=None):
    """The patch forest's y block layout: n_pencil_y blocks of Ny/n_pencil_y
    planes, ranks/n_pencil_y z-slab ranks per block (rank = s*n_pencil_y + b).
    The rules are check_inputs.f's i_amr block and set_range.f set_range()."""
    if ny == 1 or npy < 1:
        return refuse("n_pencil_y=%d in %s on a patch forest (i_amr=1) at "
                      "Ny=%d: a forest at Ny=1 holds one y block "
                      "(n_pencil_y=1), and check_inputs.f refuses the deck",
                      npy, deck, ny)
    if ny % npy or ny < 2 * npy:
        return refuse("n_pencil_y=%d in %s on a patch forest (i_amr=1): the "
                      "y block count must divide Ny=%d and leave at least "
                      "two planes per block (Ny >= 2*n_pencil_y) -- "
                      "check_inputs.f and set_range.f refuse this layout",
                      npy, deck, ny)
    if ranks % npy:
        return refuse("n_pencil_y=%d y blocks in %s do not divide the %d "
                      "launched ranks (the forest's rank map is y-fast, "
                      "rank = s*n_pencil_y + b), so set_range.f stops the run",
                      npy, deck, ranks)
    pz = ranks // npy
    # an unzoned forest recomputes n_pencil_z = ranks/n_pencil_y under its
    # i_decomp 1 (set_pencil_dims.f), so a stated n_pencil_z is not a rule
    # here; the zoned forest's pencils are zone_blocks()'s
    if pz > nz:
        return refuse("%d z-slab ranks per y block (%d ranks / n_pencil_y %d) "
                      "exceed Nz=%d in %s -- a rank owns no plane (nzp < 1) "
                      "and set_range.f stops the run on every rank",
                      pz, ranks, npy, nz, deck)
    if zpart is not None:
        return zpart(pz, "%d z-slab ranks per y block (%d ranks / "
                     "n_pencil_y %d)" % (pz, ranks, npy))
    if nz % pz:
        return warn("in %s: %d z-slab ranks per y block (%d ranks / "
                    "n_pencil_y %d) do not divide Nz=%d -- the host slab "
                    "splits unevenly; divisors of Nz: %s",
                    deck, pz, ranks, npy, nz, div_list(nz))
    return note("patch forest y blocks: %d block(s) of %d plane(s), each on "
                "a z slab of %d rank(s) of %d plane(s)",
                npy, ny // npy, pz, nz // pz), None

def zone_blocks(deck, ranks, ny, nif, npy, npz):
    """The zoned forest at Ny > 1 (issue #640): the zone y rule of
    check_inputs.f's zoned forest block (amr_depth.f dep_yrule(), codes
    5-7) -- the coarsest zone's count nyz = Ny/2**n a multiple of
    n_pencil_y with at least two planes per y block and three at one
    block -- and the y block count dividing the launched ranks with a
    stated n_pencil_z their quotient; the zones' z pencils are placed by
    set_pencil_dims.f (the per-zone greedy split, or the exact ion-band
    partitioner at i_pencil_ion 1), so no Nz rule applies."""
    nby = max(npy or 1, 1)
    nyz = ny // 2 ** nif
    if nyz * 2 ** nif != ny or nyz % nby:
        code = 5
    elif nby > 1 and nyz // nby < 2:
        code = 6
    elif nby <= 1 and nyz < 3:
        code = 7
    else:
        code = 0
    if code:
        return refuse("i_amr=1 on a zoned deck at Ny>1 in %s: the coarsest "
                      "zone's y count nyz = Ny/2**n = %d/2**%d must be a "
                      "multiple of n_pencil_y=%d with at least two planes "
                      "per y block, and at least three at one block "
                      "(check_inputs.f, the zone y rule, code %d)",
                      deck, ny, nif, nby, code)
    if ranks % nby:
        return refuse("n_pencil_y=%d y blocks in %s do not divide the %d "
                      "launched ranks (the forest's rank map is y-fast), so "
                      "set_range.f stops the run", nby, deck, ranks)
    if npz is not None and npz * nby != ranks:
        return refuse("n_pencil_y=%d and n_pencil_z=%d in %s multiply to %d, "
                      "not to the %d launched ranks; set_range.f stops the "
                      "run on that product", nby, npz, deck, nby * npz,
                      ranks)
    return None


def check(deck, ranks):
    """(lines, verdict) for a deck path and a launched rank count.

    `verdict` is None when the count is admissible, else a Verdict whose
    `status` is REFUSE or WARN and whose `text` is the one-line reason;
    `lines` are the comment lines to emit.
    """
    if not os.path.isfile(deck):
        return note("(no deck at %s: rank count unchecked against the "
                    "decomposition rule)", deck), None
    try:
        v = parse_inp(deck)
    except Exception as exc:
        # A fault in this advisory never gates the artifact: it degrades to
        # the unchecked note (the module's own exit-0 contract).
        return note("(deck %s unreadable: %s; rank count unchecked)",
                    deck, exc), None
    return check_values(v, ranks, deck)


def values_of(flat):
    """A {label: value} image of a case (a spec's resolved flat values, say)
    in the shape parse_inp returns: lower-cased labels, string tokens, None
    and empty values dropped -- so a caller that holds no deck file reaches
    the same rule (spec_check.py does)."""
    out = {}
    for k, val in flat.items():
        if val is None or isinstance(val, (dict, list)):
            continue
        if isinstance(val, bool):
            val = int(val)
        out[str(k).lower()] = str(val)
    return out


def layout_class(v):
    """Which regime of the rule a parsed deck falls in, in check()'s order:
    'zoned_forest_y' (a zoned forest at Ny > 1), 'partitioner' (a zoned deck,
    under the per-zone greedy split at i_pencil_ion 0, or i_pencil_ion 1 on an
    ionosphere deck, under the exact ion-band partitioner: no Nz rule),
    'forest_y' (a forest stating n_pencil_y > 1), 'slab' (the z slab:
    Ny = 1, the forest's i_decomp 1, or i_decomp 1) or 'pencils' (the y-z
    pencil grid of i_decomp 2 at Ny > 1)."""
    nif = 0
    while (get_int(v, "k_interface%d" % (nif + 1)) or 0) > 0:
        nif += 1
    i_amr = get_int(v, "i_amr") or 0
    ny = get_int(v, "ny") or 1
    if nif and i_amr >= 1 and ny > 1:
        return "zoned_forest_y"
    if nif or _partitioner_armed(v):
        return "partitioner"
    npy = get_int(v, "n_pencil_y")
    if i_amr >= 1 and npy is not None and npy != 1:
        return "forest_y"
    i_decomp = get_int(v, "i_decomp")
    if i_amr >= 1 or ny == 1 or i_decomp == 1:
        return "slab"
    return "pencils"


def _partitioner_armed(v):
    """The exact ion-band partitioner's arming: i_pencil_ion 1 on an
    ionosphere deck (input_processing.f, l_pencil_ion; check_inputs.f
    refuses i_pencil_ion 1 on a neutral deck)."""
    return (get_int(v, "i_pencil_ion") or 0) == 1 and \
        (get_int(v, "i_ionosphere") or 0) >= 1


def _zpart_bounds(v):
    """The partitioner's two bounds as the solver reads them: the deck's
    f_pencil_ncap and n_pencil_zmin, else their compiled defaults (from the
    deck schema, through check_decomp.py).  Returns (ncap, zmin, unread),
    `unread` naming a stated key that does not parse as a number."""
    unread = []
    ncap, zmin = _CD.F_PENCIL_NCAP_DEFAULT, _CD.N_PENCIL_ZMIN_DEFAULT
    if "f_pencil_ncap" in v:
        ncap = get_float(v, "f_pencil_ncap")
        if ncap is None:
            unread.append("f_pencil_ncap")
    if "n_pencil_zmin" in v:
        zmin = get_int(v, "n_pencil_zmin")
        if zmin is None:
            unread.append("n_pencil_zmin")
    return ncap, zmin, unread


def _bound_refusal(v, deck):
    """REFUSE a stated f_pencil_ncap or n_pencil_zmin outside the range
    check_inputs.f admits: its range checks are unconditional, so the
    solver stops at startup on any deck stating one, whatever i_pencil_ion
    and the rank count are (and the partition mirror models no such
    value).  None where both are in range, unstated or unparsable."""
    if _CD is None:
        return None
    stated = [(k, rd(v, k)) for k, rd in (("f_pencil_ncap", get_float),
                                          ("n_pencil_zmin", get_int))
              if k in v]
    stated = dict((k, x) for k, x in stated if x is not None)
    if not stated:
        return None
    bad = _CD.bound_errors(stated.get("f_pencil_ncap",
                                      _CD.F_PENCIL_NCAP_DEFAULT),
                           stated.get("n_pencil_zmin",
                                      _CD.N_PENCIL_ZMIN_DEFAULT))
    if not bad:
        return None
    return refuse("%s states %s: check_inputs.f checks these ranges on "
                  "every deck and refuses the run at startup, at any rank "
                  "count", deck, " and ".join(bad))


def _undecided(fmt, *a):
    """A decision this module could not take: a note that names it, never
    a statement of admissibility."""
    return note("NOT DECIDED: " + fmt, *a), None


def _unzoned_zpart(v, deck, ranks, nz, pz, what):
    """The exact ion-band partition of an unzoned deck at its pz z pencils
    (set_pencil_dims.f pencil_zpart() on the one-zone chain): REFUSE where it
    places no layout, else the note.  One zone's plane count cancels from
    the per-pencil bound, so neither Nx nor Ny enters the verdict."""
    if _CD is None:
        return _undecided("i_pencil_ion 1 in %s, %s: the grid stage's "
                          "partition mirror (grid/scripts/check_decomp.py) "
                          "is not importable here, so whether the exact "
                          "ion-band partitioner places %d z pencils is not "
                          "decided (the solver refuses a count it cannot "
                          "place)", deck, what, pz)
    ncap, zmin, unread = _zpart_bounds(v)
    if unread:
        return _undecided("i_pencil_ion 1 in %s: %s does not parse as a "
                          "number, so whether the exact ion-band partitioner "
                          "places %d z pencils is not decided", deck,
                          " and ".join(unread), pz)
    if not _CD.zpart_feasible(1, 1, nz, [], pz, ncap, zmin):
        return refuse("%d launched ranks on the exact ion-band partition of "
                      "%s (i_pencil_ion 1): %s cannot each hold "
                      "n_pencil_zmin=%d levels of Nz=%d within the per-pencil "
                      "bound f_pencil_ncap=%g -- set_pencil_dims.f "
                      "pencil_zpart() places no layout and the solver stops "
                      "('the ion-band cost model cannot place %d ranks on "
                      "this deck')", ranks, deck, what, zmin, nz, ncap, ranks)
    return note("i_pencil_ion 1: the solver's exact ion-band partitioner "
                "places %s (set_pencil_dims.f set_pencil_dims(), "
                "pencil_zpart(); n_pencil_zmin %d, f_pencil_ncap %g), so no "
                "Nz divisibility rule applies here -- the cuts depend on the "
                "band weight in force and the band's first level, not on "
                "this verdict: preview them with grid/scripts/check_decomp.py "
                "zones (--i-pencil-ion 1) and read the run's own layout "
                "echo.", what, zmin, ncap), None


def _zoned(v, ranks, deck, zoned, k_list, ipi):
    """A zoned deck: the factorizations the zoned branch of
    set_pencil_dims.f set_pencil_dims() accepts (check_decomp.py
    zoned_factorizations(), the grid stage's mirror), REFUSE where none is
    accepted, else the note naming the accepted ones."""
    why = "zoned deck (%s), i_pencil_ion %d" % (" ".join(zoned), ipi)
    where = "the zoned deck %s (%s, i_pencil_ion %d)" % (
        deck, " ".join(zoned), ipi)
    nx, nz = get_int(v, "nx"), get_int(v, "nz")
    ny = get_int(v, "ny") or 1
    i_amr = get_int(v, "i_amr") or 0
    npy, npz = get_int(v, "n_pencil_y"), get_int(v, "n_pencil_z")
    split = ("the exact ion-band partitioner" if ipi else
             "the per-zone greedy split")
    if ipi == 0 and ny == 1 and nz and ranks > nz:
        # at Ny = 1 the zoned factorization is n_py = 1 alone and the
        # per-zone greedy caps each zone at one pencil per level
        # (n_pzs(n) < n_limit), so it places at most Nz ranks in all
        return refuse("%d launched ranks on the zoned slab of %s at Ny=1 "
                      "exceed Nz=%d -- the per-zone greedy split of "
                      "set_pencil_dims.f places at most one z pencil per "
                      "level of each zone (Nz in all), finds no layout, "
                      "and set_range.f stops the run",
                      ranks, deck, nz)
    # the greedy split scores cell shares, in which Nx cancels; the exact
    # partition's per-zone plane counts Nx/2**(n-1) do not
    missing = [k for k, val in (("Nx", nx if ipi else 1), ("Nz", nz))
               if not val or val < 1]
    if _CD is None or missing:
        lack = ("the grid stage's partition mirror "
                "(grid/scripts/check_decomp.py) is not importable here"
                if _CD is None else "%s states no positive integer %s"
                % (deck, " or ".join(missing)))
        return _undecided("%s: %s, so whether %s places %d ranks on this "
                          "deck is not decided (the solver refuses a count "
                          "it cannot place); no Nz divisibility rule "
                          "applies -- preview the layout with "
                          "grid/scripts/check_decomp.py zones "
                          "(--i-pencil-ion %d).", why, lack, split, ranks,
                          ipi)
    ncap, zmin, unread = _zpart_bounds(v)
    if ipi and unread:
        return _undecided("%s: %s does not parse as a number, so whether "
                          "the exact ion-band partitioner places %d ranks "
                          "on this deck is not decided", why,
                          " and ".join(unread), ranks)
    if npy is not None and npz is not None and npy * npz != ranks:
        return refuse("n_pencil_y=%d and n_pencil_z=%d in %s multiply to "
                      "%d, not to the %d launched ranks; set_range.f stops "
                      "the run on that product", npy, npz, deck, npy * npz,
                      ranks)
    i_decomp = get_int(v, "i_decomp")
    if ny == 1 or i_amr >= 1 or i_decomp is None:
        i_decomp = 1 if (ny == 1 or i_amr >= 1) else 2
    y_split = i_decomp != 1 or (i_amr >= 1 and ny > 1 and npy is not None)
    pairs, short = _CD.zoned_factorizations(
        nx, ny, nz, k_list, ranks, ipi == 1, npy, npz, y_split, ncap, zmin)
    zones = len(k_list) + 1
    if short:
        return refuse("%s: the stated pencil count leaves fewer than %d z "
                      "pencils for its %d zones at %d ranks -- "
                      "set_pencil_dims.f sets its error flag and set_range.f "
                      "stops the run", where, zones, zones, ranks)
    if not pairs:
        if ny == 1:
            ycond = ""
        elif npy is not None or npz is not None:
            ycond = (", at the one factorization the stated pencil count "
                     "fixes (its n_pencil_y must divide every zone's y "
                     "count Ny/2**(n-1))")
        elif not y_split:
            ycond = (", on the z slab of i_decomp 1 (n_pencil_y 1, the one "
                     "factorization tried)")
        else:
            ycond = (", over the factorizations whose n_pencil_y divides "
                     "every zone's y count Ny/2**(n-1)")
        if ipi:
            return refuse("%d launched ranks on %s: the exact ion-band "
                          "partitioner (set_pencil_dims.f pencil_zpart()) "
                          "places no layout%s -- each pencil must hold "
                          "min(n_pencil_zmin=%d, zone levels) levels of one "
                          "zone within f_pencil_ncap=%g times the balanced "
                          "cell count, so a zone too deep for its share of "
                          "the ranks cannot be placed; the solver stops with "
                          "'the ion-band cost model cannot place %d ranks on "
                          "this deck'", ranks, where, ycond, zmin, ncap, ranks)
        return refuse("%d launched ranks on %s: the per-zone greedy split of "
                      "set_pencil_dims.f places no layout%s (it needs at "
                      "least one z pencil per zone and at most one per level "
                      "of each zone), and set_range.f stops the run",
                      ranks, where, ycond)
    grid = ", ".join("%d x %d" % pr for pr in pairs)
    if len(pairs) == 1:
        chosen = "the %s pencil grid (y x z)" % grid
        sel = ""
    else:
        chosen = "the pencil grids (y x z) %s" % grid
        sel = (" The solver's choice among them (set_pencil_dims.f's ghost "
               "metric over the placed layouts%s) is not decided here; pin "
               "n_pencil_y to fix it." % (", scored with the band weight "
                                         "in force" if ipi else ""))
    if ipi:
        how = ("the solver's exact ion-band partitioner places %s "
               "(set_pencil_dims.f set_pencil_dims(), pencil_zpart(); "
               "n_pencil_zmin %d, f_pencil_ncap %g), so no Nz divisibility "
               "rule applies here; the cuts depend on the band weight in "
               "force and the band's first level, not on this verdict"
               % (chosen, zmin, ncap))
    else:
        how = ("the solver's per-zone greedy split places %s "
               "(set_pencil_dims.f set_pencil_dims(): one pencil per zone, "
               "each further rank to the zone with the most cells per "
               "pencil, each zone's levels split as evenly as "
               "set_proc_ranges.f range() allows), so no Nz divisibility "
               "rule applies here" % chosen)
    return note("%s: %s.%s Preview the layout with "
                "grid/scripts/check_decomp.py zones (--i-pencil-ion %d) and "
                "read the run's own layout echo.", why, how, sel, ipi), None


def check_values(v, ranks, deck="the deck"):
    """check() on a parsed {label: value} image; `deck` names it in the
    messages."""
    out = _bound_refusal(v, deck)
    if out is not None:
        return out
    zoned = sorted(k for k in v if k.startswith("k_interface")
                   and (get_int(v, k) or 0) > 0)
    nif = 0
    while (get_int(v, "k_interface%d" % (nif + 1)) or 0) > 0:
        nif += 1
    if zoned and ranks < len(zoned) + 1:
        # check_inputs.f counts one zone per positive k_interface entry
        return refuse("%d launched ranks on the %d zones of %s (%s): the "
                      "zoned decomposition needs at least one rank per zone "
                      "(num_procs >= zones), and check_inputs.f refuses the "
                      "run", ranks, len(zoned) + 1, deck, " ".join(zoned))
    if nif and (get_int(v, "i_amr") or 0) >= 1 and \
            (get_int(v, "ny") or 1) > 1:
        zb = zone_blocks(deck, ranks, get_int(v, "ny") or 1, nif,
                         get_int(v, "n_pencil_y"), get_int(v, "n_pencil_z"))
        if zb is not None:
            return zb
    ipi = 1 if _partitioner_armed(v) else 0
    if zoned:
        k_list = [get_int(v, "k_interface%d" % (n + 1)) for n in range(nif)]
        return _zoned(v, ranks, deck, zoned, k_list, ipi)

    nz = get_int(v, "nz")
    if nz is None or nz < 1:
        return note("(%s names no positive integer Nz: rank count "
                    "unchecked)", deck), None
    ny = get_int(v, "ny") or 1
    i_amr = get_int(v, "i_amr") or 0
    iono = get_int(v, "i_ionosphere") or 0
    slc = get_int(v, "i_slc_dev") or 0
    i_decomp = get_int(v, "i_decomp")
    if i_decomp is None:
        i_decomp = 2
    npy = get_int(v, "n_pencil_y")
    npz = get_int(v, "n_pencil_z")
    zp = None
    if ipi == 1:
        # i_pencil_ion 1 on an unzoned deck: the factorization is chosen as
        # below and the exact partition then places its z pencils, so the
        # partition's admissibility replaces the Nz divisibility advice
        def zp(pz, what):
            return _unzoned_zpart(v, deck, ranks, nz, pz, what)
    if i_amr >= 1:
        # The patch forest's y blocks (issue #640): the deck's n_pencil_y is
        # the block count (one replicated x-z tree per block, block b on the
        # host slab's y pencil b), never chosen by the pencil selection:
        # check_inputs.f reverts the forest's i_decomp to 1, and
        # set_pencil_dims.f honours a stated count under i_decomp 1, so a
        # forest deck with one block runs on the z slab.
        if npy is not None and npy != 1:
            return forest_blocks(deck, ranks, ny, nz, npy, npz, zp)
        i_decomp = 1
    if ny == 1:
        i_decomp = 1            # check_inputs.f reverts to the z slab

    if i_decomp == 1:
        # The slab recomputes both pencil counts, whatever the deck states.
        if ranks > nz:
            return refuse("%d launched ranks exceed Nz=%d in %s -- the z slab "
                          "leaves a rank no plane at all (nzp < 1) and "
                          "set_range.f stops the run on every rank; divisors "
                          "of Nz: %s", ranks, nz, deck, div_list(nz))
        if zp is not None:
            return zp(ranks, "%d z-slab ranks" % ranks)
        if nz % ranks:
            rem = nz % ranks
            if i_amr >= 1:
                return warn("%d launched ranks do not divide Nz=%d in %s -- "
                            "the patch forest's base slab (the host of the "
                            "ion module's slab part) splits unevenly (%d "
                            "pencil(s) of %d plane(s) and %d of %d); the "
                            "leaves keep their own partition, so the cost is "
                            "the slab work's alone; divisors of Nz: %s",
                            ranks, nz, deck, rem, nz // ranks + 1,
                            ranks - rem, nz // ranks, div_list(nz))
            return warn("%d launched ranks do not divide Nz=%d in %s -- the z "
                        "slab splits unevenly (%d pencil(s) of %d plane(s) and "
                        "%d of %d) and the run load-imbalances silently; "
                        "divisors of Nz: %s",
                        ranks, nz, deck, rem, nz // ranks + 1,
                        ranks - rem, nz // ranks, div_list(nz))
        return note("z slab: %d pencil(s) of %d plane(s); %d divides Nz = %d",
                    ranks, nz // ranks, ranks, nz), None

    if npy is None and npz is not None:
        if ranks % npz:
            return refuse("n_pencil_z=%d in %s does not divide the %d "
                          "launched ranks, so n_pencil_y*n_pencil_z is not "
                          "the rank count and set_range.f stops the run",
                          npz, deck, ranks)
        npy = ranks // npz
    if npy is not None:
        if ranks % npy:
            return refuse("n_pencil_y=%d in %s does not divide the %d launched "
                          "ranks (the rank grid is n_pencil_y x n_pencil_z, "
                          "myid = iz*n_pencil_y + iy), so set_range.f stops "
                          "the run", npy, deck, ranks)
        pz = ranks // npy
        if npz is not None and npz != pz:
            return refuse("n_pencil_y=%d and n_pencil_z=%d in %s multiply to "
                          "%d, not to the %d launched ranks; set_range.f stops "
                          "the run on that product",
                          npy, npz, deck, npy * npz, ranks)
        if npy > ny:
            return refuse("n_pencil_y=%d in %s exceeds Ny=%d -- a rank owns no "
                          "interior y row (nyp < 1) and set_range.f stops the "
                          "run on every rank", npy, deck, ny)
        if pz > nz:
            return refuse("%d z pencils (%d ranks / n_pencil_y %d) exceed "
                          "Nz=%d in %s -- a rank owns no plane (nzp < 1) and "
                          "set_range.f stops the run on every rank",
                          pz, ranks, npy, nz, deck)
        if iono >= 1 and npy > 1 and ny < 2 * npy:
            return refuse("n_pencil_y=%d in %s with i_ionosphere=%d needs "
                          "Ny >= 2*n_pencil_y (Ny=%d): the ion state carries "
                          "2-deep y halos, so every rank must own at least 2 "
                          "interior y rows -- check_inputs.f refuses this "
                          "layout on every rank at startup", npy, deck, iono, ny)
        if slc == 1 and npy > 1:
            return refuse("n_pencil_y=%d in %s with i_slc_dev=1 needs "
                          "n_pencil_y=1 (the multi-pencil horizontal-mean "
                          "reduction is not wired) -- check_inputs.f refuses "
                          "this layout at startup", npy, deck)
        if zp is not None:
            got = zp(pz, "the pinned %d x %d pencil grid's %d z pencils"
                     % (npy, pz, pz))
            if got[1] is None and ny % npy:
                return warn("in %s: n_pencil_y=%d does not divide Ny=%d -- "
                            "the pinned y split is uneven and the run "
                            "load-imbalances silently", deck, npy, ny)
            return got
        if ny % npy or nz % pz:
            why = []
            if ny % npy:
                why.append("n_pencil_y=%d does not divide Ny=%d" % (npy, ny))
            if nz % pz:
                why.append("%d z pencils (%d ranks / n_pencil_y %d) do not "
                           "divide Nz=%d" % (pz, ranks, npy, nz))
            return warn("in %s: %s -- the pinned split is uneven and the run "
                        "load-imbalances silently; divisors of Nz: %s",
                        deck, " and ".join(why), div_list(nz))
        return note("pinned %d x %d pencil grid (y x z); %d divides Ny = %d "
                    "and %d divides Nz = %d",
                    npy, pz, npy, ny, pz, nz), None

    # Neither count pinned: the solver SELECTS the factorization by the ghost
    # metric, so the pair judged here is that one (an uneven pair can win over
    # clean ones -- the metric penalizes, it does not exclude).
    npy_sel, npz_sel = select_pencils(ranks, ny, nz)
    if npy_sel > ny:
        return refuse("%d ranks, neither pencil count pinned: the solver's "
                      "ghost metric selects %d x %d (y x z) in %s, whose "
                      "n_pencil_y exceeds Ny=%d -- a rank owns no interior y "
                      "row (nyp < 1) and set_range.f stops the run",
                      ranks, npy_sel, npz_sel, deck, ny)
    if npz_sel > nz:
        return refuse("%d ranks, neither pencil count pinned: the solver's "
                      "ghost metric selects %d x %d (y x z) in %s, whose "
                      "n_pencil_z exceeds Nz=%d -- a rank owns no plane "
                      "(nzp < 1) and set_range.f stops the run",
                      ranks, npy_sel, npz_sel, deck, nz)
    if zp is not None:
        got = zp(npz_sel, "the %d z pencils of the %d x %d grid the "
                 "solver's ghost metric selects" % (npz_sel, npy_sel,
                                                    npz_sel))
        if got[1] is None and ny % npy_sel:
            return warn("%d ranks, neither pencil count pinned: the solver's "
                        "ghost metric selects %d x %d (y x z) in %s, which "
                        "splits Ny=%d unevenly and the run load-imbalances "
                        "silently -- %s", ranks, npy_sel, npz_sel, deck, ny,
                        pin_hint(ranks, ny, nz, iono, slc))
        return got
    if ny % npy_sel or nz % npz_sel:
        uneven = []
        if ny % npy_sel:
            uneven.append("Ny=%d" % ny)
        if nz % npz_sel:
            uneven.append("Nz=%d" % nz)
        return warn("%d ranks, neither pencil count pinned: the solver's ghost "
                    "metric selects %d x %d (y x z) in %s, which splits %s "
                    "unevenly and the run load-imbalances silently -- %s",
                    ranks, npy_sel, npz_sel, deck, " and ".join(uneven),
                    pin_hint(ranks, ny, nz, iono, slc))
    return note("%d ranks, %d x %d pencil grid (y x z) selected by the "
                "solver's ghost metric; %d divides Ny = %d and %d divides "
                "Nz = %d",
                ranks, npy_sel, npz_sel, npy_sel, ny, npz_sel, nz), None


def main(argv):
    if len(argv) != 4:
        sys.stderr.write("usage: launch_check.py <run_dir> <deck> <ranks>\n")
        return 2
    run_dir, deck = argv[1], argv[2] or "warmx.inp"
    try:
        ranks = int(argv[3])
    except ValueError:
        sys.stderr.write("launch_check.py: ranks '%s' is not an integer\n"
                         % argv[3])
        return 2
    if ranks < 1:
        sys.stderr.write("launch_check.py: ranks must be at least 1\n")
        return 2
    if not os.path.isabs(deck):
        deck = os.path.join(run_dir or ".", deck)
    lines, verdict = check(deck, ranks)
    if verdict is not None:
        print(verdict.text)
        return verdict.status
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
