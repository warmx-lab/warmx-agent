"""The grid.dat header record: three generations, ONE detector (issues #314, #779).

The header is a fixed-length ASCII record that precedes the binary node
payload, and its length is a FILE OFFSET: every reader must skip exactly as
many bytes as the record occupies, or it folds ASCII into the first node
coordinates.  Three generations exist:

  * generation 1 -- 159 bytes, the historical two-line record (newline at byte
    159), FROZEN so every archived mesh keeps a byte-identical header;
  * generation 2 -- 239 bytes: generation 1 VERBATIM plus an 80-byte third
    line ``'# R_earth=' f16.6`` (newline at byte 239) carrying the sphere the
    terrain was draped with.  ``grid_generation`` writes this under
    ``i_grid 2, i_topo 1``; every other planar mesh opens with generation 1
    (``n_fit 0``, no georeference);
  * generation 3 -- 643 bytes, a mesh of the shell kind only: generation 2 with
    the base-box values, then a 404-byte fourth line carrying the frame record
    (``# coord= 1 pole= <p> lat_ref= ...``, reals in ``ES24.16E2``, newline at
    byte 643).  The fixtures below build it from that statement of the format
    (grid_hdr.h, grid_hdr.f grid_hdr_write3()), not from the reader.

The Fortran authority for the lengths is ``grid_hdr.h``; the wire format
is ``grid_hdr.f``; and the Python mirror every offline reader imports is
``stages/postprocess/scripts/grid_io.py``.  This suite holds the mirror to the
Fortran (the last arm parses the include file) and exercises the detector on
synthesized files, because the failure mode it guards is silent: reading a
generation-2 mesh at the generation-1 offset produces plausible-looking node
coordinates rather than an error.

The probe itself is generic (it states what a file holds); the readers of a
mesh refuse a file without the record, as the solver does.  Every fixture is
written to pytest's tmp_path through grid_io.write_mesh(); no data files are
shipped.
"""
import os
import re
import struct
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
POSTPROCESS = os.path.normpath(os.path.join(HERE, "..", "..", "postprocess",
                                            "scripts"))
ASSIMILATION = os.path.normpath(os.path.join(HERE, "..", "..", "assimilation",
                                             "scripts"))
for _p in (POSTPROCESS, ASSIMILATION):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import grid_io                                            # noqa: E402
import src_tree                                           # noqa: E402  (conftest.py)

# the Fortran sources, located by base name; a test that reads one skips only
# where no source tree lies beside this skill/ copy, and fails where the tree
# lacks the file
NO_SRC = not src_tree.present()
needs_src = pytest.mark.skipif(NO_SRC, reason="no src/ beside this skill/ copy")
GRID_HDR_H = None                     # _fortran_lengths() reads src_tree's path


def _grid_hdr_f():
    """The text of grid_hdr.f."""
    return open(src_tree.path("grid_hdr.f"), errors="replace").read()


# ---------------------------------------------------------------------------
# fixture builders -- the EXACT legacy grammar, so a record built here is
# byte-compatible with one grid_hdr_write() produces
# ---------------------------------------------------------------------------

def gen1_record(i_dat_type=0, n_fit=1, rot=0.0, nx=4, ny=2, nz=3,
                lon_ref=-70.74, lat_ref=-30.25, x_ref=0.0, y_ref=0.0):
    """The generation-1 record as 159 ASCII bytes.

    grid_hdr.f format 110:
      '# i_dat_type= ' i1 '     n_fit= ' i1 '    rot=' f8.4
      '   Nx=' i5 '   Ny=' i5 '   Nz=' i5 1x <newline>
      '# lon_ref=' f9.4 '    lat_ref=' f9.4 '    x_ref=' f9.4 '    y_ref=' f9.4
    which is 157 characters; the writer then blank-pads and puts the newline at
    byte 159.
    """
    line1 = ("# i_dat_type= %1d     n_fit= %1d    rot=%8.4f"
             "   Nx=%5d   Ny=%5d   Nz=%5d " % (i_dat_type, n_fit, rot,
                                               nx, ny, nz))
    line2 = ("# lon_ref=%9.4f    lat_ref=%9.4f    x_ref=%9.4f    y_ref=%9.4f"
             % (lon_ref, lat_ref, x_ref, y_ref))
    rec = line1 + "\n" + line2
    assert len(rec) == 157, "legacy grammar is 157 chars, got %d" % len(rec)
    rec = rec.ljust(grid_io.HEADER_LEN - 1) + "\n"
    assert len(rec) == grid_io.HEADER_LEN
    return rec.encode("ascii")


def wide_gen1_record(i_dat_type=0, n_fit=1, rot=0.0, nx=4, ny=2, nz=3,
                     lon_ref=-70.74, lat_ref=-30.25, x_ref=-81000.0,
                     y_ref=0.0):
    """The generation-1 record in the WIDE grammar, as 159 ASCII bytes.

    grid_hdr.f format 111, written whenever the legacy render would overflow a
    fixed field to asterisks -- which the shipped IonoAMR terrain mesh does, at
    ``x_ref = -81000.0``, and the NZ2D mesh at ``x_ref = -3200.0`` (f9.4 stars
    below -1e3 m).  So the wide form is not a
    corner case: it is the grammar of every terrain mesh this repository ships,
    and a reader tested only against the legacy form is untested on them.

      '# i_dat_type=' i3 ' n_fit=' i2 ' rot=' f10.4
      ' Nx=' i6 ' Ny=' i6 ' Nz=' i6 1x <newline>
      '# lon_ref=' f12.6 ' lat_ref=' f12.6 ' x_ref=' f12.3 ' y_ref=' f12.3
    which is 153 characters; the writer then blank-pads and puts the newline at
    byte 159, exactly as it does for the legacy grammar.
    """
    line1 = ("# i_dat_type=%3d n_fit=%2d rot=%10.4f"
             " Nx=%6d Ny=%6d Nz=%6d " % (i_dat_type, n_fit, rot, nx, ny, nz))
    line2 = ("# lon_ref=%12.6f lat_ref=%12.6f x_ref=%12.3f y_ref=%12.3f"
             % (lon_ref, lat_ref, x_ref, y_ref))
    rec = line1 + "\n" + line2
    assert len(rec) == 153, "wide grammar is 153 chars, got %d" % len(rec)
    rec = rec.ljust(grid_io.HEADER_LEN - 1) + "\n"
    assert len(rec) == grid_io.HEADER_LEN
    return rec.encode("ascii")


