"""Regression gate for the z-pencil partitioner mirror (issue #276).

check_decomp.py carries the hand-written python mirror of the solver's
exact z-pencil partitioner (set_pencil_dims.f pencil_zpart) and of
the historical w = 0 zone greedy.  Nothing else pins that mirror, so a
solver-side change that is not transcribed here surfaces first as a
wrong layout prediction on a production deck.  Four families:

  1. Golden layouts transcribed from measured dims.out records (the
     #275 campaign arms and the layout classes computed at the #276
     landing) -- the parity anchors.
  1b. The arming intent and the mirrored deck defaults (issue #281):
     i_pencil_ion is the sole arming condition, the three magnitudes
     (w_pencil_ion, f_pencil_ncap, n_pencil_zmin) are consulted only
     when it is armed, the module defaults reproduce every golden
     layout on their own, and they equal the set_labels.f defaults
     the solver would apply to a deck that names none of them.
     Since issue #332 the band weight is a FALLBACK rather than a
     universal default -- a run resolves its own weight from the
     calibration record of its restart header -- so the mirror is
     pinned at the two weights issue #306 actually measured as well
     as at the fallback, and the --from-echo channel that carries a
     run's resolved weight back into the mirror is pinned too.
  2. A small brute-force oracle over randomized chains: the mirror's
     objective must be exactly optimal.
  3. Structural properties: determinism, coverage/contiguity, the
     hard f_pencil_ncap bound, the n_pencil_zmin floor, mandatory
     zone cuts, and the disarmed reduction to the historical greedy.
"""
import os
import random
import sys

import pytest

SCRIPTS = os.path.normpath(os.path.join(os.path.dirname(__file__),
                                        "..", "scripts"))
sys.path.insert(0, SCRIPTS)
CASE_SCRIPTS = os.path.normpath(os.path.join(os.path.dirname(__file__),
                                             "..", "..", "case-setup",
                                             "scripts"))

from check_decomp import (F_PENCIL_NCAP_DEFAULT,  # noqa: E402
                          N_PENCIL_ZMIN_DEFAULT,
                          W_PENCIL_ION_DEFAULT, _milli, armed_echo,
                          armed_partition, pencil_zpart,
                          simulate_z_pencils, weight_from_echo)


# ----------------------------------------------------------------- 1.
# Golden layouts.  Internal z convention (2..Nz+1) throughout.

def test_i3_coupled_np8_exact_layout():
    # IonoZoned3D 32x24x272, interface k=100, band bottom k=82: with
    # the mandatory band-bottom cut the optimum is exactly the
    # measured-best L2 layout of the #275/#276 screenings --
    # zone 0 split 40/40 sub-band + 10/10 band, zone 1 balanced.
    ok, cuts, mc, mb = pencil_zpart(32, 24, 272, [100], 8, 82,
                                    10.0, 2.5, 2)
    assert ok
    assert cuts == [(2, 41), (42, 81), (82, 91), (92, 101),
                    (102, 144), (145, 187), (188, 230), (231, 273)]
    assert (mc, mb) == (30720, 8256)


def test_i3_coupled_np8_flat_in_weight():
    # the selected layout is flat over the measured weight class
    # (B/A = 9-11 on the coupled 3-D vehicles); well below it the
    # objective under-weights the band and selects the L1 class
    ref = pencil_zpart(32, 24, 272, [100], 8, 82, 10.0, 2.5, 2)
    for w in (5.0, 9.0, 11.0, 20.0):
        assert pencil_zpart(32, 24, 272, [100], 8, 82,
                            w, 2.5, 2) == ref
    lo = pencil_zpart(32, 24, 272, [100], 8, 82, 2.2, 2.5, 2)
    assert lo[2:] == (20736, 11136)  # the L1 class at w 2.2


