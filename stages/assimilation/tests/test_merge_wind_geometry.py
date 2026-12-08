"""merge_wind: the lattice it builds from a column file, its blend-geometry
refusals and the empty-range guard (issue #364).

merge_wind writes background.neutral in its lattice form
(skill/stages/assimilation/reference/background-neutral.md): the composition
table, the gravity law and the provenance come from the column-form file the
key `column` of merge_wind.inp names (default column.neutral), read through
neutral_file.f nf_read(), and the preamble states them with their tokens
unchanged; every lattice carries a pressure block, the sources' p at n_fields 4
with i_hydrostatic 0 and otherwise the hydrostatic integration against them from
ref_p at the height of source-1 level ref_k (both then required inputs).  The
first arms read a built lattice with wind_file.py and compare it with the
column it was built from and with closed forms (the zero law gives p = ref_p at
every node); then the source of the pressure block, the refusals of n_fields
outside 3..4 and of a missing anchor, and the refusals of the column input and
of a range the block's f7.2 field cannot hold.

`merge_wind` used to accept any seam geometry the deck stated.  A seam with a
non-positive half-width collapsed the hand-over between two sources into a
discontinuity, overlapping seams let the upper source overwrite the lower
seam's transition, and a ramp outside the stated output interval [zo0, zo1]
moved a source's evaluation window off the output grid -- with a seam above
the lid the blend's own index range ran past the last ladder node.  The
program now validates the geometry before it reads the sources and refuses
each of those with a message naming the responsible key.

The containment rule is stated twice, because the two statements differ: the
deck keys zo0/zo1 are tested first, and the REALIZED ladder is tested once it
is generated (still before any source read).  A uniform ladder takes
nz_out = (zo1-zo0)/dz0 + 1 by integer truncation, so its last node can sit up
to dz0 below the stated lid, and a ramp that BEGINS at or above that node
leaves the source above it with no output level to write.  A ramp whose top
passes the last node while its base does not is well posed and stays
accepted.

The arms below build a synthetic two-source stack in tmp_path with the
converted-source writer of test_planner_blend (one writer for the file
layout), run the built `merge_wind`, and read its exit status and stdout.
Every arm SKIPs when no binary is present: locate it with WARMX_SRC=<tree>/src
or build it in the repository tree.

Suites run through skill/stages/develop/scripts/checks.sh suites assimilation
on a compute node; on a login node one file at a time, from the stage directory:
    $WARMX_PYTHON -I -m pytest -q -p no:cacheprovider tests/<file>
($WARMX_PYTHON: the stage's interpreter, named by the site profile).
"""
import os
import subprocess

import numpy as np
import pytest

from test_planner_blend import write_source
import wind_file as wf

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
SRC = os.environ.get("WARMX_SRC") or os.path.join(REPO, "src")
MERGE_WIND = os.path.join(SRC, "merge_wind")

needs_merge_wind = pytest.mark.skipif(
    not os.access(MERGE_WIND, os.X_OK),
    reason=f"merge_wind binary absent at {MERGE_WIND} (set WARMX_SRC)")


# --------------------------------------------------------------- synthetic
COMPOSITION = [("-1000.0", "1.4", "287.0"), ("30000.0", "1.39", "286.0")]
STATED = {"g0": "9.81", "reff": "1.0E+22"}
PROVENANCE = {"when": "2025-06-25T17:00", "f107": "116.9"}


#: the pressure anchor of every deck: ref_p Pa at the height of source-1 level ref_k
ANCHOR = ("ref_p 100000", "ref_k 1")


def column_file(d, name="column.neutral", composition=COMPOSITION,
                gravity=STATED, provenance=PROVENANCE):
    """The composition column merge_wind reads: a column-form file of the
    specification, written by wind_file.py's writer (static u v T rows the
    tool does not read)."""
    return wf.write_column(
        os.path.join(d, name), composition,
        static=(("z", "u", "v", "T"), [("0.0", "0.0", "0.0", "288.0"),
                                       ("30000.0", "0.0", "0.0", "220.0")]),
        provenance=provenance, gravity=gravity)