def gen2_record(r_earth=6367449.0, grammar=gen1_record, **kw):
    """The generation-2 record: gen1 verbatim + the 80-byte third line.

    `grammar` selects which generation-1 spelling the prefix carries; the third
    line is the same either way, because grid_hdr_write2 writes it itself.
    """
    line3 = "# R_earth=%16.6f" % r_earth
    line3 = line3.ljust(grid_io.HEADER_EXT_LEN - 1) + "\n"
    assert len(line3) == grid_io.HEADER_EXT_LEN
    rec = grammar(**kw) + line3.encode("ascii")
    assert len(rec) == grid_io.HEADER_LEN_G2
    return rec


def wide_gen2_record(**kw):
    """The generation-2 record whose prefix is the wide grammar."""
    return gen2_record(grammar=wide_gen1_record, **kw)


#: The two generation-1 spellings, and the two generation-2 records built on
#: them: every probe, dims and georeference arm runs over both, because the
#: keyword scan is what makes them interchangeable and only a test that reads
#: both can show it does.
GEN1_MAKERS = (gen1_record, wide_gen1_record)
GEN2_MAKERS = (gen2_record, wide_gen2_record)
ALL_MAKERS = GEN1_MAKERS + GEN2_MAKERS


def nodes(nx=4, ny=2, nz=3, i_grid=1):
    """The float64 payload for (nx, ny, nz), little-endian, x/y/z (+ zb)."""
    xs = [1000.0 * i for i in range(nx + 1)]
    ys = [10.0 * j for j in range(ny + 1)]
    zs = [500.0 * k for k in range(nz + 1)]
    vals = xs + ys + zs
    if i_grid == 2:
        vals += [7.0 * n for n in range((nx + 1) * (ny + 1))]
    return struct.pack("<%dd" % len(vals), *vals), xs, ys, zs


def write_grid(path, header, nx=4, ny=2, nz=3, i_grid=1):
    """Write a grid.dat with `header` (bytes, possibly empty) + the payload of
    nodes(), through the one writer of a synthetic mesh (grid_io.write_mesh)."""
    import numpy as np
    _body, xs, ys, zs = nodes(nx, ny, nz, i_grid)
    zb = None
    if i_grid == 2:
        zb = 7.0 * np.arange((nx + 1) * (ny + 1),
                             dtype=np.float64).reshape((ny + 1, nx + 1))
    grid_io.write_mesh(str(path), xs, ys, zs, zb=zb, header=header)
    return xs, ys, zs


# ---------------------------------------------------------------------------
# probe_header: the three verdicts
# ---------------------------------------------------------------------------

def test_a_headerless_mesh_probes_as_generation_zero(tmp_path):
    """No magic -> no header, no offset. The payload starts at byte 1."""
    g = tmp_path / "grid.dat"
    write_grid(g, b"")
    assert grid_io.probe_header(str(g)) == (False, 0, 0, None)


@pytest.mark.parametrize("maker", GEN1_MAKERS,
                         ids=["legacy", "wide"])
def test_a_generation_1_mesh_probes_at_159(tmp_path, maker):
    g = tmp_path / "grid.dat"
    write_grid(g, maker())
    has, n_len, gen, text = grid_io.probe_header(str(g))
    assert (has, n_len, gen) == (True, 159, 1)
    assert len(text) == 159 and text.startswith("# i_dat_type=")
    assert text.endswith("\n")


@pytest.mark.parametrize("g1,g2", list(zip(GEN1_MAKERS, GEN2_MAKERS)),
                         ids=["legacy", "wide"])
def test_a_generation_2_mesh_probes_at_239(tmp_path, g1, g2):
    g = tmp_path / "grid.dat"
    write_grid(g, g2())
    has, n_len, gen, text = grid_io.probe_header(str(g))
    assert (has, n_len, gen) == (True, 239, 2)
    assert len(text) == 239
    # the generation-1 prefix is VERBATIM: the two records share their bytes
    assert text[:159].encode("ascii") == g1()
    assert text[159:169] == grid_io.HEADER_EXT_KEY.decode("ascii")


def _routine_body(src, name):
    """The fixed-form source of ONE subroutine, from its header to the next.

    Fixed-form Fortran has no block terminator this parser can trust (`end` is
    also `end if`/`end do`), so the body is taken as everything up to the next
    column-7 `subroutine`/`function` header or the end of file -- which is the
    region a fragment must NOT appear in for the assertions below to hold.
    """
    m = re.search(r"^ {6}subroutine\s+%s\b" % re.escape(name), src,
                  re.M)
    assert m, "grid_hdr.f declares no subroutine %s" % name
    nxt = re.search(r"^ {6}(?:subroutine|(?:\w+\s+)?function)\s+\w+",
                    src[m.end():], re.M)
    return src[m.start():m.end() + (nxt.start() if nxt else len(src))]


