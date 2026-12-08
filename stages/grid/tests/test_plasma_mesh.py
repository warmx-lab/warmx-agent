"""plasma_mesh.py: the plasma mesh file, its refusals and the generator's placement.

The file plasma_mesh.dat is written and read by two programs, ``fa_mesh_file.f`` and
``skill/stages/grid/scripts/plasma_mesh.py``; this suite holds the Python side to the
format and the refusal codes of the Fortran module (and its key tables to the Fortran
source), and the generator to its host-independent arithmetic.  What each test catches:

  * the header bytes: a change of the layout, the 17-digit rendering or the line ends
    (pinned text written out here, not formed by the code under test);
  * every refusal code the Python reader and writer can produce, each from one planted
    defect (a header field out of range, a wrong body size, a stamp mismatch, a node
    line that does not increase, a process grid that does not divide the mesh);
  * the body stamp against ``report_stamp.fletcher64()`` of the body written as a file
    and against a word-by-word fold written out here;
  * the placement against an independent map: every sample of the stated box, mapped by
    the pole-3 rotation of ``geo.py`` (``coord_geometry.f``'s frame, no code of
    ``Dipole``), lies inside the mesh's faces in p and phi, on both hemispheres; the
    branches of ``Dipole.geog2geomag()`` swapped fail it;
  * the placement of the committed spec asset of the ``fa_m`` row: counts and nodes to a
    relative 1e-13, and its body stamp bitwise.  The bitwise pin is admissible because
    the generator forms every node from IEEE basic operations and decimal-arithmetic
    elementary functions only (module docstring), never from ``libm`` or numpy ufuncs,
    so it does not depend on the host's floating-point library; a host on which it
    fails refutes that statement;
  * the elementary functions: their value does not change between 40 and 80 digits of
    working precision (each is the binary64 rounding of the exact value on the sample);
  * the pole and the moment of the section as physical decisions: the intake audit
    (``spec_check.py plasma_mesh_audit()``) counts a silent one.
Run from the repository root: bash skill/stages/develop/scripts/checks.sh file
skill/stages/grid/tests/test_plasma_mesh.py
"""
import json
import math
import os
import re
import struct
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

np = pytest.importorskip("numpy")
import plasma_mesh as PM  # noqa: E402
import report_stamp as RS  # noqa: E402
import src_tree  # noqa: E402  (conftest.py)

ASSET = os.path.normpath(os.path.join(HERE, "..", "..", "validate", "assets",
                                      "fa_m_plasma_spec.json"))

HDR = {"form": 1, "class": 2, "lx1": 3, "lx2all": 2, "lx3all": 2,
       "R_earth": 6371000.0, "pole_colat": 9.4105, "pole_lon": 287.32,
       "moment": 7.94e22, "alt_null": 80000.0, "ctr_lat": -43.6, "ctr_lon": 170.1397,
       "body_bytes": 0, "body_s1": 0, "body_s2": 0,
       "neutral_bytes": -1, "neutral_s1": 0, "neutral_s2": 0, "generator": "test@1"}
X1 = [-0.80, -0.79, -0.78, -0.77, -0.76, -0.75, -0.74]
X2 = [2.0, 2.1, 2.2, 2.3, 2.4, 2.5]
X3 = [4.30, 4.31, 4.32, 4.33, 4.34, 4.35]


def _lines(*texts):
    return b"".join(t.encode().ljust(127) + b"\n" for t in texts)