def two_sources(d, n3=13, z_lo=(0.0, 12000.0), z_hi=(8000.0, 20000.0)):
    """A single-column, single-frame two-source stack: `low` then `high`.

    Each source carries u/v/T on its own uniform ladder over the stated
    range, ascending, with the same x/y/t lattice so no horizontal or
    temporal interpolation is involved.  The fields are linear in height
    (u = v = off + 1e-3 z, T = 280 K - 4 K/km), which keeps the merged
    product finite, its integrated pressure positive and the arithmetic
    uninteresting: these arms test the geometry gate, not the blend.
    """
    for name, (zb, zt), off in (("low", z_lo, 0.0), ("high", z_hi, 10.0)):
        z = [zb + (zt - zb) * k / (n3 - 1) for k in range(n3)]
        data = [[[[[off + 1.0e-3 * zk]] for zk in z] for _ in range(2)]
                + [[[[280.0 - 4.0e-3 * zk]] for zk in z]]]
        write_source(d, name, (1, 1, n3, 3, 1), False, z, data=data)
    column_file(d)


def thermal_sources(d, n3=13, p=None):
    """The two-source stack with a temperature of the atmosphere's order
    (280 K at the ground, -4 K/km), so the built lattice is a valid file:
    u = 10 + 1e-3 z (+5 m/s on the upper source), v = 2 + 1e-4 z; with `p`
    the sources carry a fourth field, the pressure p Pa at every node."""
    for name, (zb, zt), off in (("low", (0.0, 12000.0), 0.0),
                                ("high", (8000.0, 20000.0), 5.0)):
        z = [zb + (zt - zb) * k / (n3 - 1) for k in range(n3)]
        fields = [[[[10.0 + off + 1.0e-3 * zk]] for zk in z],
                  [[[2.0 + 1.0e-4 * zk]] for zk in z],
                  [[[280.0 - 4.0e-3 * zk]] for zk in z]]
        if p is not None:
            fields.append([[[p]] for zk in z])
        write_source(d, name, (1, 1, n3, len(fields), 1), False, z,
                     fields=("u", "v", "t", "p")[:len(fields)], data=[fields])


def merge_inp(d, z_blend_m, dz_blend_m, zo0=0.0, zo1=20000.0, dz0=1000.0,
              sources=("low", "high"), extra=(), n_fields=3, anchor=ANCHOR):
    """merge_wind.inp: the output ladder, the seams, the sources and the
    pressure anchor `anchor` (ref_p 1e5 Pa at source-1 level 1)."""
    lines = [f"zo0 {zo0:g}", f"zo1 {zo1:g}", f"dz0 {dz0:g}",
             f"n_fields {n_fields}", "n_smooth_x 0", "n_smooth_y 0", "n_smooth_z 0",
             "ref_itime 0"] + list(anchor)
    for i, (zb, dzb) in enumerate(zip(z_blend_m, dz_blend_m), 1):
        lines += [f"z_blend{i} {zb:g}", f"dz_blend{i} {dzb:g}"]
    lines += ["dat_names " + " ".join(sources), "casename synthetic"]
    lines += list(extra)
    with open(os.path.join(d, "merge_wind.inp"), "w") as f:
        f.write("\n".join(lines) + "\n")


def run_merge(d):
    p = subprocess.run([MERGE_WIND], cwd=d, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)
    return p.returncode, p.stdout.decode("utf-8", "replace")


PROV = ("prov_when 2025-06-25T00:00", "prov_f107 116.9")