def test_ionoquiet_unzoned_np8_exact_layout():
    # 32x1x272 unzoned, band bottom k=82 (192 of 272 levels in band):
    # the band-bottom cut gives the sub-band column one pencil and
    # the band seven of 27-28 levels; the canonical tie-break takes
    # the smaller band maximum at equal objective.
    ok, cuts, mc, mb = pencil_zpart(32, 1, 272, [], 8, 82,
                                    10.0, 2.5, 2)
    assert ok
    assert cuts == [(2, 81), (82, 109), (110, 137), (138, 165),
                    (166, 192), (193, 219), (220, 246), (247, 273)]
    assert (mc, mb) == (32*80, 32*28)


def test_thickness_floor_survives_band_edge_proximity():
    # a band bottom within n_pencil_zmin of a zone edge must NOT
    # manufacture a sub-floor pencil: the split is withheld and the
    # floor holds on every pencil (the pencil holding the band
    # bottom then straddles it, the least-cost admissible outcome)
    for kb in (101, 103):
        ok, cuts, _, _ = pencil_zpart(32, 24, 272, [100], 16, kb,
                                      10.0, 2.5, 2)
        assert ok
        assert all(hi - lo + 1 >= 2 for (lo, hi) in cuts)


def test_no_straddling_pencil_when_cut_feasible():
    # no pencil may contain both k_iono_beg-1 and k_iono_beg unless
    # the cut chain cannot host the request (the fallback class)
    for case in [(32, 24, 272, [100], 8, 82, 10.0, 2.5, 2),
                 (32, 1, 272, [], 8, 82, 10.0, 2.5, 2),
                 (1544, 1, 432, [286, 375, 403], 96, 162, 1.2,
                  2.0, 2)]:
        ok, cuts, _, _ = pencil_zpart(*case)
        kb = case[5]
        assert ok
        assert not any(lo < kb <= hi for (lo, hi) in cuts)
    # fallback: a single pencil must straddle by construction
    ok, cuts, _, _ = pencil_zpart(32, 1, 272, [], 1, 82, 10.0,
                                  8.0, 2)
    assert ok and cuts == [(2, 273)]


def test_production_2d_np96_objectives():
    # NZ2D production mesh (1544x1x432, interfaces 286/375/403, band
    # bottom k=162; measured on the ALO2D 2026-08 TwoWayNight chain, which
    # ran a mesh of the same index shape and ladder): the exact partition
    # holds the greedy's band maximum while lowering the cell maximum.
    ok, cuts, mc, mb = pencil_zpart(1544, 1, 432, [286, 375, 403],
                                    96, 162, 1.2, 2.0, 2)
    assert ok
    assert len(cuts) == 96
    assert (mc, mb) == (7720, 4632)


def test_historical_greedy_unchanged_i3():
    # i_pencil_ion 0 keeps the historical per-zone greedy: the #275 q0
    # layout was 5 zone-0 pencils + 3 zone-1 pencils on this vehicle.
    pzs = simulate_z_pencils([100], 272, 8, False, nx=32, ny=24)
    assert pzs == [5, 3]


def test_historical_greedy_unchanged_alo2d():
    # The former ALO2D Neutral control (w = 0) published layouts on its
    # mesh, the ladder NZ2D shares: 39/7/1/1 at np48 and 79/13/2/2 at np96.
    ki = [286, 375, 403]
    assert simulate_z_pencils(ki, 432, 48, True) == [39, 7, 1, 1]
    assert simulate_z_pencils(ki, 432, 96, True) == [79, 13, 2, 2]


# ---------------------------------------------------------------- 1b.
# The arming intent (i_pencil_ion, issue #281) and the mirrored deck
# defaults.