def test_header_bytes_pinned():
    h = dict(HDR, body_bytes=152, body_s1=12345, body_s2=678)
    want = _lines(
        "# warmx_plasma_mesh form= 1 class= 2 lx1= 3 lx2all= 2 lx3all= 2",
        "# R_earth=   6.3710000000000000E+06 pole_colat=   9.4105000000000008E+00"
        " pole_lon=   2.8731999999999999E+02",
        "# moment=   7.9400000000000006E+22 alt_null=   8.0000000000000000E+04"
        " ctr_lat=  -4.3600000000000001E+01",
        "# ctr_lon=   1.7013970000000000E+02",
        "# body_bytes= 152 body_s1= 12345 body_s2= 678",
        "# neutral_bytes= -1 neutral_s1= 0 neutral_s2= 0",
        "# generator= test@1",
        "#")
    got = PM.render_header(h)
    assert len(got) == 1024 and got == want
    back = PM.parse_header(got)
    assert back == h
    assert PM.render_header(back) == got


def _edit(buf, old, new):
    """The header with `old` replaced by `new` on its line, the line re-padded."""
    t = bytearray(buf)
    k = bytes(t).index(old.encode())
    ln = k // 128
    s = bytes(t[ln * 128:ln * 128 + 127]).decode().replace(old, new, 1)
    t[ln * 128:ln * 128 + 127] = s[:127].ljust(127).encode()
    return bytes(t)


@pytest.mark.parametrize("old,new,code", [
    ("# warmx_plasma_mesh", "# warmx_plasma_mash", 2),
    ("form= 1", "form= 2", 2),
    ("pole_lon=", "pole_lom=", 3),
    (" pole_lon=", "#pole_lon=", 3),
    ("lx1= 3", "lx1= 3.0", 3),
    ("lx2all= 2", "lx2all= 3000000000", 3),
    ("lx1= 3", "lx1= 2147483646", 3),
    ("alt_null=   8.0000000000000000E+04", "alt_null= 8.0D+04", 3),
    ("alt_null=   8.0000000000000000E+04", "alt_null= 8,0", 3),
    ("alt_null=   8.0000000000000000E+04", "alt_null= 8.0E", 3),
    ("generator= test@1", "generator= te#st", 3),
    ("generator= test@1", "generator=  ", 3),
])
def test_parse_refusals(old, new, code):
    buf = _edit(PM.render_header(HDR), old, new)
    with pytest.raises(PM.MeshFileError) as e:
        PM.parse_header(buf)
    assert e.value.code == code, str(e.value)


@pytest.mark.parametrize("old,new,key,want", [
    ("pole_colat=   9.4105000000000008E+00", "pole_colat= 9.4105", "pole_colat", 9.4105),
    ("alt_null=   8.0000000000000000E+04", "alt_null= .8e5", "alt_null", 80000.0),
    ("lx1= 3", "lx1= +3", "lx1", 3),
    ("alt_null=   8.0000000000000000E+04", "alt_null= NaN", "alt_null", None),
])
def test_parse_admits_number_forms(old, new, key, want):
    h = PM.parse_header(_edit(PM.render_header(HDR), old, new))
    assert (math.isnan(h[key]) if want is None else h[key] == want)


def test_newline_and_length_refusals():
    buf = PM.render_header(HDR)
    for k in range(1, 9):
        bad = buf[:128 * k - 1] + b" " + buf[128 * k:]
        with pytest.raises(PM.MeshFileError) as e:
            PM.parse_header(bad)
        assert e.value.code == 2
    with pytest.raises(PM.MeshFileError) as e:
        PM.parse_header(buf[:1000])
    assert e.value.code == 2


@pytest.mark.parametrize("key,val,code", [
    ("alt_null", float("nan"), 5), ("moment", float("inf"), 5),
    ("moment", 1e100, 5), ("alt_null", 1e-100, 5), ("generator", "a b", 3),
    ("generator", "", 3)])
def test_render_refusals(key, val, code):
    with pytest.raises(PM.MeshFileError) as e:
        PM.render_header(dict(HDR, **{key: val}))
    assert e.value.code == code


