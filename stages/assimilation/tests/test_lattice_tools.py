"""stabilize_wind on background.neutral.

Recurring task: every change of src/tools/stabilize_wind.f or of the lattice writers
it uses (get_wind_header.f, neutral_file.f nf_preamble()) is held here.  The tool
reads the lattice form of background.neutral
(skill/stages/assimilation/reference/background-neutral.md) through
neutral_file.f nf_read() and writes the lattice form,
background.neutral_stable with the input's preamble and 240-byte block, and stops on
a column file and on a lattice that states the zero gravity law (its limiters divide
by g).

The inputs are small lattices written here with wind_file.py's writer from closed
forms of the node indices.  The expected values are those closed forms and the input's
own bytes.  Every arm SKIPs when the binary is absent: locate it with
WARMX_SRC=<tree>/src or build it in the repository tree (cd src; make stabilize_wind
after the site's module load).

Suites run through skill/stages/develop/scripts/checks.sh suites assimilation
on a compute node; on a login node one file at a time, from the stage directory:
    $WARMX_PYTHON -I -m pytest -q -p no:cacheprovider tests/<file>
($WARMX_PYTHON: the stage's interpreter, named by the site profile).
"""
import os
import subprocess

import numpy as np
import pytest

import wind_file as wf

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
SRC = os.environ.get("WARMX_SRC") or os.path.join(REPO, "src")
STABILIZE = os.path.join(SRC, "stabilize_wind")

needs_stabilize = pytest.mark.skipif(
    not os.access(STABILIZE, os.X_OK),
    reason=f"stabilize_wind binary absent at {STABILIZE} (set WARMX_SRC)")

COMPOSITION = [("-1000.0", "1.4", "287.0"), ("9000.0", "1.39", "286.5")]
NX, NY, NZ = 3, 2, 8


def lattice(d, nt=1, gravity=None, provenance=None):
    """A stable lattice (T falling 6 K/km, weak shear, p = 1e5 exp(-k/8) Pa) of
    NX x NY x NZ nodes on a uniform latitude-longitude block; every value a
    closed form of (i, j, k, n).  Returns the bytes written."""
    blk = wf.lattice_block("asym", -1,
                           (0.0, float(max(nt - 1, 1))), (NX, NY, NZ, nt),
                           ((170.0, 172.0), (-44.0, -43.0), (0.0, 7.0)),
                           when="2025-06-25T00:00", f107=116.9)
    hdr = wf.lattice_text(blk, COMPOSITION, provenance=provenance,
                          gravity=gravity)
    fr = np.zeros((nt, 4, NZ, NY, NX))
    for n in range(nt):
        for k in range(NZ):
            for j in range(NY):
                for i in range(NX):
                    fr[n, 0, k, j, i] = 1.0 + i + 10 * j + 0.5 * k + n
                    fr[n, 1, k, j, i] = -2.0 + 0.1 * i + 0.3 * k - n
                    fr[n, 2, k, j, i] = 280.0 - 6.0 * k + 0.25 * i + 0.5 * j + n
                    fr[n, 3, k, j, i] = 1.0e5 * np.exp(-k / 8.0)
    path = os.path.join(d, "background.neutral")
    wf.write_lattice(path, hdr, [], fr)
    return open(path, "rb").read()