def test_disarmed_ignores_the_magnitudes():
    # i_pencil_ion is the SOLE arming condition (set_pencil_dims.f
    # l_cost = l_pencil_ion, i_pencil_ion 1 on an ionosphere deck): a
    # positive w_pencil_ion at
    # i_pencil_ion 0 leaves the historical greedy bit-for-bit intact,
    # which is what makes the default change from 0.0 to 10.0 inert on
    # every deck that does not arm the intent.
    ref = simulate_z_pencils([100], 272, 8, False, nx=32, ny=24)
    assert ref == [5, 3]
    for w in (1.2, 10.0, 20.0):
        assert simulate_z_pencils([100], 272, 8, False, nx=32, ny=24,
                                  w_ion=w,
                                  ncap=F_PENCIL_NCAP_DEFAULT,
                                  zmin=N_PENCIL_ZMIN_DEFAULT,
                                  kbeg=82) == ref
    # ... and the strictly-2D production chain too
    ki = [286, 375, 403]
    assert simulate_z_pencils(ki, 432, 96, True, nx=1544, w_ion=10.0,
                              kbeg=162) == [79, 13, 2, 2]


def test_armed_defaults_reproduce_ionozoned3d_np8():
    # IonoZoned3D 32x24x272 np8/npy1: the deck carries i_pencil_ion 1
    # and NOTHING else -- the module defaults must land on the golden
    # layout by themselves.
    cuts = simulate_z_pencils([100], 272, 8, False, nx=32, ny=24,
                              armed=True, kbeg=82)
    assert cuts == [(2, 41), (42, 81), (82, 91), (92, 101),
                    (102, 144), (145, 187), (188, 230), (231, 273)]
    ok, cuts2, mc, mb = armed_partition([100], 272, 8, False, 32, 24,
                                        kbeg=82)
    assert ok and cuts2 == cuts and (mc, mb) == (30720, 8256)


def test_armed_defaults_reproduce_ionoopeny_np8():
    # IonoOpenY 32x24x272 unzoned, band bottom k=82, np8/npy1 -- the
    # measured -7.0% arm of issue #276 ran exactly this triple.
    cuts = simulate_z_pencils([], 272, 8, False, nx=32, ny=24,
                              armed=True, kbeg=82)
    assert cuts == [(2, 81), (82, 109), (110, 137), (138, 165),
                    (166, 192), (193, 219), (220, 246), (247, 273)]
    ok, cuts2, mc, mb = armed_partition([], 272, 8, False, 32, 24,
                                        kbeg=82)
    assert ok and cuts2 == cuts and (mc, mb) == (61440, 21504)


def test_armed_defaults_reproduce_alo2d_np96():
    # NZ2D production mesh, which ALO2D shared (1544x1x432, interfaces
    # 286/375/403, band bottom k=162) at np96: the exact partition is invariant between
    # the override triple the decks used to carry (1.2, 2.0, 2) and
    # the global defaults, which is why those decks now carry
    # i_pencil_ion 1 alone.
    ki = [286, 375, 403]
    ok, old, mc, mb = pencil_zpart(1544, 1, 432, ki, 96, 162, 1.2,
                                   2.0, 2)
    assert ok
    new = simulate_z_pencils(ki, 432, 96, True, nx=1544, armed=True,
                             kbeg=162)
    assert new == old and len(new) == 96
    ok2, _, mc2, mb2 = armed_partition(ki, 432, 96, True, 1544,
                                       kbeg=162)
    assert ok2 and (mc2, mb2) == (mc, mb) == (7720, 4632)


# The two calibrated weights issue #306 measured, pinned as goldens so
# the mirror is exercised away from the fallback: a calibrated chain
# runs the partitioner at weights like these, not at 10.0.

def test_calibrated_weight_4_on_ionoopeny_np8():
    # IonoOpenY 32x24x272 unzoned, band bottom k=82, np8/npy1 at
    # w = 4.0 -- the shape issue #306 measured against the fallback on
    # the unzoned 3-D coupled class (where the fallback won on the
    # representative window).  Distinct from the fallback layout of
    # test_armed_defaults_reproduce_ionoopeny_np8: eight equal-cell
    # pencils instead of one thick sub-band pencil.
    ok, cuts, mc, mb = pencil_zpart(32, 24, 272, [], 8, 82, 4.0,
                                    F_PENCIL_NCAP_DEFAULT,
                                    N_PENCIL_ZMIN_DEFAULT)
    assert ok
    assert (mc, mb) == (30720, 24576)
    assert cuts[0] == (2, 41) and cuts[-1] == (242, 273)
    assert len(cuts) == 8
    # the fallback selects a different layout on this vehicle, so the
    # weight is doing work here
    ok0, cuts0, mc0, mb0 = pencil_zpart(32, 24, 272, [], 8, 82,
                                        W_PENCIL_ION_DEFAULT,
                                        F_PENCIL_NCAP_DEFAULT,
                                        N_PENCIL_ZMIN_DEFAULT)
    assert ok0 and cuts0 != cuts and (mc0, mb0) == (61440, 21504)