@pytest.mark.parametrize("edit,code", [
    ({"form": 2}, 2), ({"class": 3}, 4), ({"lx1": 0}, 4),
    ({"ctr_lon": float("inf")}, 5), ({"R_earth": 0.0}, 6), ({"R_earth": -1.0}, 6),
    ({"pole_colat": 181.0}, 7), ({"pole_lon": 360.0}, 7), ({"ctr_lat": 95.0}, 7),
    ({"moment": 0.0}, 8), ({"moment": -7.94e22}, 8), ({"lx1": 4}, 4),
])
def test_check_mesh_refusals(edit, code):
    with pytest.raises(PM.MeshFileError) as e:
        PM.check_mesh(dict(HDR, **edit), X1, X2, X3)
    assert e.value.code == code, str(e.value)


@pytest.mark.parametrize("edit,code,frag", [
    ({"lx1": 1}, 4, "at least 2, 1, 1"),
    ({"pole_colat": 0.0}, 7, "geographic axis"),
    ({"pole_colat": 180.0}, 7, "geographic axis"),
])
def test_check_mesh_one_cell_line_and_axis_pole(edit, code, frag):
    # a field line of one cell (its line sized to it) and a pole on the geographic axis
    # are refused by their own rules, not by another test that happens to fire first
    x1 = X1[:5] if edit.get("lx1") == 1 else X1
    with pytest.raises(PM.MeshFileError) as e:
        PM.check_mesh(dict(HDR, **edit), x1, X2, X3)
    assert e.value.code == code and frag in str(e.value), str(e.value)
    PM.check_mesh(dict(HDR, lx1=2), X1[:6], X2, X3)
    PM.check_mesh(dict(HDR, pole_colat=179.9), X1, X2, X3)


def test_check_mesh_p_positive():
    # p = r/(a sin(theta)**2) > 0: a line from p = 0, still increasing, is refused
    x2 = [v - X2[0] for v in X2]
    with pytest.raises(PM.MeshFileError) as e:
        PM.check_mesh(HDR, X1, x2, X3)
    assert e.value.code == 11 and "not positive" in str(e.value), str(e.value)
    PM.check_mesh(HDR, X1, [v - X2[0] + 1e-300 for v in X2], X3)


def test_check_mesh_node_lines():
    PM.check_mesh(HDR, X1, X2, X3)
    bad = list(X2)
    bad[3] = bad[2]
    with pytest.raises(PM.MeshFileError) as e:
        PM.check_mesh(HDR, X1, bad, X3)
    assert e.value.code == 11 and "x2all" in str(e.value) and "index 2" in str(e.value)
    bad = list(X1)
    bad[0] = float("nan")
    with pytest.raises(PM.MeshFileError) as e:
        PM.check_mesh(HDR, bad, X2, X3)
    assert e.value.code == 11 and "not finite at index -1" in str(e.value)


def _write(tmp_path, name="m.dat", **edit):
    p = str(tmp_path / name)
    return p, PM.write_mesh(p, dict(HDR, **edit), X1, X2, X3)


def test_write_read_round_trip(tmp_path):
    p, h = _write(tmp_path)
    raw = open(p, "rb").read()
    assert len(raw) == 1024 + 8 * (7 + 6 + 6) == 1024 + h["body_bytes"]
    assert raw[1024:] == struct.pack("<19d", *(X1 + X2 + X3))
    r, x1, x2, x3 = PM.read_mesh(p)
    assert r == h and list(x1) == X1 and list(x2) == X2 and list(x3) == X3
    assert PM.render_header(r) == raw[:1024]


def _code(path):
    with pytest.raises(PM.MeshFileError) as e:
        PM.read_mesh(path)
    return e.value.code