# ------------------------------------------------- the lattice it builds
@needs_merge_wind
def test_lattice_from_column_file(tmp_path):
    """The built lattice carries the column's composition, gravity and
    provenance tokens unchanged in its preamble, the frame-1 epoch of the
    deck keys in its 240-byte block, and a pressure block anchored at ref_p."""
    d = str(tmp_path)
    thermal_sources(d)
    column_file(d)
    merge_inp(d, [10000.0], [2000.0], extra=PROV)
    rc, out = run_merge(d)
    assert rc == 0, out
    nf = wf.read_neutral(os.path.join(d, "background.neutral"))
    assert nf.form == "lattice"
    assert nf.composition["tokens"] == [list(r) for r in COMPOSITION]
    assert nf.gravity["law"] == "stated"
    assert nf.gravity["tokens"] == ("9.81", "1.0E+22")
    assert nf.provenance == PROVENANCE
    raw = open(os.path.join(d, "background.neutral"), "rb").read()
    assert raw.startswith(b"#neutral lattice hdr=%08d\n" % nf.hdr)
    assert raw[nf.hdr - 240:nf.hdr] == nf.block
    bt = nf.block_tokens
    assert (bt["Nxwind"], bt["Nywind"], bt["Nzwind"], bt["Ntwind"]) == \
        (1, 1, 21, 1)
    assert bt["pressure"] == 1 and bt["i_grid"] == -1
    assert (bt["when_date"], bt["when_ut_s"]) == (20250625, 0)
    assert bt["f107"] == 116.9
    assert nf.variables == ["U", "V", "T", "p"]
    p = nf.body[0, 3, :, 0, 0]
    assert abs(p[0] / 1.0e5 - 1.0) < 1.0e-6
    assert all(p[k + 1] < p[k] for k in range(len(p) - 1))
    t = nf.body[0, 2, :, 0, 0]
    assert abs(t[0] - 280.0) < 1.0e-4 and abs(t[-1] - 200.0) < 1.0e-4


@needs_merge_wind
def test_zero_law_column_gives_uniform_pressure(tmp_path):
    """Under the zero law of the column (#gravity g0=0) the hydrostatic
    block is ref_p at every node, exactly, and the preamble states g0=0."""
    d = str(tmp_path)
    thermal_sources(d)
    column_file(d, composition=[("0.0", "1.4", "287.0")],
                gravity={"g0": "0"}, provenance=None)
    merge_inp(d, [10000.0], [2000.0], extra=PROV)
    rc, out = run_merge(d)
    assert rc == 0, out
    nf = wf.read_neutral(os.path.join(d, "background.neutral"))
    assert nf.gravity["law"] == "zero"
    assert b"#gravity g0=0\n" in nf.preamble
    assert not nf.provenance
    assert (nf.body[0, 3, :, 0, 0] == 1.0e5).all()


# ------------------------------------------------ the source of the p block
def build(d, n_fields, extra, p=None):
    """The lattice merge_wind builds in the new directory `d` from the
    thermal stack (with `p`, sources of four fields) at `n_fields`."""
    os.mkdir(d)
    thermal_sources(d, p=p)
    column_file(d)
    merge_inp(d, [10000.0], [2000.0], extra=PROV + tuple(extra), n_fields=n_fields)
    rc, out = run_merge(d)
    assert rc == 0, out
    return wf.read_neutral(os.path.join(d, "background.neutral"))


@needs_merge_wind
def test_the_sources_pressure_or_the_integration(tmp_path):
    """n_fields 4 with i_hydrostatic 0 writes the sources' p (5e4 Pa at every
    node, a value no integration from ref_p = 1e5 Pa gives); n_fields 4 with
    i_hydrostatic 1 integrates p from the anchor in place of the sources' p,
    and its four blocks equal those of n_fields 3 on the same u, v and T."""
    own = build(str(tmp_path / "own"), 4, ["i_hydrostatic 0"], p=5.0e4)
    assert own.variables == ["U", "V", "T", "p"]
    assert (own.stored[0, 3] == 5.0e4).all()
    tool = build(str(tmp_path / "tool"), 4, ["i_hydrostatic 1"], p=5.0e4)
    three = build(str(tmp_path / "three"), 3, [])
    assert abs(tool.body[0, 3, 0, 0, 0] / 1.0e5 - 1.0) < 1.0e-6
    assert (np.asarray(tool.stored) == np.asarray(three.stored)).all()
    assert (np.asarray(tool.stored[:, :3]) == np.asarray(own.stored[:, :3])).all()


@needs_merge_wind
@pytest.mark.parametrize("n_fields", [1, 2, 5])
def test_n_fields_outside_three_and_four_refused(tmp_path, n_fields):
    """A lattice carries U, V, T and p: n_fields other than 3 or 4 stops
    before the required inputs are checked (this deck states no anchor)."""
    d = str(tmp_path)
    thermal_sources(d)
    column_file(d)
    merge_inp(d, [10000.0], [2000.0], n_fields=n_fields, anchor=())
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "is outside 3..4 (3-u/v/T, 4-u/v/T/p): a lattice carries U, V, T" in out, out
    assert "Required input" not in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral")), out