@needs_src
def test_the_generation_2_prefix_is_byte_identical_to_generation_1():
    """The frozen-prefix contract, read from the WRITER.

    Comparing this module's own fixtures proves nothing: gen2_record() is
    gen1_record() plus a third line BY CONSTRUCTION, so the equality holds
    however grid_hdr_write2 is written.  What has to hold in Fortran is that
    grid_hdr_write2 obtains its first n_grid_hdr bytes by CALLING the
    generation-1 writer over hdr(1:n_grid_hdr), and never renders the first
    two lines itself -- a second copy of the format is exactly how the two
    generations would drift apart while every archived mesh still read.
    """
    src = _grid_hdr_f()
    body = _routine_body(src, "grid_hdr_write2")
    flat = " ".join(body.split())
    assert "call grid_hdr_write( hdr(1:n_grid_hdr), n_grid_hdr" in flat, (
        "grid_hdr_write2 no longer delegates its prefix to grid_hdr_write; "
        "the generation-1 record is then written twice and can drift")
    assert "# i_dat_type=" not in body, (
        "grid_hdr_write2 carries a second '# i_dat_type=' format literal: "
        "the generation-1 prefix must come from grid_hdr_write alone")
    # ... and the fixtures of this module agree with that contract
    assert gen2_record()[:grid_io.HEADER_LEN] == gen1_record()
    assert wide_gen2_record()[:grid_io.HEADER_LEN] == wide_gen1_record()


def test_a_short_generation_1_file_still_probes_as_generation_1(tmp_path):
    """A legal mesh can be shorter than the widest record: a tiny generation-1
    file has fewer than 239 bytes in total, and the size clamp must not turn
    that into 'no header' (the read is clamped, the verdict is by content)."""
    g = tmp_path / "grid.dat"
    with open(str(g), "wb") as f:
        f.write(gen1_record(nx=1, ny=1, nz=1))
        f.write(struct.pack("<6d", *[0.0] * 6))     # 48 bytes -> 207 total
    assert os.path.getsize(str(g)) < grid_io.HEADER_LEN_G2
    has, n_len, gen, _text = grid_io.probe_header(str(g))
    assert (has, n_len, gen) == (True, 159, 1)


def test_a_hash_blank_at_160_without_the_key_probes_as_generation_1(tmp_path):
    """Generation 2 is not decided by the two bytes at 160: the third line must
    also carry a readable R_earth key.  Node bytes that happen to spell '# '
    (and a newline where byte 239 falls) must not promote the record."""
    fake3 = ("# not-the-radius here").ljust(grid_io.HEADER_EXT_LEN - 1) + "\n"
    g = tmp_path / "grid.dat"
    write_grid(g, gen1_record() + fake3.encode("ascii"))
    has, n_len, gen, _text = grid_io.probe_header(str(g))
    assert (has, n_len, gen) == (True, 159, 1)


def test_a_third_line_without_the_closing_newline_probes_as_generation_1(tmp_path):
    """Byte 239 must be the newline; without it the record is generation 1 and
    the 80 bytes belong to the payload."""
    line3 = ("# R_earth=%16.6f" % 6367449.0).ljust(grid_io.HEADER_EXT_LEN)
    g = tmp_path / "grid.dat"
    write_grid(g, gen1_record() + line3.encode("ascii"))
    assert grid_io.probe_header(str(g))[1:3] == (159, 1)


def test_a_truncated_file_probes_headerless(tmp_path):
    """Shorter than a generation-1 record -> headerless, so the caller's own
    size check names the fault instead of a read running off the end."""
    g = tmp_path / "grid.dat"
    with open(str(g), "wb") as f:
        f.write(gen1_record()[:100])
    assert os.path.getsize(str(g)) == 100
    assert grid_io.probe_header(str(g)) == (False, 0, 0, None)


def test_a_non_magic_file_of_header_length_probes_headerless(tmp_path):
    """The magic is required: 159 arbitrary bytes are not a header."""
    g = tmp_path / "grid.dat"
    with open(str(g), "wb") as f:
        f.write(b"x" * 400)
    assert grid_io.probe_header(str(g)) == (False, 0, 0, None)


def test_a_missing_file_probes_headerless(tmp_path):
    assert grid_io.probe_header(str(tmp_path / "absent.dat")) == (False, 0, 0,
                                                                  None)


# ---------------------------------------------------------------------------
# read_grid: the probed length is the offset
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("maker", ALL_MAKERS,
                         ids=["legacy-g1", "wide-g1", "legacy-g2", "wide-g2"])
def test_read_grid_probes_its_own_offset(tmp_path, maker):
    """The reader probes the record, so a generation-2 mesh is read at 239 and a
    generation-1 mesh at 159 -- same call either way."""
    g = tmp_path / "grid.dat"
    xs, ys, zs = write_grid(g, maker())
    out = grid_io.read_grid(str(g), 1, 4, 2, 3, endian="little")
    assert list(out["x"]) == xs
    assert list(out["y"]) == ys
    assert list(out["z"]) == zs


def test_reading_generation_2_at_the_generation_1_offset_is_wrong(tmp_path):
    """Guard-the-guard, and the reason this suite exists: the wrong offset
    does not raise -- it silently returns ASCII reinterpreted as float64."""
    import numpy as np
    g = tmp_path / "grid.dat"
    xs, _ys, _zs = write_grid(g, gen2_record())
    wrong = np.fromfile(str(g), dtype="<f8", count=len(xs),
                        offset=grid_io.HEADER_LEN)
    assert list(wrong) != xs
    assert list(grid_io.read_grid(str(g), 1, 4, 2, 3, endian="little")["x"]) == xs


@pytest.mark.parametrize("maker", (gen1_record, gen2_record), ids=["g1", "g2"])
def test_read_grid_reads_the_terrain_block_in_fortran_order(tmp_path, maker):
    """zb is written x fastest (zb(i, j) of the Fortran, stride Nx+1 on j) and read
    as zb[j, i]; Nx+1 = 5 and Ny+1 = 3 differ and every node value is distinct, so a
    reader that transposed the block, or took it with j fastest, fails."""
    import numpy as np
    g = tmp_path / "grid.dat"
    write_grid(g, maker(), i_grid=2)
    ref = np.array([[7.0 * (5 * j + i) for i in range(5)] for j in range(3)])
    j_fastest = ref.ravel().reshape((5, 3)).T
    assert not np.array_equal(ref, j_fastest)
    for zb in (grid_io.read_grid(str(g), 2, 4, 2, 3, endian="little")["zb"],
               grid_io.read_grid(str(g), None, 4, 2, 3, endian="little")["zb"],
               grid_io.read_mesh(str(g), endian="little").zb):
        assert zb.shape == (3, 5)
        assert np.array_equal(zb, ref)
        assert zb[0, 4] == 7.0 * 4 and zb[2, 0] == 7.0 * 10