def test_calibrated_weight_1p2_on_alo2d_np48():
    # NZ2D production mesh, which ALO2D shared (1544x1x432, interfaces
    # 286/375/403, band bottom k=162) at np48 under the weight/cap pair the archived
    # battery ran (1.2 / 2.0): per-zone pencil counts 38/7/1/2 with
    # the objective 12352/10808.  Issue #306 measured this layout
    # 8.90% cheaper per step than the fallback-weight selection, whose
    # peak cell count is twice as large -- the measurement the
    # run-time calibration of issue #332 answers.
    ki = [286, 375, 403]
    ok, cuts, mc, mb = pencil_zpart(1544, 1, 432, ki, 48, 162, 1.2,
                                    2.0, 2)
    assert ok and len(cuts) == 48
    assert (mc, mb) == (12352, 10808)
    bounds = [2] + [k + 2 for k in ki] + [434]
    per_zone = [sum(1 for a, b in cuts if a >= bounds[z]
                    and b <= bounds[z + 1] - 1) for z in range(4)]
    assert per_zone == [38, 7, 1, 2]
    # the fallback weight selects the twice-as-wide layout
    ok0, _, mc0, mb0 = armed_partition(ki, 432, 48, True, 1544,
                                       kbeg=162)
    assert ok0 and (mc0, mb0) == (24704, 7720)


# The --from-echo channel: the only way a calibrated chain's weight
# reaches this mirror, which reads no checkpoint header (issue #332).

def test_from_echo_reads_the_layout_echo_line(tmp_path):
    log = tmp_path / "run.log"
    log.write_text(
        " some earlier line\n"
        " reproducing keys: i_pencil_ion 1  w_pencil_ion  10.000"
        "  f_pencil_ncap   2.500\n"
        " reproducing keys: i_pencil_ion 1  w_pencil_ion   3.512"
        "  f_pencil_ncap   2.500\n"
        "                   n_pencil_zmin  2  n_pencil_y    1"
        "  n_pencil_z    8\n")
    w, how = weight_from_echo(str(log))
    # the LAST match wins, so a multi-leg log reports the current leg
    assert w == 3.512 and how == "layout echo"


def test_from_echo_reads_a_params_out_row(tmp_path):
    po = tmp_path / "params.out"
    po.write_text(" Nz  272.0\n w_pencil_ion  4.0  DEFAULT RESOLVED\n")
    w, how = weight_from_echo(str(po))
    assert w == 4.0 and how == "params.out row"


def test_from_echo_refuses_a_file_with_no_weight(tmp_path):
    empty = tmp_path / "nothing.log"
    empty.write_text(" a run that never armed the layout\n")
    with pytest.raises(ValueError):
        weight_from_echo(str(empty))


def test_the_weight_source_line_names_the_fallback():
    # A preview with no weight given must SAY that it is the fallback,
    # so it is not mistaken for the layout a calibrated chain takes.
    class A(object):
        w_pencil_ion = W_PENCIL_ION_DEFAULT
        f_pencil_ncap = F_PENCIL_NCAP_DEFAULT
        n_pencil_zmin = N_PENCIL_ZMIN_DEFAULT
        w_source = None
    lines = armed_echo(A(), 30720, 8256, 1, 8)
    assert lines[-1].strip().startswith("weight source: fallback default")
    assert "calibration record" in lines[-1]
    A.w_source = "stated on the command line (--w-pencil-ion 4.000)"
    lines = armed_echo(A(), 30720, 24576, 1, 8)
    assert lines[-1].strip() == ("weight source: stated on the command "
                                 "line (--w-pencil-ion 4.000)")