@needs_merge_wind
@pytest.mark.parametrize("key", ["ref_p", "ref_k"])
def test_an_integration_without_its_anchor_refused(tmp_path, key):
    """Whenever the tool integrates p, ref_p and ref_k are required inputs
    with no default: a deck that omits one stops naming it."""
    d = str(tmp_path)
    thermal_sources(d)
    column_file(d)
    merge_inp(d, [10000.0], [2000.0],
              anchor=[a for a in ANCHOR if not a.startswith(key + " ")])
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "Required input %s is missing" % key in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral")), out


@needs_merge_wind
def test_column_named_by_key(tmp_path):
    """The key `column` names the composition input; its file, not
    column.neutral, is read."""
    d = str(tmp_path)
    thermal_sources(d)
    column_file(d, name="msis.neutral",
                composition=[("0.0", "1.4", "287.0")], gravity=None)
    merge_inp(d, [10000.0], [2000.0], extra=("column msis.neutral",))
    rc, out = run_merge(d)
    assert rc == 0, out
    nf = wf.read_neutral(os.path.join(d, "background.neutral"))
    assert nf.composition["tokens"] == [["0.0", "1.4", "287.0"]]
    assert nf.gravity["law"] == "default"
    assert b"#gravity" not in nf.preamble


@needs_merge_wind
def test_missing_column_refused(tmp_path):
    """No column file: the reader's located stop names it, nothing is
    written."""
    d = str(tmp_path)
    thermal_sources(d)
    merge_inp(d, [10000.0], [2000.0])
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "ERROR: column.neutral: (file): rule absent" in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral")), out


@needs_merge_wind
def test_lattice_as_column_refused(tmp_path):
    """A lattice-form file named as the composition column is refused at
    its line 1."""
    d = str(tmp_path)
    thermal_sources(d)
    merge_inp(d, [10000.0], [2000.0])
    assert run_merge_with_column(d)[0] == 0
    os.replace(os.path.join(d, "background.neutral"),
               os.path.join(d, "column.neutral"))
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "ERROR: column.neutral: line 1:" in out, out
    assert "column-form" in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral")), out


def run_merge_with_column(d):
    column_file(d)
    return run_merge(d)


@needs_merge_wind
def test_range_outside_f72_refused(tmp_path):
    """A longitude range the block's f7.2 field cannot hold (above 9999.99
    after the source's branch is chosen) stops the writer; no file is
    written with a block that misstates its axes."""
    d = str(tmp_path)
    n3 = 13
    z = [20000.0 * k / (n3 - 1) for k in range(n3)]
    data = [[[[10.0 + 1.0e-3 * zk] * 2] for zk in z],
            [[[2.0] * 2] for zk in z],
            [[[280.0 - 4.0e-3 * zk] * 2] for zk in z]]
    write_source(d, "low", (2, 1, n3, 3, 1), False, z, data=[data],
                 x=[20000.0, 20001.0])
    column_file(d)
    merge_inp(d, [], [], sources=("low",))
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "does not fit the f7.2 field" in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral")), out


# ------------------------------------------------------------------ arms
@needs_merge_wind
def test_valid_seam_builds(tmp_path):
    """The reference geometry: one seam at 10 +/- 2 km inside a 0-20 km lid."""
    d = str(tmp_path)
    two_sources(d)
    merge_inp(d, [10000.0], [2000.0])
    rc, out = run_merge(d)
    assert rc == 0, out
    assert "Error" not in out, out
    assert os.path.getsize(os.path.join(d, "background.neutral")) > 0


@needs_merge_wind
def test_single_source_no_seam(tmp_path):
    """One source: no seam to validate, and the end-of-stack sentinel
    (dz = 0, no ramp) writes the whole ladder from it."""
    d = str(tmp_path)
    two_sources(d, z_lo=(0.0, 20000.0))
    merge_inp(d, [], [], sources=("low",))
    rc, out = run_merge(d)
    assert rc == 0, out
    assert "Error" not in out, out
    assert os.path.getsize(os.path.join(d, "background.neutral")) > 0