def test_read_grid_refuses_counts_other_than_the_header_states(tmp_path):
    """The counts of the caller are compared with the record's: a header of
    Nx, Ny, Nz = 3, 1, 4 read at 4, 1, 3 has the same size (11 node values), and a
    reader that compared sizes only would return x, y and z scrambled."""
    g = tmp_path / "grid.dat"
    xs, ys, zs = write_grid(g, gen1_record(nx=3, ny=1, nz=4), nx=3, ny=1, nz=4)
    assert len(xs) + len(ys) + len(zs) == 5 + 2 + 4
    with pytest.raises(grid_io.GridFileError,
                       match="the header states Nx, Ny, Nz = 3, 1, 4, the deck 4, 1, 3"):
        grid_io.read_grid(str(g), 1, 4, 1, 3, endian="little")
    out = grid_io.read_grid(str(g), 1, 3, 1, 4, endian="little")
    assert (list(out["x"]), list(out["y"]), list(out["z"])) == (xs, ys, zs)


# ---------------------------------------------------------------------------
# the parsed fields
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("maker", ALL_MAKERS,
                         ids=["legacy-g1", "wide-g1", "legacy-g2", "wide-g2"])
def test_dims_come_out_of_both_generations(maker):
    """Both generations AND both grammars: the wide form widens Nx/Ny/Nz to i6,
    so a dims parser keyed on the legacy column would read them wrong."""
    text = maker(nx=128, ny=1, nz=96).decode("ascii")
    assert grid_io.dims_from_header(text) == (128, 1, 96)


@pytest.mark.parametrize("g1,g2", list(zip(GEN1_MAKERS, GEN2_MAKERS)),
                         ids=["legacy", "wide"])
def test_geo_from_header_carries_r_earth_on_generation_2_only(g1, g2):
    """R_earth is a generation-2 field: absent from a generation-1 header, the
    same way the solver sees it (a georeferenced generation-1 mesh adopts no
    radius and says so once).  Run over both grammars, because the wide form
    is what every shipped terrain mesh carries and its fields sit at different
    columns -- only the keyword scan makes the two interchangeable."""
    a = grid_io.geo_from_header(g1().decode("ascii"))
    assert "R_earth" not in a
    assert a["lon_ref"] == pytest.approx(-70.74)
    assert a["lat_ref"] == pytest.approx(-30.25)
    assert a["n_fit"] == 1.0
    b = grid_io.geo_from_header(g2().decode("ascii"))
    assert b["R_earth"] == pytest.approx(6367449.0)
    assert b["lon_ref"] == pytest.approx(-70.74)
    assert b["lat_ref"] == pytest.approx(-30.25)


def test_the_wide_grammar_is_the_one_the_shipped_terrain_following_meshes_carry():
    """The reason the arms above are parametrized: the legacy f9.4 x_ref field
    overflows below -1e3 m, and the shipped IonoAMR mesh sits at -81000.0, so
    its header IS the wide form.  Stated here so the fixture cannot be dropped as
    redundant."""
    wide = wide_gen1_record(nx=2308, ny=1, nz=288,
                            x_ref=-81000.0).decode("ascii")
    assert "*" not in wide
    assert " x_ref=  -81000.000 " in wide
    assert "%9.4f" % -81000.0 == "-81000.0000"        # 11 chars into an f9.4


def test_the_radius_round_trips_through_the_f16_6_field():
    """f16.6 is six decimals: a deck radius stated to six decimals reaches the
    header and comes back with the same bits, so an adopting run installs the
    deck's own value rather than a rounded one."""
    for r in (6367449.0, 6375428.0, 6371000.5, 6367449.123456):
        text = gen2_record(r_earth=r).decode("ascii")
        assert grid_io.geo_from_header(text)["R_earth"] == pytest.approx(
            r, abs=1.0e-6)


def test_an_overflowed_radius_field_still_probes_as_generation_2(tmp_path):
    """grid_hdr_get returns istat=2 for a starred field and the Fortran probe
    accepts it, so a mesh whose radius overflowed the field is still read at
    the 239-byte offset -- only its consistency check is skipped."""
    line3 = ("# R_earth=" + "*" * 16).ljust(grid_io.HEADER_EXT_LEN - 1) + "\n"
    g = tmp_path / "grid.dat"
    write_grid(g, gen1_record() + line3.encode("ascii"))
    assert grid_io.probe_header(str(g))[1:3] == (239, 2)
    # ... and the tolerant parse simply omits the key
    assert "R_earth" not in grid_io.geo_from_header(
        grid_io.probe_header(str(g))[3])


# ---------------------------------------------------------------------------
# the downstream readers
# ---------------------------------------------------------------------------

def _terrain_deck(d, r_earth=None):
    lines = ["i_grid 2", "lon_ref -70.74", "lat_ref -30.25"]
    if r_earth is not None:
        lines.append("R_earth %s" % r_earth)
    (d / "grid.inp").write_text("\n".join(lines) + "\n")


def test_geo_refs_prefers_the_header_radius_over_the_mesh_deck(tmp_path):
    """The mesh carries the sphere it was draped with; the mesh deck is the
    fallback for a mesh that predates the field (issue #314)."""
    import geo
    d = tmp_path / "run"
    d.mkdir()
    write_grid(d / "grid.dat", gen2_record(r_earth=6367449.0), i_grid=2)
    _terrain_deck(d, 6375428.0)
    refs = geo.geo_refs(str(d))
    assert refs["R"] == pytest.approx(6367449.0)
    assert refs["lon_ref"] == pytest.approx(-70.74)