def _set_labels_defaults():
    """Deck defaults as the solver's own label table declares them."""
    if CASE_SCRIPTS not in sys.path:
        sys.path.insert(0, CASE_SCRIPTS)
    from build_schema import parse_set_labels
    return dict((r["name"], r["default"]) for r in parse_set_labels())


def _fnum(text):
    """Fortran literal -> python float (d/D exponents included)."""
    return float(text.replace("d", "e").replace("D", "e"))


def test_mirror_defaults_match_set_labels():
    # The mirror reads the three magnitudes from the deck schema
    # (schema_io); the schema is generated from set_labels.f, so
    # pinning them against the parsed source keeps the generated mirror
    # and the solver in step; set_labels.f is the authority.  A
    # solver-side default change that is not regenerated into the
    # schema would otherwise show up only as a wrong layout prediction
    # on a production deck.  Since issue #332 W_PENCIL_ION_DEFAULT is
    # the FALLBACK weight -- the value a first leg and a record-less
    # restart resolve to -- and the pin against set_labels.f is what
    # keeps the two in step.
    d = _set_labels_defaults()
    assert _fnum(d["w_pencil_ion"]) == W_PENCIL_ION_DEFAULT
    assert _fnum(d["f_pencil_ncap"]) == F_PENCIL_NCAP_DEFAULT
    assert int(_fnum(d["n_pencil_zmin"])) == N_PENCIL_ZMIN_DEFAULT


# ----------------------------------------------------------------- 2.
# Brute-force oracle on small chains.

def _brute(Nx, Ny, Nz, kis, n_pz, kb, w, f, zmin):
    # pass 1 enumerates the band-bottom-cut chain (n_pencil_zmin is
    # a per-SEGMENT minimum, the greedy's historical semantics);
    # pass 2 falls back to the straddling chain.
    r = _brute_chain(Nx, Ny, Nz, kis, n_pz, kb, w, f, zmin, True)
    if r is not None:
        return r
    return _brute_chain(Nx, Ny, Nz, kis, n_pz, kb, w, f, zmin,
                        False)