def test_read_refusals(tmp_path):
    p, h = _write(tmp_path)
    raw = open(p, "rb").read()

    def var(name, data):
        q = str(tmp_path / name)
        open(q, "wb").write(data)
        return q

    assert _code(str(tmp_path / "absent.dat")) == 1
    assert _code(var("short", raw[:100])) == 2
    assert _code(var("trunc", raw[:-8])) == 9
    assert _code(var("long", raw + bytes(8))) == 9
    big = _edit(raw[:1024], "body_bytes= %d" % h["body_bytes"],
                "body_bytes= %d" % (h["body_bytes"] + 8))
    assert _code(var("bodybytes", big + raw[1024:] + bytes(8))) == 9
    flip = bytearray(raw)
    flip[1024 + 3] ^= 1
    assert _code(var("ulp", bytes(flip))) == 10
    swap = raw[:1024] + b"".join(raw[k:k + 8][::-1] for k in range(1024, len(raw), 8))
    assert _code(var("swap", swap)) == 10
    assert _code(var("n2", _edit(raw[:1024], "neutral_bytes= -1", "neutral_bytes= -2")
                     + raw[1024:])) == 15
    assert _code(var("nsum", _edit(raw[:1024], "neutral_s1= 0", "neutral_s1= 5")
                     + raw[1024:])) == 15
    assert _code(var("cls", _edit(raw[:1024], "class= 2", "class= 7") + raw[1024:])) == 4
    # a node line that does not increase, restamped, is refused by the line rule
    body = bytearray(raw[1024:])
    body[8 * 8:8 * 9] = body[8 * 7:8 * 8]
    s1, s2 = RS.fletcher64_bytes(bytes(body))
    hd = _edit(raw[:1024], "body_s1= %d body_s2= %d" % (h["body_s1"], h["body_s2"]),
               "body_s1= %d body_s2= %d" % (s1, s2))
    assert _code(var("line", hd + bytes(body))) == 11


@pytest.mark.parametrize("lx2all,lx3all,lid2,lid3,ok", [
    (24, 12, 2, 3, True), (24, 12, 4, 6, True), (24, 12, 1, 1, True),
    (24, 12, 5, 1, False), (24, 12, 1, 12, False), (24, 12, 24, 1, False),
    (24, 12, 0, 1, False), (24, 12, 1, -2, False),
    (1, 24, 1, 4, True), (1, 24, 2, 4, False), (1, 24, 1, 24, False),
    (24, 1, 4, 1, True), (24, 1, 4, 2, False),
])
def test_grid_ok(lx2all, lx3all, lid2, lid3, ok):
    if ok:
        PM.grid_ok(lx2all, lx3all, lid2, lid3)
    else:
        with pytest.raises(PM.MeshFileError) as e:
            PM.grid_ok(lx2all, lx3all, lid2, lid3)
        assert e.value.code == 12


def _literal_fold(data):
    s1 = s2 = 0
    n = len(data) // 4
    for k in range(n):
        s1 = (s1 + struct.unpack("<I", data[4 * k:4 * k + 4])[0]) % 2147483647
        s2 = (s2 + s1) % 2147483647
    for b in data[4 * n:]:
        s1 = (s1 + b) % 2147483647
        s2 = (s2 + s1) % 2147483647
    return s1, s2


def test_body_stamp_against_file_stamp(tmp_path):
    nb, s1, s2 = PM.body_stamp(X1, X2, X3)
    body = struct.pack("<19d", *(X1 + X2 + X3))
    p = str(tmp_path / "body.bin")
    open(p, "wb").write(body)
    assert (nb, s1, s2) == RS.fletcher64(p) == (len(body),) + _literal_fold(body)


def test_fletcher64_bytes_tails(tmp_path):
    for k in range(4):
        data = bytes(range(251)) * 7 + bytes([255, 0, 128])[:k]
        p = str(tmp_path / ("t%d" % k))
        open(p, "wb").write(data)
        assert RS.fletcher64_bytes(data) == RS.fletcher64(p)[1:] == _literal_fold(data)
        assert RS.fletcher64_bytes(data, block=5) == RS.fletcher64_bytes(data)


def _asset_section():
    with open(ASSET) as f:
        sec = json.load(f)["plasma_mesh"]
    sec["generator"] = "test@1"
    return sec