def test_geo_refs_falls_back_to_the_mesh_deck_on_generation_1(tmp_path):
    import geo
    d = tmp_path / "run"
    d.mkdir()
    write_grid(d / "grid.dat", gen1_record(), i_grid=2)
    _terrain_deck(d, 6375428.0)
    assert geo.geo_refs(str(d))["R"] == pytest.approx(6375428.0)


def test_geo_refs_falls_back_to_the_module_default_with_no_deck(tmp_path):
    import geo
    d = tmp_path / "run"
    d.mkdir()
    write_grid(d / "grid.dat", gen1_record(), i_grid=2)
    _terrain_deck(d, None)
    assert geo.geo_refs(str(d))["R"] == pytest.approx(geo.R_EARTH)


def test_an_explicit_r_earth_still_overrides_the_header(tmp_path):
    import geo
    d = tmp_path / "run"
    d.mkdir()
    write_grid(d / "grid.dat", gen2_record(r_earth=6367449.0), i_grid=2)
    _terrain_deck(d, None)
    assert geo.geo_refs(str(d), r_earth=1.0)["R"] == pytest.approx(1.0)


def test_an_n_fit_0_header_yields_no_georeference_and_no_radius(tmp_path):
    """n_fit=0 is the discriminator of a mesh with no georeference: its slots
    are placeholder zeros, so geo_refs declines them (as the solver does)."""
    import geo
    d = tmp_path / "run"
    d.mkdir()
    write_grid(d / "grid.dat",
               gen1_record(n_fit=0, lon_ref=0.0, lat_ref=0.0), i_grid=2)
    assert geo.geo_refs(str(d)) is None


def test_load_zb_reads_past_a_generation_2_header(tmp_path):
    """load_zb takes the probed offset, so the terrain block of a current
    terrain mesh comes back intact."""
    import geo
    d = tmp_path / "run"
    d.mkdir()
    write_grid(d / "grid.dat", gen2_record(), i_grid=2)
    (d / "warmx.inp").write_text("Nx 4\nNy 2\nNz 3\ni_grid 2\n")
    got = geo.load_zb(str(d))
    assert got is not None
    _x, _y, zb = got
    assert zb.shape == (3, 5)
    assert zb[2, 4] == 7.0 * 14


@pytest.mark.parametrize("maker", ALL_MAKERS,
                         ids=["legacy-g1", "wide-g1", "legacy-g2", "wide-g2"])
def test_read_grid_centers_accepts_both_generations(tmp_path, maker):
    """The assimilation reader shares the one probe, so a boundary.surface
    built against a current terrain mesh lands on the real cell centers."""
    import warmx_surface as ws
    g = tmp_path / "grid.dat"
    xs, ys, _zs = write_grid(g, maker())
    x_c, y_c = ws.read_grid_centers(str(g), 4, 2, i_grid=1)
    assert list(x_c) == [0.5 * (xs[i] + xs[i + 1]) for i in range(4)]
    assert list(y_c) == [0.5 * (ys[j] + ys[j + 1]) for j in range(2)]


@pytest.mark.parametrize("gen", [1, 2])
@pytest.mark.parametrize("i_grid", [1, 2])
@pytest.mark.parametrize("trailing", [False, True])
def test_read_grid_centers_reads_what_the_solver_reads(tmp_path, gen, i_grid, trailing):
    """check_grid.f check_grid(): either generation, the size of the class or
    one byte more."""
    import warmx_surface as ws
    g = tmp_path / "grid.dat"
    hdr = {1: gen1_record(), 2: gen2_record()}[gen]
    xs, ys, _zs = write_grid(g, hdr, i_grid=i_grid)
    if trailing:
        with open(str(g), "ab") as f:
            f.write(b"\n")
    x_c, y_c = ws.read_grid_centers(str(g), 4, 2, i_grid=i_grid)
    assert list(x_c) == [0.5 * (xs[i] + xs[i + 1]) for i in range(4)]
    assert list(y_c) == [0.5 * (ys[j] + ys[j + 1]) for j in range(2)]