@needs_merge_wind
def test_seam_above_lid_refused(tmp_path):
    """A ramp whose top passes zo1 leaves the output ladder."""
    d = str(tmp_path)
    two_sources(d)
    merge_inp(d, [19000.0], [2000.0])
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "Error" in out and "z_blend1" in out, out
    assert "above the output lid" in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral")), out


@needs_merge_wind
def test_seam_below_base_refused(tmp_path):
    """A ramp whose base passes zo0 leaves the output ladder."""
    d = str(tmp_path)
    two_sources(d)
    merge_inp(d, [1000.0], [2000.0])
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "Error" in out and "z_blend1" in out, out
    assert "below the output base" in out, out


@needs_merge_wind
@pytest.mark.parametrize("dz", [0.0, -2000.0])
def test_non_positive_half_width_refused(tmp_path, dz):
    """dz_blend <= 0 is no ramp: refused rather than handed over abruptly."""
    d = str(tmp_path)
    two_sources(d)
    merge_inp(d, [10000.0], [dz])
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "Error" in out and "dz_blend1" in out, out
    assert "half-width must be positive" in out, out


@needs_merge_wind
def test_overlapping_ramps_refused(tmp_path):
    """Two seams whose ramps intersect: the upper hand-over would start
    inside the lower one, so the lower source is never fully present."""
    d = str(tmp_path)
    two_sources(d)
    two_sources(d)
    write_source(d, "mid", (1, 1, 13, 3, 1), False,
                 [4000.0 + 1000.0 * k for k in range(13)],
                 data=[[[[[5.0 + 1.0e-3 * (4000.0 + 1000.0 * k)]]
                         for k in range(13)] for _ in range(3)]])
    merge_inp(d, [8000.0, 12000.0], [3000.0, 3000.0],
              sources=("low", "mid", "high"))
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "Error" in out and "z_blend2" in out, out
    assert "overlaps the ramp of the seam below it" in out, out


@needs_merge_wind
def test_descending_seams_refused(tmp_path):
    """The seams must ascend with the source order."""
    d = str(tmp_path)
    two_sources(d)
    write_source(d, "mid", (1, 1, 13, 3, 1), False,
                 [4000.0 + 1000.0 * k for k in range(13)],
                 data=[[[[[5.0 + 1.0e-3 * (4000.0 + 1000.0 * k)]]
                         for k in range(13)] for _ in range(3)]])
    merge_inp(d, [14000.0, 6000.0], [1000.0, 1000.0],
              sources=("low", "mid", "high"))
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "Error" in out and "z_blend2" in out, out
    assert "must ascend" in out, out


@needs_merge_wind
def test_non_commensurate_lid_refused(tmp_path):
    """zo1 off the dz0 ladder: the realized top node sits below the lid, so
    a ramp that begins inside that last partial step drops the upper source.

    zo1 20500 with dz0 1000 gives nz_out = 21 and a top node at 20000; the
    seam 20300 +/- 100 passes the deck-key rule (its ramp lies in
    [0, 20500]) and is refused by the realized-ladder rule.
    """
    d = str(tmp_path)
    two_sources(d, z_hi=(8000.0, 20500.0))
    merge_inp(d, [20300.0], [100.0], zo1=20500.0, dz0=1000.0)
    rc, out = run_merge(d)
    assert rc != 0, out
    assert "Error" in out and "z_blend1" in out, out
    assert "last output node" in out, out
    assert "20000." in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral")), out


@needs_merge_wind
def test_ramp_straddling_last_node_accepted(tmp_path):
    """The companion of the arm above: a ramp whose TOP passes the last
    ladder node while its base does not is well posed and is accepted.

    Same non-commensurate lid, seam 19500 +/- 1000: the ramp spans
    [18500, 20500] and the nodes 19000..20000 inside it carry the genuine
    partial weights of their own heights.
    """
    d = str(tmp_path)
    two_sources(d, z_hi=(8000.0, 20500.0))
    merge_inp(d, [19500.0], [1000.0], zo1=20500.0, dz0=1000.0)
    rc, out = run_merge(d)
    assert rc == 0, out
    assert "Error" not in out, out
    assert "covers no output level" not in out, out
    assert os.path.getsize(os.path.join(d, "background.neutral")) > 0