def test_asset_mesh_pinned(tmp_path):
    hdr, x1, x2, x3 = PM.build(_asset_section())
    assert (hdr["class"], hdr["lx1"], hdr["lx2all"], hdr["lx3all"]) == (2, 175, 16, 9)
    pins = [(x1, 0, -0.7438837785508178), (x1, 2, -0.7427572996743913),
            (x1, 90, -0.6931226499228872), (x1, -1, -0.5811006437115522),
            (x2, 0, 2.1341966809747843), (x2, 2, 2.1666932585011907),
            (x2, -1, 2.4429141674756476), (x3, 0, 4.3648292262681805),
            (x3, 2, 4.373965359031289), (x3, -1, 4.419646022846828)]
    for line, k, want in pins:
        assert abs(line[k] - want) <= 1e-13 * abs(want), (k, line[k], want)
    assert PM.body_stamp(x1, x2, x3) == (1696, 140353841, 1527894563)
    assert (hdr["R_earth"], hdr["pole_colat"], hdr["pole_lon"], hdr["moment"],
            hdr["alt_null"], hdr["ctr_lat"], hdr["ctr_lon"]) == (
        6371000.0, 9.4105, 287.32, 7.94e22, 80000.0, -43.6, 170.1397)
    assert (hdr["neutral_bytes"], hdr["neutral_s1"], hdr["neutral_s2"]) == (-1, 0, 0)
    p = str(tmp_path / "plasma_mesh.dat")
    w = PM.write_mesh(p, hdr, x1, x2, x3)
    assert PM.read_mesh(p)[0] == w
    PM.grid_ok(hdr["lx2all"], hdr["lx3all"], 2, 3)
    assert PM.main(["check", p, "--grid", "2x3"]) == 0
    assert PM.main(["check", p, "--grid", "5x1"]) == 1


def _north_section():
    sec = _asset_section()
    sec["footprint"] = {"box": {"ctr_lat_deg": 60.0, "ctr_lon_deg": 0.0,
                                "half_east_km": 60.0, "half_north_km": 30.0}}
    return sec


def _placement_misses(sec):
    """The box samples of `sec`, mapped by geo.py's pole-3 rotation, that fall outside the
    faces of the built mesh in p (at z_bottom_km and at z_top_km) or in phi."""
    geo = PM.geo
    hdr, x1, x2, x3 = PM.build(sec)
    R = hdr["R_earth"]
    f = geo.frame_set(PM.frame_record(hdr))

    def faces(x):
        return 0.5 * (x[1] + x[2]), 0.5 * (x[-3] + x[-2]), 1e-9 * (x[3] - x[2])
    plo, phi_, tp = faces(x2)
    flo, fhi, tf = faces(x3)
    mid = 0.5 * (flo + fhi)
    miss = 0
    for lat, lon in PM._box_samples(sec["footprint"]["box"], R):
        lam, mlat = geo.geo2frame(f, lat, lon)
        ph = mid + geo.wrap(lam - mid)
        miss += not flo - tf <= ph <= fhi + tf
        for z in (sec["z_bottom_km"], sec["z_top_km"]):
            p = (R + z * 1e3) / R / math.cos(mlat) ** 2
            miss += not plo - tp <= p <= phi_ + tp
    return miss


def test_placement_against_the_frame_rotation(monkeypatch):
    assert _placement_misses(_asset_section()) == 0
    assert _placement_misses(_north_section()) == 0
    # control: the two branches of geog2geomag() swapped (pi - alpha and alpha + pi
    # exchanged) place the mesh at the longitude mirrored about the pole's meridian
    orig = PM.Dipole.geog2geomag

    def swapped(self, glon, glat):
        phi, theta = orig(self, glon, glat)
        return 2.0 * PM.PI - phi, theta
    monkeypatch.setattr(PM.Dipole, "geog2geomag", swapped)
    assert _placement_misses(_asset_section()) > 0


