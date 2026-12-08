"""grid_generation writes a mesh of the deep spherical shell (i_coord 1) with its frame
in a generation-3 header, and every planar mesh as before.

Recurring task served: any edit of the shell path of the mesh program
(grid_generation.f ggen_shell_frame(), ggen_shell_nodes(), the writing of grid.dat), of
the key classes that admit the shell keys (grid_keys.f gkey_check_class(), the label
blocks of grid_generation.f and grid_topography.f), of the generation-3 writer
(grid_hdr.f grid_hdr_write3()) or of check_grid_inp.py's mirror of the shell rules.  The program
compiled from the live source (gridgen_case.program) runs each deck in pytest's
tmp_path; the expectations are formed here from the documented record
(doc/source/user/grid_generation.rst; the header of grid_hdr.h), never from the
program's arithmetic:

  * a shell mesh at each pole kind opens with 643 header bytes: bytes 1 to 159 the
    base-box record the same box writes at i_coord 0, bytes 160 to 239 the line
    '# R_earth=' with the radius in f16.6, bytes 240 to 643 one blank-padded line
    '# coord= 1 pole= <p> lat_ref= .. R_earth= ..' (and at pole 3 pole_colat=,
    pole_lon=) whose values read back as the binary64 values the deck states, a
    newline at byte 643; the node lines follow at that offset, bitwise those of the
    planar mesh of the same box, and grid_io.py probes generation 3 and returns the
    same frame;
  * a planar deck that states i_coord 0 writes the bytes of the deck that omits it
    (generation 1 for the box and the Gaussian source);
  * grid_params.out echoes the shell keys where the shell is selected, and only
    i_coord where it is not;
  * node lines just inside the bounds of the frame (a y node near a pole of the
    frame, an x node near the longitude wrap) are admitted;
  * check_grid_inp.py and the program refuse the same shell decks (the refusals and
    their messages are rows of test_gridgen_refusals.py).

Without a Fortran compiler the module skips, naming the reason; under checks.sh on a
site whose file names WARMX_MODULES it fails instead (gridgen_case.program()).
"""
import os
import subprocess
import sys

import numpy as np
import pytest

import gridgen_case as gc
import grid_io

CHECKER = os.path.join(gc.SCRIPTS, "check_grid_inp.py")

BOX = {"Nx": 8, "Ny": 4, "Nz": 6, "x0": -16000.0, "x1": 16000.0, "y0": -4000.0,
       "y1": 4000.0, "z0": 0.0, "z1": 8000.0}
GEO = {"lat_ref": "-43.6", "lon_ref": "170.1", "R_earth": "6371000.0"}
POLES = {
    1: {},
    2: {"i_pole": 2, "rot_coords": "-20.25", "x_ref": "1500.0", "y_ref": "-250.5"},
    3: {"i_pole": 3, "pole_colat": "9.7", "pole_lon": "287.2"},
}
LEN1, LEN2, LEN3 = 159, 239, 643
KEYS = ["lat_ref", "lon_ref", "x_ref", "y_ref", "rot_coords", "R_earth"]


@pytest.fixture(scope="module")
def prog(tmp_path_factory):
    return gc.program(tmp_path_factory)


def shell_deck(pole, **extra):
    keys = dict(BOX, i_coord=1, **GEO)
    keys.update(POLES[pole])
    keys.update(extra)
    return gc.deck(keys)


def fourth_line_tokens(line):
    """[(keyword, value token)] of the fourth line, read here from its documented
    form: keyword tokens ending in '=' each followed by one value token."""
    tok = line.split()
    assert tok[0] == "#", line
    pairs = list(zip(tok[1::2], tok[2::2]))
    assert len(tok) % 2 == 1 and all(k.endswith("=") for k, _v in pairs), line
    return [(k[:-1], v) for k, v in pairs]


