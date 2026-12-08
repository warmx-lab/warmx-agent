"""The periodic node lattice of a terrain mesh is EXACT (issues #379, #384).

On a periodic lateral direction the two boundary node rows of ``zb`` in
``grid.dat`` are ONE row of the node lattice: node ``Nx+1`` is node 1 in x,
node ``Ny+1`` is node 1 in y.  The written mesh IS the geometry the run
integrates, so ``grid_metrics.f metrics3()`` applies no correction and carries
no tolerance -- it compares the two rows and refuses the mesh on ANY
difference, naming the largest residual and its location.  The lattice is
therefore a property the GENERATOR must deliver, with ``i_periodic_x 1`` in x
and ``i_periodic_y 1`` or, over an elevation data set, ``i_y_uniform 1`` in y,
and the offline checks must say so before a run reaches the refusal:

  * ``check_grid_inp.py`` makes the missing key an ERROR in BOTH
    directions, unconditionally, when a solver deck beside grid.inp wraps
    that direction (the pre-#384 x branch was a WARN, on the premise that the
    solver folded a residual into the mean itself); an edge taper is no
    exemption, because a taper that already reaches the edge altitude on both
    boundary rows leaves the generator key a bitwise no-op, so the strict rule
    costs a correct deck nothing;
  * ``gen_mesh.py`` resolves the intent key ``terrain.periodic_x`` to the
    mechanism ``i_periodic_x 1``, as ``terrain.periodic_y`` resolves to
    ``i_y_uniform 1``, and refuses a spec that states an intent with the
    opposite mechanism;
  * ``check_grid_lattice.py`` measures the BUILT mesh, since the deck checkers
    see only the decks: an archived ``grid.dat`` can be cleared, or condemned,
    before a batch job is queued;
  * every shipped terrain example whose solver deck wraps x carries the key,
    so the example's mesh recipe produces a mesh the solver accepts.

The last arm is the one that would have caught the ALO2D class: its drape left
6.37 cm at the wrap, which the historical fold absorbed silently.

The ``metrics3`` arm reads the Fortran source rather than running the solver
(no MPI in this suite): it holds the routine to the exact test and to the
absence of the fold assignment, which is what makes the written mesh
authoritative.  No fixture data: every deck is written to pytest's tmp_path.
"""
import json
import os
import re
import subprocess
import sys

SCRIPTS = os.path.normpath(os.path.join(os.path.dirname(__file__),
                                        "..", "scripts"))
REPO = os.path.normpath(os.path.join(SCRIPTS, "..", "..", "..", ".."))
EXAMPLES = os.path.join(REPO, "skill", "examples")
POSTPROCESS = os.path.join(REPO, "skill", "stages", "postprocess", "scripts")
sys.path.insert(0, POSTPROCESS)

import grid_io                                             # noqa: E402
import src_tree                                            # noqa: E402  (conftest.py)

GEN = os.path.join(SCRIPTS, "gen_mesh.py")
CHECK = os.path.join(SCRIPTS, "check_grid_inp.py")


# --------------------------------------------------------------- helpers

def _stage(tmp_path, mesh_keys=(), deck_keys=()):
    """A terrain grid.inp and an optional solver deck (i_grid 2)."""
    d = tmp_path / "case"
    d.mkdir(exist_ok=True)
    lines = ["Nx 128", "Ny 4", "Nz 96", "xL 1.0e5", "yL 4000.0", "z0 0.0",
             "z1 4.0e4", "i_grid 2", "lat_ref -30.25",
             "lon_ref -70.74"] + list(mesh_keys)
    (d / "grid.inp").write_text("\n".join(lines) + "\n")
    if deck_keys:
        (d / "warmx.inp").write_text("\n".join(["i_grid 2"] + list(deck_keys))
                                     + "\n")
    return d