def test_north_mesh_inverted():
    hdr, x1, x2, x3 = PM.build(_north_section())
    assert hdr["class"] == 1 and min(x1) > 0.0
    dip = PM.Dipole(hdr["R_earth"], hdr["pole_colat"], hdr["pole_lon"])
    assert dip.alt(x1[2], x2[2]) > dip.alt(x1[3], x2[2])
    assert PM.line_class(dip, x1, x2, hdr["lx1"], hdr["lx2all"]) == 1


def test_elementary_functions_rounding(monkeypatch):
    import random
    from decimal import Context
    rnd = random.Random(7)
    xs = [rnd.uniform(-7.0, 7.0) for _ in range(300)]
    us = [rnd.uniform(-1.0, 1.0) for _ in range(300)]

    def vals():
        return ([(PM.d_sin(x), PM.d_cos(x), PM.d_atan(x), PM.d_tanh(x)) for x in xs]
                + [(PM.d_asin(u), PM.d_acos(u)) for u in us])
    a = vals()
    monkeypatch.setattr(PM, "_CTX", Context(prec=80))
    assert vals() == a
    assert PM.d_acos(-1.0) == math.pi and 4.0 * PM.d_atan(1.0) == math.pi
    assert all(abs(v[0] - math.sin(x)) <= 2.3e-16 * max(abs(v[0]), 1e-300)
               for v, x in zip(a, xs))


@pytest.mark.parametrize("edit,frag", [
    ({"extra_key": 1}, "unknown keys"),
    ({"kind": "box"}, "kind"),
    ({"pole": {"value": {"colat_deg": 9.4105, "lon_deg": 287.32}}}, "provenance"),
    ({"moment_Am2": {"value": 7.94e22, "provenance": "defaulted"}}, "rationale"),
    ({"process_grids": [[2, 0]]}, "process_grids"),
    ({"core_km": 30.0}, "core_km and stretch"),
    ({"z_line_km": 300.0}, "sheet"),
    ({"z_bottom_km": 700.0}, "z_bottom_km"),
])
def test_section_refusals(edit, frag):
    sec = dict(_asset_section(), **edit)
    with pytest.raises(PM.SpecError) as e:
        PM.build(sec)
    assert frag in str(e.value)


def test_spec_check_audits_the_pole_and_the_moment():
    import spec_check as SC  # noqa: E402  (skill/warmx/scripts, conftest.py)
    sec = _asset_section()
    assert SC.plasma_mesh_audit({"plasma_mesh": sec}) == ([], 0)
    assert SC.plasma_mesh_audit({}) == ([], 0)
    no_rationale = dict(sec, pole=dict(sec["pole"], provenance="defaulted", rationale=""))
    bad_tag = dict(sec, moment_Am2=dict(sec["moment_Am2"], provenance="guessed"))
    absent = {k: v for k, v in sec.items() if k != "moment_Am2"}
    for bad, key in ((no_rationale, "plasma_mesh.pole"), (bad_tag, "plasma_mesh.moment_Am2"),
                     (absent, "plasma_mesh.moment_Am2")):
        issues, silent = SC.plasma_mesh_audit({"plasma_mesh": bad})
        assert silent == 1 and len(issues) == 1 and key in issues[0], issues


def _fortran_list(text, name):
    flat = re.sub(r"\n     &", "", text)
    m = re.search(name + r" = \[ character\(len=\d+\) :: (.*?) \]", flat)
    assert m, name
    return tuple(re.findall(r"'([^']*)'", m.group(1)))


def test_key_tables_mirror_fortran():
    with open(src_tree.path("fa_mesh_file.f")) as f:
        text = f.read()
    assert _fortran_list(text, "ikey") == PM.INT_KEYS
    assert _fortran_list(text, "rkey") == PM.REAL_KEYS
    assert "'%s'" % PM.MAGIC.decode() in re.sub(r"\n     &\s*", "", text)
    assert "fa_hdr_bytes = %d, fa_hdr_line = %d" % (PM.HDR_BYTES, PM.HDR_LINE) in text