def run(exe, d, *args):
    p = subprocess.run([exe] + list(args), cwd=d, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def balance_residual(nf, n, i, j):
    """The residual and its bound of the discrete hydrostatic relation that
    hydrostat_gen.f hydrostat_gen() leaves satisfied at the interior levels
    k = 2..Nz-1 of column (i, j), frame n, of a read lattice (0-based):

        p(k-1) - p(k+1) - dz(k) g(k) / (R(k) T(k)) p(k),

    dz(k) = 2 (zg(k) - zg(k-1)) on its face ladder zg(1) = z(1) + (z(2) -
    z(1))/2, zg(k) = 2 z(k) - zg(k-1); g(k) the file's stated law
    g0 (reff/(reff + z))**2 (neutral_file.f nf_gravity()); R(k) the
    composition at z(k) (wind_file.composition_at, the bits of the tool's
    neutral_file.f nf_gas()).  The tool's last downward pass sets each p(k-1)
    from p(k+1) and p(k) by that relation in binary64 after its convergence
    test (relative 1e-10), so the stored values break it by their float32
    rounding alone: at most half an ulp, 2**-24 relative, of each of the three
    terms.  The bound is that sum, with 1e-12 relative for the binary64
    evaluation here."""
    z = nf.coords["z"]
    nz = len(z)
    zg = np.empty(nz)
    zg[0] = z[0] + 0.5 * (z[1] - z[0])
    for k in range(1, nz):
        zg[k] = 2.0 * z[k] - zg[k - 1]
    g0, reff = nf.gravity["g0"], nf.gravity["reff"]
    _gam, r = wf.composition_at(nf, z)
    t = np.asarray(nf.stored[n, 2, :, j, i], dtype=np.float64)
    p = np.asarray(nf.stored[n, 3, :, j, i], dtype=np.float64)
    res, bound = [], []
    for k in range(1, nz - 1):
        c = 2.0 * (zg[k] - zg[k - 1]) * (g0 * (reff / (reff + z[k])) ** 2 / r[k]) / t[k]
        res.append(p[k - 1] - p[k + 1] - c * p[k])
        bound.append(2.0 ** -24 * (p[k - 1] + p[k + 1] + c * p[k]) + 1.0e-12 * p[k - 1])
    return np.array(res), np.array(bound)


# ------------------------------------------------------------ stabilize_wind
@needs_stabilize
def test_stable_lattice_round_trips(tmp_path):
    """A lattice no limiter touches is written back with the bytes the tool
    keeps: the preamble's tokens, the 240-byte block, U, V and T of every
    frame and the bottom-level p, its anchor.  The tool re-integrates p above
    it against the file's gas and law (a lattice of six or more levels):
    every column of every frame then satisfies the tool's discrete
    hydrostatic relation to its float32 rounding (balance_residual), which
    the input's p does not."""
    d = str(tmp_path)
    raw = lattice(d, nt=2, gravity={"g0": "9.81", "reff": "1.0E+22"},
                  provenance={"when": "2025-06-25T17:00"})
    rc, out = run(STABILIZE, d)
    assert rc == 0, out
    assert "the composition and the gravity law of background.neutral" in out
    assert "Columns re-integrated" in out, out
    a = wf.read_neutral(os.path.join(d, "background.neutral"))
    b = wf.read_neutral(os.path.join(d, "background.neutral_stable"))
    new = open(os.path.join(d, "background.neutral_stable"), "rb").read()
    assert len(new) == len(raw) and new[:a.body_offset] == raw[:a.body_offset]
    kept = np.asarray(a.stored[:, :3]).tobytes()
    assert np.asarray(b.stored[:, :3]).tobytes() == kept
    anchor = np.asarray(a.stored[:, 3, 0]).tobytes()
    assert np.asarray(b.stored[:, 3, 0]).tobytes() == anchor
    for n in range(2):
        for j in range(NY):
            for i in range(NX):
                res, bound = balance_residual(b, n, i, j)
                assert (np.abs(res) <= bound).all(), (n, i, j, res, bound)
                res0, bound0 = balance_residual(a, n, i, j)
                assert (np.abs(res0) > bound0).any(), (n, i, j)


@needs_stabilize
def test_ax_extends_x_and_keeps_preamble(tmp_path):
    """-ax regenerates the 240-byte block for the extended x axis; the
    preamble is the input's."""
    d = str(tmp_path)
    lattice(d, gravity={"g0": "9.81", "reff": "1.0E+22"})
    rc, out = run(STABILIZE, d, "-ax", "168", "174")
    assert rc == 0, out
    a = wf.read_neutral(os.path.join(d, "background.neutral"))
    b = wf.read_neutral(os.path.join(d, "background.neutral_stable"))
    assert b.preamble[30:] == a.preamble[30:]
    assert b.block_tokens["Nxwind"] == 7
    assert b.block_tokens["x_range"] == (168.0, 174.0)
    assert b.body.shape == (1, 4, NZ, NY, 7)


@needs_stabilize
def test_column_form_refused(tmp_path):
    d = str(tmp_path)
    wf.write_column(os.path.join(d, "background.neutral"), COMPOSITION,
                    static=(("z", "u", "v", "T"),
                            [("0.0", "0.0", "0.0", "288.0"),
                             ("9000.0", "0.0", "0.0", "230.0")]))
    rc, out = run(STABILIZE, d)
    assert rc != 0, out
    assert "ERROR: background.neutral: line 1:" in out, out
    assert "column form" in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral_stable"))


@pytest.mark.parametrize("provenance,line", [(None, 2),
                                             ({"when": "2025-06-25T17:00"}, 3)])
@needs_stabilize
def test_zero_law_refused(tmp_path, provenance, line):
    """The zero law stops the tool at the #gravity line (its limiters
    divide by g)."""
    d = str(tmp_path)
    lattice(d, gravity={"g0": "0"}, provenance=provenance)
    rc, out = run(STABILIZE, d)
    assert rc != 0, out
    assert f"ERROR: background.neutral: line {line}:" in out, out
    assert "zero gravity law" in out, out
    assert not os.path.exists(os.path.join(d, "background.neutral_stable"))