def test_read_grid_centers_refuses_what_the_solver_refuses(tmp_path):
    """A terrain mesh read at i_grid 1, counts the header contradicts, a class
    code of no class (grid_io.read_mesh()'s refusal, the reader's only class check)
    and a payload in the other byte order are refused, never read."""
    import warmx_surface as ws
    g = tmp_path / "grid.dat"
    write_grid(g, gen2_record(), i_grid=2)
    with pytest.raises(ws.SurfaceFormatError, match="i_grid 1"):
        ws.read_grid_centers(str(g), 4, 2, i_grid=1)
    with pytest.raises(ws.SurfaceFormatError, match="the header states"):
        ws.read_grid_centers(str(g), 5, 2, i_grid=2)
    with pytest.raises(ws.SurfaceFormatError,
                       match="i_grid 3; a grid.dat is read at i_grid 1 or 2"):
        ws.read_grid_centers(str(g), 4, 2, i_grid=3)
    body, _xs, _ys, _zs = nodes()
    other = ">" if sys.byteorder == "little" else "<"
    vals = struct.unpack("<%dd" % (len(body) // 8), body)
    with open(str(g), "wb") as f:
        f.write(gen1_record())
        f.write(struct.pack("%s%dd" % (other, len(vals)), *vals))
    with pytest.raises(ws.SurfaceFormatError, match="other byte order"):
        ws.read_grid_centers(str(g), 4, 2, i_grid=1)


def test_read_grid_centers_still_refuses_a_broken_header(tmp_path):
    """The magic without a closing newline is a malformed record, not a
    headerless file: the reader must say so rather than read ASCII as nodes."""
    import warmx_surface as ws
    bad = gen1_record()[:-1] + b" "          # byte 159 is no longer a newline
    g = tmp_path / "grid.dat"
    write_grid(g, bad)
    with pytest.raises(ws.SurfaceFormatError):
        ws.read_grid_centers(str(g), 4, 2, i_grid=1)


# ---------------------------------------------------------------------------
# ONE AUTHORITY: the Python constants against grid_hdr.h and grid_hdr.f
# ---------------------------------------------------------------------------

_PARAM = re.compile(r"parameter\s*\((.*?)\)", re.S)


def _fortran_lengths():
    """{name: int} for the four record-length parameters of grid_hdr.h.

    The include file is the ONE Fortran authority; a change there that the
    Python mirror does not follow would leave every offline reader computing
    a file offset the solver does not use.  Comment lines (column-1 c/C/*/!)
    are skipped, so prose naming a parameter is not read as its definition.
    """
    text = []
    for line in open(GRID_HDR_H or src_tree.path("grid_hdr.h"), errors="replace"):
        if line[:1] in ("c", "C", "*", "!"):
            continue
        text.append(line.rstrip("\n"))
    body = " ".join(text)
    vals = {}
    for m in _PARAM.finditer(body):
        for assign in m.group(1).split(","):
            if "=" not in assign:
                continue
            name, expr = assign.split("=", 1)
            name = name.strip()
            expr = expr.strip()
            try:
                vals[name] = int(expr)
            except ValueError:
                # a derived parameter: evaluate it over the names already read
                vals[name] = eval(expr, {"__builtins__": {}}, dict(vals))
    return vals


@needs_src
def test_the_python_mirror_equals_the_fortran_record_lengths():
    """grid_io's constants ARE grid_hdr.h's parameters.  Nothing else
    compares them, and the failure they guard is silent: a generation whose
    length moved in Fortran alone would have every Python reader slicing the
    payload at the wrong byte and returning plausible numbers."""
    v = _fortran_lengths()
    assert set(v) >= {"n_grid_hdr", "n_grid_hdr_ext", "n_grid_hdr2",
                      "n_grid_hdr_max"}, v
    assert grid_io.HEADER_LEN == v["n_grid_hdr"], v
    assert grid_io.HEADER_EXT_LEN == v["n_grid_hdr_ext"], v
    assert grid_io.HEADER_LEN_G2 == v["n_grid_hdr2"], v
    assert grid_io.HEADER_LEN_MAX == v["n_grid_hdr_max"], v
    # the derivation itself, so a hand-edited literal in the include cannot
    # silently break the 'generation 1 verbatim + one line' contract
    assert v["n_grid_hdr2"] == v["n_grid_hdr"] + v["n_grid_hdr_ext"]


def test_the_frozen_prefix_reader_is_not_vacuous():
    """Guard-the-guard for the arm above: _routine_body must isolate ONE
    routine (so a format literal in a NEIGHBOUR does not satisfy or fail the
    contract), and the two assertions must actually fire on a writer that
    renders the prefix itself."""
    good = ("      subroutine grid_hdr_write( hdr, n_hdr )\n"
            "110   format('# i_dat_type= ', i1)\n"
            "      end\n"
            "      subroutine grid_hdr_write2( hdr, r )\n"
            "      call grid_hdr_write( hdr(1:n_grid_hdr), n_grid_hdr,\n"
            "     &                     i_dat_type )\n"
            "      end\n")
    body = _routine_body(good, "grid_hdr_write2")
    assert "# i_dat_type=" not in body        # the neighbour's literal is out
    assert "call grid_hdr_write( hdr(1:n_grid_hdr), n_grid_hdr" \
        in " ".join(body.split())
    bad = ("      subroutine grid_hdr_write2( hdr, r )\n"
           "120   format('# i_dat_type= ', i1)\n"
           "      end\n")
    body = _routine_body(bad, "grid_hdr_write2")
    assert "# i_dat_type=" in body            # a second copy IS reported
    assert "call grid_hdr_write(" not in body


@needs_src
def test_the_length_parser_is_not_vacuous(tmp_path, monkeypatch):
    """Guard-the-guard: the parser reads real parameter statements, is not
    satisfied by a comment mentioning one, and would REPORT a moved length."""
    p = tmp_path / "x.h"
    p.write_text("c     parameter( n_grid_hdr=1 )\n"
                 "      integer n_grid_hdr, n_grid_hdr_ext\n"
                 "      parameter( n_grid_hdr=999, n_grid_hdr_ext=7 )\n"
                 "      parameter( n_grid_hdr2=n_grid_hdr+n_grid_hdr_ext )\n")
    monkeypatch.setitem(globals(), "GRID_HDR_H", str(p))
    v = _fortran_lengths()
    assert v["n_grid_hdr"] == 999 and v["n_grid_hdr_ext"] == 7
    assert v["n_grid_hdr2"] == 1006
    assert v["n_grid_hdr"] != grid_io.HEADER_LEN


@needs_src
def test_the_python_mirror_equals_the_fortran_wire_tokens():
    """The magic and the third line's key are literals in the Fortran writer
    and probe; the Python mirror must spell them identically, or the detector
    disagrees with the generator on what a header is."""
    src = _grid_hdr_f()
    assert "'%s'" % grid_io.HEADER_MAGIC.decode("ascii") in src
    key = grid_io.HEADER_EXT_KEY.decode("ascii")          # '# R_earth='
    assert "format('%s', f16.6)" % key in src, (
        "grid_hdr.f no longer writes the third line as %r + f16.6" % key)
    assert "'%s'" % grid_io.HEADER_EXT_NAME in src        # the scanned key
    # the rendered line must fit the 80-byte extension with room for the
    # closing newline
    assert len(key) + 16 < grid_io.HEADER_EXT_LEN


# ---------------------------------------------------------------------------
# generation 3: the frame record of a shell mesh (issue #779)
# ---------------------------------------------------------------------------

#: the fourth line's length and the record's (grid_hdr.h n_grid_hdr_ext3 and
#: n_grid_hdr3), written here as literals so that the fixtures do not take them
#: from the reader under test; the last arm of this module holds them to the
#: include file
L4 = 404
G3 = 239 + L4

#: x_ref, y_ref, rot_coords and R_earth are binary64 values of no short decimal,
#: so a field narrower than ES24.16E2 cannot return them
FRAME = {"lat_ref": -43.6, "lon_ref": 170.1397, "x_ref": -3200.0 / 3.0,
         "y_ref": 0.1 + 0.2, "rot_coords": 20.0 / 3.0, "R_earth": 6371000.0 + 1.0 / 3.0}
DIPOLE = {"pole_colat": 9.4105, "pole_lon": 287.32}


def gen3_line(pole=2, frame=None, pole3=None, fmt="%24.16E", length=L4,
              newline=True, drop=()):
    """The fourth line as grid_hdr_write3() writes it: '# coord= 1 pole= <p>', then
    '<key>= <ES24.16E2>' tokens in the order lat_ref, lon_ref, x_ref, y_ref,
    rot_coords, R_earth (and pole_colat, pole_lon), one blank between a keyword
    and its value and between tokens, blank-padded, the newline last."""
    vals = dict(FRAME if frame is None else frame)
    if pole != 2:
        vals["rot_coords"] = 0.0
    toks = ["# coord= 1", "pole= %d" % pole]
    keys = ["lat_ref", "lon_ref", "x_ref", "y_ref", "rot_coords", "R_earth"]
    if pole3 is not None:
        vals.update(pole3)
        keys += ["pole_colat", "pole_lon"]
    toks += ["%s= %s" % (k, fmt % vals[k]) for k in keys if k not in drop]
    line = " ".join(toks)
    assert len(line) < length - 1
    line = line.ljust(length - 1) + ("\n" if newline else " ")
    assert len(line) == length
    return line.encode("ascii"), vals


def gen3_record(pole=2, r_earth_line3=None, **kw):
    """The generation-3 record: the base-box generation-2 record (n_fit 0, zero
    rotation and georeference, the mesh's radius on line 3) and the fourth line."""
    line4, vals = gen3_line(pole=pole, **kw)
    r3 = vals["R_earth"] if r_earth_line3 is None else r_earth_line3
    pre = gen2_record(r_earth=r3, n_fit=0, lon_ref=0.0, lat_ref=0.0)
    rec = pre + line4
    return rec, vals


#: (pole, pole-3 tokens) of the three pole kinds
POLES = ((1, None), (2, None), (3, DIPOLE))


@pytest.mark.parametrize("pole,pole3", POLES, ids=["pole1", "pole2", "pole3"])
def test_a_generation_3_mesh_probes_at_643_and_reads_its_frame(tmp_path, pole, pole3):
    g = tmp_path / "grid.dat"
    hdr, vals = gen3_record(pole=pole, pole3=pole3)
    assert len(hdr) == G3
    xs, ys, zs = write_grid(g, hdr)
    has, n_len, gen, text = grid_io.probe_header(str(g))
    assert (has, n_len, gen) == (True, G3, 3)
    assert text.encode("ascii") == hdr
    m = grid_io.read_mesh(str(g), endian="little")
    assert (m.generation, m.header_len, m.i_grid) == (3, G3, 1)
    assert (list(m.x), list(m.y), list(m.z)) == (xs, ys, zs)
    keys = ["coord", "pole", "lat_ref", "lon_ref", "x_ref", "y_ref", "rot_coords",
            "R_earth"] + (["pole_colat", "pole_lon"] if pole == 3 else [])
    assert sorted(m.frame) == sorted(keys)
    assert (m.frame["coord"], m.frame["pole"]) == (1, pole)
    assert type(m.frame["coord"]) is int and type(m.frame["pole"]) is int
    for k in keys[2:]:
        assert m.frame[k] == vals[k], k            # bit for bit: ES24.16E2 round-trips


def test_the_fourth_line_is_the_only_source_of_the_datum():
    """Lines 1-3 carry the base box (zero georeference, n_fit 0) and a radius that
    is not read on generation 3: the datum keys of geo_from_header are the fourth
    line's, the kinds are added, and lines 1-2 keep i_dat_type and n_fit."""
    hdr, vals = gen3_record(pole=2, r_earth_line3=1.0)
    g = grid_io.geo_from_header(hdr.decode("ascii"))
    assert g["R_earth"] == vals["R_earth"] and g["lat_ref"] == vals["lat_ref"]
    assert g["lon_ref"] == vals["lon_ref"] and g["x_ref"] == vals["x_ref"]
    assert g["rot"] == g["rot_coords"] == vals["rot_coords"]
    assert (g["coord"], g["pole"], g["n_fit"], g["i_dat_type"]) == (1, 2, 0.0, 0.0)
    assert grid_io.dims_from_header(hdr.decode("ascii")) == (4, 2, 3)


def test_a_generation_3_record_adopts_no_sinusoidal_georeference(tmp_path):
    """geo.geo_refs() reads n_fit 0 on line 1 and adopts nothing: the sinusoidal
    map is not the map of a shell mesh."""
    import geo
    d = tmp_path / "run"
    d.mkdir()
    write_grid(d / "grid.dat", gen3_record(pole=2)[0])
    assert geo.geo_refs(str(d)) is None


@pytest.mark.parametrize("g_maker,keys", [
    (gen1_record, ("i_dat_type", "n_fit", "rot", "lon_ref", "lat_ref", "x_ref",
                   "y_ref")),
    (gen2_record, ("i_dat_type", "n_fit", "rot", "lon_ref", "lat_ref", "x_ref",
                   "y_ref", "R_earth"))], ids=["g1", "g2"])
def test_generations_1_and_2_read_as_before(tmp_path, g_maker, keys):
    """An existing mesh returns the same values and the same keys as before the
    third generation: no frame, no new key of geo_from_header."""
    g = tmp_path / "grid.dat"
    write_grid(g, g_maker())
    m = grid_io.read_mesh(str(g), endian="little")
    assert m.frame is None and m.generation in (1, 2)
    assert sorted(grid_io.geo_from_header(m.header)) == sorted(keys)
    assert grid_io.frame_from_header(m.header) is None


def test_a_pole_3_record_without_the_pole_tokens_is_refused(tmp_path):
    g = tmp_path / "grid.dat"
    write_grid(g, gen3_record(pole=3, pole3=None)[0])
    assert grid_io.probe_header(str(g))[1:3] == (G3, 3)
    with pytest.raises(grid_io.GridFileError, match="pole_colat= is absent"):
        grid_io.read_mesh(str(g))
    # the tolerant parse states no datum rather than the base box's zeros
    g3 = grid_io.geo_from_header(grid_io.probe_header(str(g))[3])
    assert not set(g3) & {"lat_ref", "lon_ref", "R_earth", "rot", "pole"}


@pytest.mark.parametrize("pole", (1, 2))
def test_the_pole_tokens_stated_at_another_pole_are_refused(tmp_path, pole):
    g = tmp_path / "grid.dat"
    write_grid(g, gen3_record(pole=pole, pole3=DIPOLE)[0])
    with pytest.raises(grid_io.GridFileError,
                       match="pole_colat= is written at pole= 3 only"):
        grid_io.read_mesh(str(g))


@pytest.mark.parametrize("key", ("lat_ref", "R_earth", "rot_coords"))
def test_a_missing_keyword_is_refused_with_its_name(tmp_path, key):
    g = tmp_path / "grid.dat"
    write_grid(g, gen3_record(pole=2, drop=(key,))[0])
    with pytest.raises(grid_io.GridFileError, match="the token %s= is absent" % key):
        grid_io.read_mesh(str(g))


@pytest.mark.parametrize("line4, words", [
    (b"# coord= 2 pole= 2", "coord= 2"),
    (b"# coord= 1 pole= 4", "pole= 4"),
    (b"# coord= 1.5 pole= 2", "coord= is not a one-digit integer"),
    (b"# coord= 1 pole= 12", "pole= is not a one-digit integer"),
    (b"# coord= 0 pole= 2", "coord= 0; generation 3 is written for the shell kind"),
    (b"# coord= 1 pole= **", "pole= cannot be read"),
])
def test_a_bad_kind_is_refused(tmp_path, line4, words):
    good, _vals = gen3_line(pole=2)
    head = good.split(b" lat_ref=")[0]
    line = line4 + good[len(head):]
    line = line[:L4 - 1].ljust(L4 - 1) + b"\n"
    g = tmp_path / "grid.dat"
    write_grid(g, gen2_record(n_fit=0, lon_ref=0.0, lat_ref=0.0) + line)
    with pytest.raises(grid_io.GridFileError, match=words):
        grid_io.read_mesh(str(g))


@pytest.mark.parametrize("cut", ("newline", "short"))
def test_a_truncated_fourth_line_probes_as_generation_2_and_is_refused(tmp_path, cut):
    """Without its newline at byte 643 (or shorter than 404 bytes) the line is no
    record: the probe sees generation 2, and the size of the file then fits no
    class at that offset, so the reader refuses it."""
    if cut == "newline":
        line4 = gen3_line(pole=2, newline=False)[0]
    else:
        line4 = gen3_line(pole=2, length=L4 - 8)[0]
    g = tmp_path / "grid.dat"
    write_grid(g, gen2_record(n_fit=0, lon_ref=0.0, lat_ref=0.0) + line4)
    assert grid_io.probe_header(str(g))[1:3] == (239, 2)
    with pytest.raises(grid_io.GridFileError, match="bytes, not the"):
        grid_io.read_mesh(str(g))


def test_control_a_field_narrower_than_es24_16e2_does_not_round_trip(tmp_path):
    """The fixture's values return bit for bit only through the 17 significant
    digits of ES24.16E2: written at F12.6, the reader returns other values."""
    g = tmp_path / "grid.dat"
    write_grid(g, gen3_record(pole=2, fmt="%12.6f")[0])
    m = grid_io.read_mesh(str(g), endian="little")
    assert m.frame["x_ref"] != FRAME["x_ref"]
    assert m.frame["R_earth"] != FRAME["R_earth"]


def test_plot_grid_prints_the_frame_of_a_generation_3_header():
    """plot_grid.py states the frame record on its 'header frame' line, every real
    at the 17 significant digits the header carries."""
    scripts = os.path.normpath(os.path.join(HERE, "..", "scripts"))
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import plot_grid as PG
    _hdr, vals = gen3_record(pole=3, pole3=DIPOLE)
    text = PG.frame_text(dict(vals, coord=1, pole=3))
    assert text.startswith("coord=1 (shell), pole=3 (dipole axis), lat_ref=-43.6")
    for k in ("x_ref", "R_earth", "pole_colat", "pole_lon"):
        tok = re.search(r"\b%s=(\S+?)(?:,|$)" % k, text).group(1)
        assert float(tok) == vals[k], k


@needs_src
def test_the_python_mirror_equals_the_fortran_generation_3_length_and_key():
    """grid_io's generation-3 constants are grid_hdr.h's parameters, the fourth
    line's length keeps 404 mod 8 = 4, and grid_hdr.f writes and probes the key
    '# coord='."""
    v = _fortran_lengths()
    assert grid_io.HEADER_EXT3_LEN == v["n_grid_hdr_ext3"] == L4, v
    assert grid_io.HEADER_LEN_G3 == v["n_grid_hdr3"] == G3, v
    assert v["n_grid_hdr3"] == v["n_grid_hdr2"] + v["n_grid_hdr_ext3"]
    assert v["n_grid_hdr_max"] == v["n_grid_hdr3"]
    assert v["n_grid_hdr_ext3"] % 8 == 4
    assert "'%s'" % grid_io.HEADER_EXT3_KEY.decode("ascii") in _grid_hdr_f()