@pytest.mark.parametrize("pole", [1, 2, 3])
def test_a_shell_mesh_carries_its_frame_in_a_generation_3_header(prog, tmp_path, pole):
    r = gc.run(prog, tmp_path / "shell", shell_deck(pole))
    assert r.rc == 0, r.out[-3000:]
    assert "grid.dat header: generation 3" in r.out, r.out[-2000:]
    p = gc.run(prog, tmp_path / "planar", gc.deck(BOX))
    assert p.rc == 0, p.out[-3000:]
    raw = open(os.path.join(r.dir, "grid.dat"), "rb").read()
    flat = open(os.path.join(p.dir, "grid.dat"), "rb").read()
    n = (BOX["Nx"] + 1) + (BOX["Ny"] + 1) + (BOX["Nz"] + 1)
    assert len(raw) == LEN3 + 8 * n and len(flat) == LEN1 + 8 * n

    # bytes 1..239: the base-box record of the same box, then the radius line
    assert raw[:LEN1] == flat[:LEN1]
    want3 = ("# R_earth=%16.6f" % float(GEO["R_earth"])).ljust(LEN2 - LEN1 - 1) + "\n"
    assert raw[LEN1:LEN2].decode("ascii") == want3

    # bytes 240..643: the frame line
    line = raw[LEN2:LEN3].decode("ascii")
    assert line.startswith("# coord=") and line.endswith("\n"), line
    toks = fourth_line_tokens(line)
    names = ["coord", "pole"] + KEYS + (["pole_colat", "pole_lon"] if pole == 3 else [])
    assert [k for k, _v in toks] == names, toks
    stated = dict(GEO, x_ref="0.0", y_ref="0.0", rot_coords="0.0")
    stated.update({k: v for k, v in POLES[pole].items() if k != "i_pole"})
    got = dict(toks)
    assert got["coord"] == "1" and got["pole"] == str(pole)
    for k in names[2:]:
        assert float(got[k]) == float(stated[k]), (k, got[k], stated[k])
    content = line[:-1].rstrip(" ")
    assert line[:-1] == content.ljust(LEN3 - LEN2 - 1)

    # the node lines at the probed offset, bitwise those of the planar box
    body = np.frombuffer(raw[LEN3:], dtype=np.float64)
    assert np.array_equal(body, np.frombuffer(flat[LEN1:], dtype=np.float64))

    # the postprocess reader: generation 3 and the same frame
    has, length, gen, _text = grid_io.probe_header(os.path.join(r.dir, "grid.dat"))
    assert (has, length, gen) == (True, LEN3, 3)
    m = gc.mesh(r)
    assert m.generation == 3 and m.header_len == LEN3
    assert m.frame["coord"] == 1 and m.frame["pole"] == pole
    for k in names[2:]:
        assert m.frame[k] == float(stated[k]), (k, m.frame[k])
    assert np.array_equal(m.x, gc.mesh(p).x) and np.array_equal(m.z, gc.mesh(p).z)


@pytest.mark.parametrize("deck", [
    gc.deck(BOX),
    gc.deck(BOX, {"i_grid": 2, "i_topo": 2, "gauss_height": 1000.0,
                  "gauss_width_x": 4000.0}),
], ids=["box", "gaussian"])
def test_a_planar_deck_stating_i_coord_0_writes_the_same_bytes(prog, tmp_path, deck):
    a = gc.run(prog, tmp_path / "a", deck)
    b = gc.run(prog, tmp_path / "b", deck + "i_coord 0\n")
    assert a.rc == 0 and b.rc == 0, a.out[-2000:] + b.out[-2000:]
    for f in ("grid.dat", "x_points.out", "y_points.out", "z_points.out"):
        assert (open(os.path.join(a.dir, f), "rb").read()
                == open(os.path.join(b.dir, f), "rb").read()), f
    assert "grid.dat header: generation 1" in a.out
    assert grid_io.probe_header(os.path.join(a.dir, "grid.dat"))[1:3] == (LEN1, 1)