def _brute_chain(Nx, Ny, Nz, kis, n_pz, kb, w, f, zmin, bcut):
    nzreal = len(kis) + 1
    zb = []
    for n in range(1, nzreal + 1):
        lo = 2 if n == 1 else kis[n - 2] + 2
        hi = (kis[n - 1] + 1) if n <= nzreal - 1 else Nz + 1
        nxt = Nx // 2**(n - 1)
        nyt = max(Ny // 2**(n - 1), 1)
        pl = nxt*nyt
        if (bcut and kb > lo and kb <= hi and kb > 2
                and kb - lo >= zmin and hi - kb + 1 >= zmin):
            zb.append((lo, kb - 1, pl))
            zb.append((kb, hi, pl))
        else:
            zb.append((lo, hi, pl))
    nzone = len(zb)
    cells_tot = sum(pl*(hi - lo + 1) for lo, hi, pl in zb)
    cap_c = _milli(f)*cells_tot
    w_milli = _milli(w)
    best = [None]

    def zone_parts(lo, hi, p, zm):
        L = hi - lo + 1
        if p == 1:
            yield [(lo, hi)]
            return
        for first in range(zm, L - (p - 1)*zm + 1):
            for rest in zone_parts(lo + first, hi, p - 1, zm):
                yield [(lo, lo + first - 1)] + rest

    def rec(zi, pleft, acc):
        if zi == nzone:
            if pleft:
                return
            mc = mb = 0
            for (klo, khi) in acc:
                for (lo, hi, pl) in zb:
                    if lo <= klo <= hi:
                        cells = pl*(khi - klo + 1)
                        if cells*n_pz*1000 > cap_c:
                            return
                        band = pl*max(0, khi - max(klo, kb) + 1) \
                            if kb > 0 else 0
                        mc = max(mc, cells)
                        mb = max(mb, band)
                        break
            j = 1000*mc + w_milli*mb
            if best[0] is None or (j, mb, mc) < best[0]:
                best[0] = (j, mb, mc)
            return
        lo, hi, pl = zb[zi]
        L = hi - lo + 1
        zm = min(zmin, L)
        for p in range(1, min(pleft - (nzone - zi - 1), L//zm) + 1):
            for parts in zone_parts(lo, hi, p, zm):
                rec(zi + 1, pleft - p, acc + parts)
    rec(0, n_pz, [])
    return best[0]


def test_exact_against_oracle_randomized():
    rng = random.Random(276)
    checked = 0
    for _ in range(120):
        Nz = rng.randint(8, 22)
        nzi = rng.choice([0, 1, 1, 2])
        kis = sorted(rng.sample(range(3, Nz - 2), nzi)) if nzi else []
        Nx, Ny = 16, rng.choice([1, 8])
        n_pz = rng.randint(max(1, nzi + 1), 7)
        kb = rng.choice([0] + list(range(2, Nz + 2)))
        w = rng.choice([0.5, 2.2, 10.0])
        f = rng.choice([1.5, 2.5, 8.0])
        zmin = rng.choice([1, 2])
        ok, cuts, mc, mb = pencil_zpart(Nx, Ny, Nz, kis, n_pz, kb,
                                        w, f, zmin)
        oracle = _brute(Nx, Ny, Nz, kis, n_pz, kb, w, f, zmin)
        if not ok:
            assert oracle is None
            continue
        checked += 1
        w_milli = _milli(w)
        assert oracle is not None
        assert 1000*mc + w_milli*mb == oracle[0]
    assert checked > 40


# ----------------------------------------------------------------- 3.
# Structural properties.

CASES = [
    (32, 24, 272, [100], 8, 82, 10.0, 2.5, 2),
    (32, 1, 272, [], 8, 82, 10.0, 2.5, 2),
    (32, 1, 272, [], 16, 82, 10.0, 2.5, 2),
    (64, 1, 272, [68], 8, 82, 10.0, 2.5, 2),
    (1544, 1, 432, [286, 375, 403], 96, 162, 1.2, 2.0, 2),
    (32, 24, 272, [], 8, 82, 10.0, 2.5, 2),
]


@pytest.mark.parametrize("case", CASES)
def test_partition_structure(case):
    Nx, Ny, Nz, kis, n_pz, kb, w, f, zmin = case
    ok, cuts, mc, mb = pencil_zpart(*case)
    assert ok
    # coverage + contiguity
    assert cuts[0][0] == 2 and cuts[-1][1] == Nz + 1
    for a, b in zip(cuts, cuts[1:]):
        assert b[0] == a[1] + 1
    # mandatory zone cuts
    bounds = set()
    for ki in kis:
        bounds.add(ki + 1)
    for (lo, hi) in cuts:
        for ki in kis:
            assert not (lo <= ki + 1 < hi) or hi == ki + 1
    # hard memory bound and zmin floor
    nzone = len(kis) + 1
    cells_tot = 0
    for n in range(1, nzone + 1):
        lo = 2 if n == 1 else kis[n - 2] + 2
        hi = (kis[n - 1] + 1) if n <= nzone - 1 else Nz + 1
        cells_tot += (Nx//2**(n - 1))*max(Ny//2**(n - 1), 1)*(hi - lo + 1)
    for (lo, hi) in cuts:
        n = 1
        for m, ki in enumerate(kis, 1):
            if lo > ki + 1:
                n = m + 1
        pl = (Nx//2**(n - 1))*max(Ny//2**(n - 1), 1)
        assert 1000*pl*(hi - lo + 1)*n_pz <= _milli(f)*cells_tot
        assert hi - lo + 1 >= min(zmin, Nz)
    # determinism (pure function)
    assert pencil_zpart(*case) == (ok, cuts, mc, mb)


# ----------------------------------------------------------------- forest
# The patch forest's tiling rules (check_inputs.f, the i_amr block), stated
# where a mesh is designed: the zoned W3 mesh of record (Nx 1544, interfaces
# 286/375/403) hosts no zoned forest, which before this check a user learnt
# only at solver start; W3-1536 (288/376/400) does.

def test_forest_tiling_names_the_nearest_admissible_mesh():
    from check_decomp import forest_tiling
    rows = forest_tiling(1544, 432, [286, 375, 403], 16, 8, 1, tree=True)
    bad = {rule.split(" (")[0]: detail for ok, rule, detail in rows if not ok}
    assert len(bad) == 3, rows
    assert "nearest admissible rows: 288,376,400" in \
        bad["every k_interface a multiple of amr_bz"]
    nx = [d for r, d in bad.items() if r.startswith("Nx a multiple of amr_bx*2**n")]
    assert nx and "nearest admissible Nx: 1536 or 1664" in nx[0], bad
    assert "amr_bx admissible at this Nx: none" in nx[0]
    rows = forest_tiling(1536, 432, [288, 376, 400], 16, 8, 1, tree=True)
    assert all(ok for ok, _r, _d in rows), rows
    # the tree-line rule binds amr_max_level: level 2 at amr_bx 16 needs 32
    rows = forest_tiling(1536, 432, [288, 376, 400], 16, 8, 2, tree=True)
    bad = [d for ok, r, d in rows if not ok]
    assert len(bad) == 1 and "the smallest admissible amr_bx is 32" in bad[0]
    # the single-zone forest on Nx 1544 admits amr_bx 8 (and 386, 772, 1544)
    rows = forest_tiling(1544, 432, [], 16, 8, 1)
    assert any("admissible amr_bx for this Nx: 8 386 772 1544" in d
               for ok, _r, d in rows if not ok), rows
    assert all(ok for ok, _r, _d in forest_tiling(1544, 432, [], 8, 8, 3))


def test_forest_and_ranks_commands(capsys):
    import check_decomp
    rc = check_decomp.main(["forest", "--nx", "1544", "--nz", "432",
                            "--k-interfaces", "286,375,403", "--amr-bx", "16",
                            "--amr-bz", "8", "--amr-max-level", "1",
                            "--tree-lines", "1"])
    out = capsys.readouterr().out
    assert rc == 1 and out.count("FAIL") == 3, out
    # an uneven z slab runs: advised against, not refused; above Nz it stops
    assert check_decomp.main(["ranks", "--nz", "432", "--np", "96"]) == 0
    assert "WARN: -np 96 does not divide Nz=432" in capsys.readouterr().out
    assert check_decomp.main(["ranks", "--nz", "432", "--np", "500"]) == 1


# ----------------------------------------------------------------- 9.
# Admissibility: the run stage's launch_check.py decides whether the solver
# places a rank count from these two functions (issue #896).

def test_zpart_feasible_needs_neither_weight_nor_band():
    """The partitioner's admissibility is the band-free chain's: the
    weight only ranks the reached states, and every partition of the
    band-cut chain is one of the straddling chain the solver retries.
    Read over the band bottom at every level and three weights on the
    W3-1536 zoned deck and on seeded small decks."""
    import check_decomp as cd
    w3 = (1536, 1, 432, [288, 376, 400])
    want = {3: False, 4: False, 5: True, 6: True, 8: True, 12: True}
    for n, ok in want.items():
        assert cd.zpart_feasible(*w3, n) is ok, n
        for kb in (2, 100, 161, 162, 163, 288, 289, 290, 380, 433):
            for w in (0.001, W_PENCIL_ION_DEFAULT, 30.0):
                assert pencil_zpart(*w3, n, kb, w, F_PENCIL_NCAP_DEFAULT,
                                    N_PENCIL_ZMIN_DEFAULT)[0] is ok, (n, kb)
    rng = random.Random(896)
    for _ in range(40):
        nz = rng.randint(6, 30)
        m = rng.randint(0, 3)
        kl = sorted(rng.sample(range(2, nz), m)) if m else []
        nx = 2**rng.randint(m, m + 3) * rng.randint(1, 3)
        ny = rng.choice([1, 2**m * rng.randint(1, 3)])
        ncap = rng.choice([1.0, 1.25, 2.5, 4.0])
        zmin = rng.randint(1, 4)
        for npz in range(1, 9):
            ref = cd.zpart_feasible(nx, ny, nz, kl, npz, ncap, zmin)
            for kb in range(2, nz + 2, 3):
                got = pencil_zpart(nx, ny, nz, kl, npz, kb, 7.0, ncap,
                                   zmin)[0]
                assert got is ref, (nx, ny, nz, kl, npz, kb, ncap, zmin)


def test_zoned_factorizations_filter_as_the_solver_does():
    """set_pencil_dims.f's zoned branch: n_pencil_y = 1 alone at Ny = 1, a
    divisor of every zone's y count otherwise, a stated count matching,
    no y split under i_decomp 1, and the regime's z placement; a stated
    count leaving fewer z pencils than zones is flagged."""
    import check_decomp as cd
    kl = [4, 8]
    pairs, short = cd.zoned_factorizations(64, 16, 12, kl, 12, False)
    assert pairs == [(1, 12), (2, 6), (4, 3)] and not short
    pairs, _ = cd.zoned_factorizations(64, 16, 12, kl, 12, True)
    assert pairs == [(2, 6), (4, 3)]           # 12 pencils of 2 levels > 12
    pairs, _ = cd.zoned_factorizations(64, 16, 12, kl, 12, False,
                                       y_split=False)
    assert pairs == [(1, 12)]
    pairs, short = cd.zoned_factorizations(64, 16, 12, kl, 4, False, npy=2)
    assert pairs == [] and short
    pairs, _ = cd.zoned_factorizations(64, 1, 12, kl, 13, False)
    assert pairs == []                          # 13 pencils on 12 levels
    pairs, _ = cd.zoned_factorizations(1536, 1, 432, [288, 376, 400], 4,
                                       True)
    assert pairs == []
    pairs, _ = cd.zoned_factorizations(1536, 1, 432, [288, 376, 400], 4,
                                       True, ncap=4.0)
    assert pairs == [(1, 4)]


def test_bounds_outside_check_inputs_ranges_are_refused(capsys):
    """check_inputs.f refuses f_pencil_ncap and n_pencil_zmin outside
    [1, 8] before the solver partitions, so the mirror raises ValueError
    for such a value (n_pencil_zmin 0 divided by zero) and the zones
    command stops with a usage error, never a traceback."""
    import check_decomp as cd
    assert cd.F_PENCIL_NCAP_RANGE == (1.0, 8.0)
    assert cd.N_PENCIL_ZMIN_RANGE == (1.0, 8.0)
    assert cd.bound_errors(2.5, 2) == []
    assert cd.bound_errors(8.0, 1) == []
    assert cd.bound_errors(0.5, 0) == ["f_pencil_ncap 0.5 outside [1, 8]",
                                       "n_pencil_zmin 0 outside [1, 8]"]
    for ncap, zmin in ((2.5, 0), (9.0, 2), (2.5, 9)):
        with pytest.raises(ValueError, match="check_inputs.f refuses"):
            cd.zpart_feasible(64, 1, 40, [], 4, ncap, zmin)
    with pytest.raises(SystemExit) as exc:
        cd.main(["zones", "--nx", "1536", "--ny", "1", "--nz", "432",
                 "--k-interfaces", "288,376,400", "--np", "12",
                 "--i-pencil-ion", "1", "--k-iono-beg",
                 "162", "--n-pencil-zmin", "0"])
    assert exc.value.code == 2
    assert "n_pencil_zmin 0 outside [1, 8]" in capsys.readouterr().err