def _run_check(mesh_dir):
    r = subprocess.run([sys.executable, CHECK,
                        str(mesh_dir / "grid.inp")],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stdout.decode()


def _metrics3():
    """The body of metrics3() up to the metric-plane loops, with each
    character constant that a '//' concatenation continues on the next
    fixed-form line joined into one literal."""
    txt = open(src_tree.path("grid_metrics.f")).read()
    i = txt.index("=== metrics3 ===")
    j = txt.index("The grid metrics: the interior formula", i)
    return re.sub(r"'\s*//\s*\n {5}\S\s*'", "", txt[i:j])


def _terrain_keys(path):
    keys = {}
    for line in open(path).read().splitlines():
        s = line.strip()
        if not s:
            break                        # the blank line ends the keyword block
        if s.startswith("#"):
            continue
        tok = s.split()
        keys[tok[0]] = tok[1] if len(tok) > 1 else ""
    return keys


# --------------------------------------------------- the solver's policy

def test_metrics3_tests_the_two_rows_exactly():
    """Both directions are compared with .ne. -- no tolerance, no epsilon --
    so a residual of any size is refused."""
    body = _metrics3()
    assert "if( zb(1,j) .ne. zb(Nxp1,j) ) then" in body
    assert "if( zb(i,1) .ne. zb(i,Nyp1) ) then" in body
    assert "dzg(1)" not in body, (
        "metrics3 still scales the wrap residual by the first cell height: "
        "the periodic lattice carries no tolerance (issue #384)")


def test_metrics3_does_not_write_the_boundary_rows():
    """The fold is gone: metrics3 never assigns zb, so the written grid.dat is
    the geometry every consumer of zb reads."""
    body = _metrics3()
    for asn in ("zb(1   ,j) =", "zb(Nxp1,j) =", "zb(i,1   ) =",
                "zb(i,Nyp1) ="):
        assert asn not in body, "metrics3 still folds the wrap rows: " + asn
    assert "0.5*( zb(" not in body


def test_metrics3_refusal_names_the_generator_keys():
    """The refusal is actionable offline: it names the residual, its location
    and the generator key that writes the lattice -- in y both keys (issue
    #863: a terrain draped in y takes the row mean), the second with the one
    source that admits it (grid_generation refuses i_y_uniform under the
    Gaussian source).  i_periodic_x 1 applies to both sources."""
    body = _metrics3()
    assert "ERROR: the terrain of grid.dat is not periodic in " in body
    assert "'i_periodic_x 1'" in body
    assert ("'i_periodic_y 1 (a terrain draped in y) or, over an elevation "
            "data set, i_y_uniform 1'" in body), body
    assert "NOTE: the terrain node rows" not in body, (
        "the folded-into-their-mean NOTE has no meaning under the exact "
        "lattice policy (issue #384)")


# ------------------------------------------------- check_grid_inp.py

def test_wrapped_x_without_the_key_is_an_error(tmp_path):
    d = _stage(tmp_path, deck_keys=["Nx 128", "iubc_x1 5", "iubc_x2 5"])
    rc, out = _run_check(d)
    assert rc == 1, out
    assert "ERROR" in out and "i_periodic_x 1" in out
    assert "refuses any residual" in out


def test_wrapped_x_with_the_key_passes(tmp_path):
    d = _stage(tmp_path, mesh_keys=["i_periodic_x 1"],
               deck_keys=["Nx 128", "iubc_x1 5", "iubc_x2 5"])
    rc, out = _run_check(d)
    assert rc == 0, out
    assert "one node column at the x wrap" in out


def test_an_explicit_x_taper_is_still_an_error(tmp_path):
    """An explicit x taper is no exemption.  The deck states damp positions,
    but nothing here establishes that the mask saturates at the boundary
    columns (that needs a stated skirt of at least 2.5*width_x, which the
    checker cannot judge without the box), and where it does saturate the
    generator key is a bitwise no-op -- so the key is demanded either way."""
    d = _stage(tmp_path,
               mesh_keys=["width_x 50000.0", "x_damp0 -100000.0",
                          "x_damp1 100000.0"],
               deck_keys=["Nx 128", "iubc_x1 5", "iubc_x2 5"])
    rc, out = _run_check(d)
    assert rc == 1, out
    assert "ERROR" in out and "i_periodic_x 1" in out


def test_an_explicit_y_taper_is_still_an_error(tmp_path):
    """The same rule in y: the taper relaxation is gone in both directions."""
    d = _stage(tmp_path,
               mesh_keys=["width_y 50000.0", "y_damp0 -100000.0",
                          "y_damp1 100000.0"],
               deck_keys=["Nx 128", "Ny 4", "iubc_y1 5", "iubc_y2 5"])
    rc, out = _run_check(d)
    assert rc == 1, out
    assert "ERROR" in out and "i_y_uniform 1" in out


def test_a_non_wrapping_deck_raises_nothing_in_x(tmp_path):
    """The rule is cross-file: a wall or characteristic x needs no lattice."""
    d = _stage(tmp_path, deck_keys=["Nx 128", "iubc_x1 0", "iubc_x2 0"])
    rc, out = _run_check(d)
    assert rc == 0, out
    assert "i_periodic_x" not in out


def test_wrapped_y_without_the_key_is_still_an_error(tmp_path):
    """The y rule of issue #379 is unchanged by the x rule."""
    d = _stage(tmp_path,
               deck_keys=["Nx 128", "Ny 4", "iubc_y1 5", "iubc_y2 5"])
    rc, out = _run_check(d)
    assert rc == 1, out
    assert "i_y_uniform 1" in out


def test_wrapped_y_with_the_row_mean_passes(tmp_path):
    """The second y mechanism: i_periodic_y 1 sets the two boundary node rows
    to their mean and keeps the interior drape, so a terrain draped in y on a
    wrapped y passes without the extrusion."""
    d = _stage(tmp_path, mesh_keys=["i_y_uniform 0", "i_periodic_y 1"],
               deck_keys=["Nx 128", "Ny 4", "iubc_y1 5", "iubc_y2 5"])
    rc, out = _run_check(d)
    assert rc == 0, out
    assert "one node row at the y wrap" in out


def test_the_row_mean_is_a_switch(tmp_path):
    d = _stage(tmp_path, mesh_keys=["i_periodic_y 2"])
    rc, out = _run_check(d)
    assert rc == 1, out
    assert "i_periodic_y = 2 is invalid" in out


def test_grid_generation_reads_and_applies_the_row_mean():
    """The generator key exists, is validated as a switch and sets the two
    boundary node rows to their mean after the x wrap, so the four corner
    nodes take one value."""
    txt = open(src_tree.path("grid_topography.f")).read()
    assert "label(i)='i_periodic_y'" in txt
    assert "ERROR: i_periodic_y =" in txt
    i = txt.index("if( i_periodic_x .eq. 1 ) then")
    j = txt.index("if( i_periodic_y .eq. 1 ) then")
    assert i < j
    body = txt[j:txt.index("end if", txt.index("print *", j))]
    assert "zm_wrap = 0.5*( z_b(i,1) + z_b(i,Ny+1) )" in body
    assert "z_b(i,1   ) = zm_wrap" in body and "z_b(i,Ny+1) = zm_wrap" in body


# ------------------------------------------------------------- gen_mesh

def _gen(tmp_path, spec):
    p = tmp_path / "grid-choices.json"
    p.write_text(json.dumps(spec))
    out = tmp_path / "run"
    out.mkdir(exist_ok=True)
    r = subprocess.run([sys.executable, GEN, str(p), "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r, out


BASE = {"Nx": 128, "Ny": 1, "Nz": 96,
        "xL": 1.0e5, "yL": 250.0, "z0": 0.0, "z1": 4.0e4, "i_grid": 2,
        "terrain": {"lat_ref": -30.25, "lon_ref": -70.74,
                    "i_dat_type": 0, "n_fit": 1, "rot_coords": 0.0}}


def _spec(**ter):
    s = json.loads(json.dumps(BASE))
    s["terrain"].update(ter)
    return s


def test_the_periodic_x_intent_resolves_to_the_mechanism(tmp_path):
    r, out = _gen(tmp_path, _spec(periodic_x=True))
    assert r.returncode == 0, r.stderr.decode()
    assert _terrain_keys(out / "grid.inp")["i_periodic_x"] == "1"


def test_the_mechanism_may_be_given_directly(tmp_path):
    r, out = _gen(tmp_path, _spec(i_periodic_x=1))
    assert r.returncode == 0, r.stderr.decode()
    assert _terrain_keys(out / "grid.inp")["i_periodic_x"] == "1"


def test_the_intent_and_the_opposite_mechanism_are_refused(tmp_path):
    r, _ = _gen(tmp_path, _spec(periodic_x=True, i_periodic_x=0))
    assert r.returncode == 3, r.stdout.decode()
    assert "contradicts" in r.stderr.decode()


def test_the_periodic_y_intent_takes_the_row_mean_when_stated(tmp_path):
    """periodic_y with i_periodic_y 1 keeps the drape: the extrusion is not
    forced, the row mean is written."""
    r, out = _gen(tmp_path, _spec(periodic_y=True, i_periodic_y=1))
    assert r.returncode == 0, r.stderr.decode()
    keys = _terrain_keys(out / "grid.inp")
    assert keys["i_periodic_y"] == "1"
    assert keys.get("i_y_uniform", "0") == "0"


def test_the_periodic_y_intent_alone_still_extrudes(tmp_path):
    r, out = _gen(tmp_path, _spec(periodic_y=True))
    assert r.returncode == 0, r.stderr.decode()
    keys = _terrain_keys(out / "grid.inp")
    assert keys["i_y_uniform"] == "1" and "i_periodic_y" not in keys


def test_no_intent_omits_the_line(tmp_path):
    """The generator never guesses the lattice: with no intent the key is
    absent and grid_generation's own default (0) applies."""
    r, out = _gen(tmp_path, _spec())
    assert r.returncode == 0, r.stderr.decode()
    assert "i_periodic_x" not in _terrain_keys(out / "grid.inp")


# ------------------------------------------------- the shipped examples

def _deck_wraps_x(path):
    for line in open(path, errors="replace").read().splitlines():
        tok = line.split()
        if len(tok) > 1 and tok[0] in ("iubc_x1", "iubc_x2"):
            try:
                if int(float(tok[1])) == 5:
                    return True
            except ValueError:
                pass
    return False


def _is_terrain(path):
    return _terrain_keys(path).get("i_grid") == "2"


def test_every_terrain_example_of_a_wrapped_deck_states_the_key():
    """A shipped example is a mesh RECIPE: if any of its solver decks wraps x,
    its terrain grid.inp must carry i_periodic_x 1, or the mesh the recipe
    builds is refused at start-up (issue #384)."""
    checked = []
    for name in sorted(os.listdir(EXAMPLES)):
        mesh = os.path.join(EXAMPLES, name, "grid.inp")
        if not os.path.isfile(mesh) or not _is_terrain(mesh):
            continue
        decks = []
        for root, _dirs, files in os.walk(os.path.join(EXAMPLES, name)):
            decks += [os.path.join(root, f) for f in files
                      if f == "warmx.inp"]
        if not any(_deck_wraps_x(d) for d in decks):
            continue
        keys = _terrain_keys(mesh)
        assert keys.get("i_periodic_x") == "1", (
            "%s: a solver deck of this example wraps x, so its "
            "grid.inp needs i_periodic_x 1 (issue #384)" % name)
        checked.append(name)
    assert checked, "no wrapped-x terrain example was found to check"


# ----------------------------------------------- check_grid_lattice.py

def _mesh(tmp_path, nx, ny, nz, zb, header=None):
    """Write a minimal terrain grid.dat through grid_io.write_mesh: the header
    record (None: the generation-1 record of the counts; b"": none), then the
    node arrays in the solver's own order (x, y, z, zb Fortran-ordered)."""
    import numpy as np
    p = tmp_path / "grid.dat"
    x, y, z = (np.arange(n + 1, dtype=np.float64) for n in (nx, ny, nz))
    grid_io.write_mesh(str(p), x, y, z,
                       zb=None if zb is None else np.asarray(zb, dtype=np.float64),
                       header=header)
    return p


def _run_lattice(mesh, extra=()):
    r = subprocess.run([sys.executable,
                        os.path.join(SCRIPTS, "check_grid_lattice.py"),
                        str(mesh)] + list(extra),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stdout.decode() + r.stderr.decode()


def test_the_mesh_checker_refuses_a_residual_on_a_wrapped_direction(tmp_path):
    zb = [[0.0, 1.0, 2.0, 0.02], [0.0, 1.0, 2.0, 0.02]]      # zb(1,:) != zb(4,:)
    mesh = _mesh(tmp_path, 3, 1, 2, zb)
    (tmp_path / "warmx.inp").write_text("Nx 3\niubc_x1 5\niubc_x2 5\n")
    rc, out = _run_lattice(mesh)
    assert rc == 1, out
    assert "ERROR" in out and "2.000000e-02" in out
    assert "i_periodic_x 1" in out


def test_the_mesh_checker_passes_an_exact_lattice(tmp_path):
    zb = [[0.0, 1.0, 2.0, 0.0], [0.0, 1.0, 2.0, 0.0]]
    mesh = _mesh(tmp_path, 3, 1, 2, zb)
    (tmp_path / "warmx.inp").write_text("Nx 3\niubc_x1 5\niubc_x2 5\n")
    rc, out = _run_lattice(mesh)
    assert rc == 0, out
    assert "bitwise equal" in out


def test_a_residual_off_a_wrapped_direction_is_advisory(tmp_path):
    """The rule is per direction: a wall x carries no lattice requirement."""
    zb = [[0.0, 1.0, 2.0, 0.02], [0.0, 1.0, 2.0, 0.02]]
    mesh = _mesh(tmp_path, 3, 1, 2, zb)
    (tmp_path / "warmx.inp").write_text("Nx 3\niubc_x1 0\niubc_x2 0\n")
    rc, out = _run_lattice(mesh)
    assert rc == 0, out
    assert "does not wrap x" in out


def test_the_mesh_checker_refuses_what_the_solver_refuses(tmp_path):
    """The mesh is read as the solver reads it (grid_io.read_mesh at i_grid 2):
    a file without the header record, and a Cartesian mesh, are refused."""
    zb = [[0.0, 1.0, 2.0, 0.02], [0.0, 1.0, 2.0, 0.02]]
    rc, out = _run_lattice(_mesh(tmp_path, 3, 1, 2, zb, header=b""))
    assert rc == 2 and "no header record" in out, out
    rc, out = _run_lattice(_mesh(tmp_path, 3, 1, 2, None))
    assert rc == 2 and "i_grid 1" in out, out


def test_the_mesh_checker_reports_the_y_wrap_too(tmp_path):
    zb = [[0.0, 1.0, 2.0, 0.0],
          [0.0, 1.0, 2.0, 0.0],
          [0.0, 1.0, 2.001, 0.0]]                   # zb(:,1) != zb(:,3)
    mesh = _mesh(tmp_path, 3, 2, 2, zb)
    (tmp_path / "warmx.inp").write_text("Nx 3\nNy 2\niubc_y1 5\niubc_y2 5\n")
    rc, out = _run_lattice(mesh)
    assert rc == 1, out
    assert "at i = 3" in out
    assert ("i_periodic_y 1 (a terrain draped in y) or, over an elevation "
            "data set, i_y_uniform 1" in out), out