def test_grid_params_echoes_the_shell_keys_where_the_shell_is_selected(prog, tmp_path):
    r = gc.run(prog, tmp_path / "s3", shell_deck(3))
    assert r.rc == 0, r.out[-2000:]
    p = gc.params(os.path.join(r.dir, "grid_params.out"))
    assert p["i_coord"][1] == () and float(p["i_coord"][0]) == 1
    assert p["i_pole"][1] == () and float(p["i_pole"][0]) == 3
    assert float(p["pole_colat"][0]) == 9.7 and float(p["pole_lon"][0]) == 287.2
    assert p["R_earth"][1] == () and float(p["R_earth"][0]) == 6371000.0
    assert p["x_ref"][1] == ("DEFAULT",) and p["rot_coords"][1] == ("DEFAULT",)
    for k in ("i_topo", "h_scale", "gauss_height", "data_path"):
        assert k not in p, k
    r = gc.run(prog, tmp_path / "s1", shell_deck(1))
    p = gc.params(os.path.join(r.dir, "grid_params.out"))
    assert p["i_pole"][1] == ("DEFAULT",) and "pole_colat" not in p
    r = gc.run(prog, tmp_path / "flat", gc.deck(BOX))
    p = gc.params(os.path.join(r.dir, "grid_params.out"))
    assert p["i_coord"] == (p["i_coord"][0], ("DEFAULT",))
    for k in ("i_pole", "pole_colat", "lat_ref", "R_earth"):
        assert k not in p, k


@pytest.mark.parametrize("pole,extra", [
    # pole 2: a y node 9.99e6 m of arc north of the reference, 89.84 deg
    (2, {"y0": 0.0, "y1": 9.99e6}),
    # pole 1 at 43.6 S: 14.4e6 m of x is 178.8 deg of frame longitude
    (1, {"x0": -14.4e6, "x1": 14.4e6}),
    # pole 3: the reference lies at -47.34 deg in the dipole frame; 4724 km of arc
    # south of it is -89.82 deg
    (3, {"y0": -4723989.0, "y1": 0.0}),
    # the lowest node 1 km above the centre of the sphere
    (1, {"z0": -6370000.0}),
], ids=["y-pole2", "x-pole1", "y-pole3", "z-radius"])
def test_node_lines_inside_the_bounds_of_the_frame_are_admitted(prog, tmp_path, pole,
                                                                extra):
    r = gc.run(prog, tmp_path / "in", shell_deck(pole, **extra))
    assert r.rc == 0, r.out[-2000:]
    assert os.path.isfile(os.path.join(r.dir, "grid.dat"))


AGREE = [
    ("pole1", shell_deck(1)),
    ("pole3", shell_deck(3)),
    ("i_coord_2", gc.deck(BOX, {"i_coord": 2})),
    ("terrain", gc.deck(BOX, {"i_coord": 1, "i_grid": 2, "i_topo": 2,
                              "gauss_height": 1.0, "gauss_width_x": 1.0}, GEO)),
    ("i_pole_planar", gc.deck(BOX, {"i_pole": 1})),
    ("pole_lon_pole2", shell_deck(2, pole_lon="1.0")),
    ("pole_colat_missing", gc.deck(BOX, {"i_coord": 1, "i_pole": 3,
                                         "pole_lon": 10.0}, GEO)),
    ("R_earth_missing", gc.deck(BOX, {"i_coord": 1, "lat_ref": 0.0, "lon_ref": 0.0})),
    ("rot_pole1", shell_deck(1, rot_coords="1.0")),
    ("rot_pole2", shell_deck(2, rot_coords="45.5")),
    ("pole_lon_360", shell_deck(3, pole_lon="360.0")),
    ("reference_at_pole", shell_deck(1, lat_ref="90.0")),
    ("lowest_radius", shell_deck(1, z0="-6371000.0")),
    ("y_pole3", shell_deck(3, y0="-4763989.0", y1="0.0")),
    ("x_wrap", shell_deck(1, x1="15.0e6")),
]


@pytest.mark.parametrize("name,deck", AGREE, ids=[a[0] for a in AGREE])
def test_the_checker_and_the_program_refuse_the_same_shell_decks(prog, tmp_path, name,
                                                                 deck):
    r = gc.run(prog, tmp_path / name, deck)
    assert r.rc in (0, 1), r.out[-2000:]
    c = subprocess.run([sys.executable, CHECKER, os.path.join(r.dir, "grid.inp")],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert c.returncode == r.rc, (name, r.out[-1500:], c.stdout.decode()[-1500:])
