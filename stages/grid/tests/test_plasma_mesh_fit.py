"""plasma_mesh.py: the dipole fitted to a stated field, its refusals and its spec path.

The pole and the moment of a carried plasma mesh are fitted to the field a case states at
its domain centre (``plasma_mesh.py fit_dipole()``, ``fit_field()``, the ``fit`` mode and
the ``field`` of a ``plasma_mesh`` section).  What each test catches:

  * the inversion: the forward evaluation ``dipole_field()`` (the field vector, no code
    of the inversion) at the fitted pole and moment reproduces the stated dip,
    declination and magnitude to 1e-10 relative, on both magnetic hemispheres and in
    the four declination quadrants; a sign or branch error of the inversion fails it;
  * the field direction formed by the pole-3 rotation of ``geo.py``
    (``coord_geometry.f``'s frame) at the fitted pole agrees with the stated field, a
    check that shares no formula with the fit or with ``dipole_field()``;
  * the New Zealand pole and moment from the field the tracked NZ3D deck states
    (``b_dip``, ``b_decl``, ``b_mag``, ``lat_ref``, ``lon_ref``) at the height its
    case record states; a control (the pole longitude moved by 1 deg) misses the
    declination by more than 0.1 deg, and the certificate refuses a 1e-6 deg move;
  * each refusal by its own sentence, from the function, the specification and the
    command line; among them a field of reversed polarity stated by its declination;
  * the axis bound: the review's aligned statements (declination 0, tan I = 2 tan lat),
    a fitted pole just inside ``POLE_AXIS_MIN_DEG`` and a stated pole inside it at either
    end of the axis are refused by the axis sentence, and the neighbours just outside it
    are admitted and placed as the aligned geometry gives;
  * a centre near the magnetic pole: the placement refuses a footprint containing the
    pole, and lines reaching p <= 0, by their sentences, where it raised a traceback;
  * the host independence of the derived values: no ``libm`` function enters the
    inversion or the certificate's verdict, and the inversion's values do not change
    between 40 and 80 digits;
  * the spec path: a section stating the field gives the bytes of the file that the
    section stating the fitted pole and moment (through JSON) gives; over a shell
    ``grid.dat`` footprint the fit is taken at its frame reference point, on its sphere;
  * the departure report at the corners of a box, against the rotation and the 1/r^3
    law of the magnitude;
  * the intake audit (``spec_check.py plasma_mesh_audit()``) of the field, and its
    advisory comparison with the deck's field (``plasma_mesh_field_check()``).
Run from the repository root: bash skill/stages/develop/scripts/checks.sh file
skill/stages/grid/tests/test_plasma_mesh_fit.py
"""
import json
import math
import os
import re
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

np = pytest.importorskip("numpy")
import plasma_mesh as PM  # noqa: E402

REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
ASSET = os.path.join(REPO, "skill", "stages", "validate", "assets", "fa_m_plasma_spec.json")
NZ3D = os.path.join(REPO, "skill", "examples", "NZ3D")
A = 6371000.0

#: (lat, lon, height m, dip, declination, magnitude): both magnetic hemispheres, the four
#: declination quadrants at each, other longitudes and heights
CASES = [(lat, lon, h, dip, dec, mag)
         for (lat, lon, dip) in ((70.0, 250.0, 80.0), (-70.0, 140.0, -80.0))
         for dec in (35.0, 125.0, -55.0, -145.0)
         for (h, mag) in ((0.0, 5.8e-5), (350e3, 4.1e-5))] + [
    (45.0, 10.0, 120e3, 60.0, -5.0, 4.6e-5),
    (-43.6, 170.1, 200e3, -69.15, 23.85, 5.25e-5),
    (12.5, 281.0, 90e3, 8.0, -3.0, 2.9e-5),
    (-15.0, 315.0, 300e3, -9.5, -21.0, 2.2e-5)]


def _section(**edit):
    with open(ASSET) as f:
        sec = json.load(f)["plasma_mesh"]
    sec["generator"] = "test@1"
    sec.update(edit)
    return sec


def _field_section(dip=-69.15, decl=23.85, mag=5.25e-5, height_km=200.0, **edit):
    sec = _section(**edit)
    del sec["pole"], sec["moment_Am2"]
    sec["field"] = {"value": {"dip_deg": dip, "decl_deg": decl, "mag_T": mag,
                              "height_km": height_km},
                    "provenance": "user-stated", "rationale": "test"}
    return sec


@pytest.mark.parametrize("lat,lon,h,dip,dec,mag", CASES)
def test_forward_reproduces_the_stated_field(lat, lon, h, dip, dec, mag):
    fit = PM.fit_field(lat, lon, h, dip, dec, mag, A)
    d, D, F = PM.dipole_field(lat, lon, h, fit["pole_colat"], fit["pole_lon"],
                              fit["moment"], A)
    assert abs(d - dip) <= 1e-10 * abs(dip), (d, dip)
    assert abs(D - dec) <= 1e-10 * abs(dec), (D, dec)
    assert abs(F - mag) <= 1e-10 * mag, (F, mag)
    assert 0.0 < fit["pole_colat"] < 90.0 and 0.0 <= fit["pole_lon"] < 360.0
    assert (fit["mag_colat"] > 90.0) == (dip < 0.0)


def _rotation_field(lat, lon, h, colat, plon, moment):
    """(dip, declination, magnitude) of the dipole by geo.py's pole-3 frame: the site's
    magnetic latitude phi and longitude lam from the frame's rotation, tan I = 2 tan phi,
    the horizontal field along the frame's local north rotated back to geographic
    components, |B| = mu0 M (1 + 3 sin^2 phi)^(1/2) / (4 pi r^3)."""
    geo = PM.geo
    f = geo.frame_set({"coord": 1, "pole": 3, "lat_ref": lat, "lon_ref": lon,
                       "x_ref": 0.0, "y_ref": 0.0, "rot_coords": 0.0, "R_earth": A,
                       "pole_colat": colat, "pole_lon": plon})
    lam, phi = geo.geo2frame(f, lat, lon)
    nf = (-math.sin(phi) * math.cos(lam), -math.sin(phi) * math.sin(lam), math.cos(phi))
    r = f["rmat"]
    v = [sum(r[i][j] * nf[i] for i in range(3)) for j in range(3)]   # rmat^T nf
    la, lo = math.radians(lat), math.radians(lon)
    ve = -math.sin(lo) * v[0] + math.cos(lo) * v[1]
    vn = (-math.sin(la) * math.cos(lo) * v[0] - math.sin(la) * math.sin(lo) * v[1]
          + math.cos(la) * v[2])
    rr = A + h
    return (math.degrees(math.atan(2.0 * math.tan(phi))), math.degrees(math.atan2(ve, vn)),
            1e-7 * moment / rr ** 3 * math.sqrt(1.0 + 3.0 * math.sin(phi) ** 2))


@pytest.mark.parametrize("lat,lon,h,dip,dec,mag", CASES)
def test_field_by_the_frame_rotation(lat, lon, h, dip, dec, mag):
    fit = PM.fit_dipole(lat, lon, h, dip, dec, mag, A)
    d, D, F = _rotation_field(lat, lon, h, fit["pole_colat"], fit["pole_lon"], fit["moment"])
    assert abs(d - dip) <= 1e-10 * abs(dip) and abs(D - dec) <= 1e-10 * abs(dec), (d, D)
    assert abs(F - mag) <= 1e-10 * mag


def test_rotation_control_detects_a_mirrored_pole():
    # control of the independent check: the pole mirrored about the site's meridian
    # gives the declination's opposite, which the rotation must see
    lat, lon = -43.6, 170.1
    fit = PM.fit_dipole(lat, lon, 200e3, -69.15, 23.85, 5.25e-5, A)
    mirrored = (2.0 * lon - fit["pole_lon"]) % 360.0
    _, D, _ = _rotation_field(lat, lon, 200e3, fit["pole_colat"], mirrored, fit["moment"])
    assert abs(D + 23.85) < 1e-9


def _nz_statement():
    """(lat, lon, height m, dip, decl, mag) of the field the tracked NZ3D deck states,
    at the height its case record's rationale of b_mag states."""
    import vtk_io                                      # postprocess, on plasma_mesh's path
    deck = vtk_io.read_inp(os.path.join(NZ3D, "warmx.inp"))
    with open(os.path.join(NZ3D, "case-spec.json")) as f:
        why = json.load(f)["physical_decisions"]["b_mag"]["rationale"]
    m = re.search(r"\bat ([0-9.]+) km over the site\b", why)
    assert m, why
    return (deck["lat_ref"], deck["lon_ref"], float(m.group(1)) * 1e3, deck["b_dip"],
            deck["b_decl"], deck["b_mag"])


def test_new_zealand_pole_and_moment():
    lat, lon, h, dip, dec, mag = _nz_statement()
    fit = PM.fit_field(lat, lon, h, dip, dec, mag, A)
    assert (round(fit["pole_colat"], 2), round(fit["pole_lon"], 2),
            float("%.3g" % fit["moment"])) == (18.21, 298.46, 8.75e22)
    # the fit of the tracked deck's statement as recorded on issue #1051, to ten digits
    assert abs(fit["pole_colat"] - 18.2067487197) < 1e-9
    assert abs(fit["pole_lon"] - 298.4554274841) < 1e-9
    assert abs(fit["moment"] / 8.7492328636e22 - 1.0) < 1e-10
    # control: the pole longitude moved by 1 deg misses the declination by over 0.1 deg
    _, D, _ = PM.dipole_field(lat, lon, h, fit["pole_colat"], fit["pole_lon"] + 1.0,
                              fit["moment"], A)
    assert abs(D - dec) > 0.1, D


def test_certificate_refuses_a_moved_pole(monkeypatch):
    orig = PM.fit_dipole

    def moved(*a, **k):
        fit = orig(*a, **k)
        fit["pole_lon"] += 1e-6
        return fit
    PM.fit_field(-43.6, 170.1, 200e3, -69.15, 23.85, 5.25e-5, A)
    monkeypatch.setattr(PM, "fit_dipole", moved)
    with pytest.raises(PM.FitError) as e:
        PM.fit_field(-43.6, 170.1, 200e3, -69.15, 23.85, 5.25e-5, A)
    assert "ill-conditioned" in str(e.value)


@pytest.mark.parametrize("args,frag", [
    ((-43.6, 170.1, 200e3, -90.0, 23.85, 5.25e-5), "on the dipole axis"),
    ((-43.6, 170.1, 200e3, 90.0, 23.85, 5.25e-5), "on the dipole axis"),
    ((-43.6, 170.1, 200e3, -69.15, 23.85, 0.0), "magnitude 0.0 T is not positive"),
    ((-43.6, 170.1, 200e3, -69.15, 23.85, -5.25e-5), "is not positive"),
    ((90.0, 170.1, 200e3, 69.15, 23.85, 5.25e-5), "geographic pole"),
    ((-90.0, 0.0, 200e3, -69.15, 23.85, 5.25e-5), "geographic pole"),
    ((-43.6, 170.1, -1.0, -69.15, 23.85, 5.25e-5), "below the sphere"),
    ((-43.6, 170.1, 200e3, float("nan"), 23.85, 5.25e-5), "the dip = nan is not a finite"),
    # the NZ field with the dip's sign reversed: the pole lands south of the equator
    ((-43.6, 170.1, 200e3, 69.15, 23.85, 5.25e-5), "reversed polarity"),
    ((43.6, 170.1, 200e3, -69.15, 23.85, 5.25e-5), "reversed polarity"),
    # a dip of the right sign with a declination pointing away from the northern pole
    ((40.0, 10.0, 200e3, 55.0, 170.0, 5.0e-5), "reversed polarity"),
    ((-35.0, 20.0, 200e3, -40.0, 135.0, 4.0e-5), "reversed polarity"),
    # a site within 1e-8 deg of the dipole axis: the declination is not reproducible
    ((-43.6, 170.1, 200e3, -89.99999999, 23.85, 5.25e-5), "ill-conditioned"),
])
def test_fit_refusals(args, frag):
    with pytest.raises(PM.FitError) as e:
        PM.fit_field(*(args + (A,)))
    assert frag in str(e.value), str(e.value)


def test_zero_dip_is_admitted_and_an_open_mesh_there_refused():
    # at zero dip the fit is regular (the pole a quarter circle away on the bearing)
    fit = PM.fit_field(-43.6, 170.1, 200e3, 0.0, 23.85, 3.0e-5, A)
    d, D, F = PM.dipole_field(-43.6, 170.1, 200e3, fit["pole_colat"], fit["pole_lon"],
                              fit["moment"], A)
    assert abs(d) <= 1e-10 and abs(D - 23.85) <= 1e-10 * 23.85 and abs(F / 3.0e-5 - 1) < 1e-12
    assert abs(fit["mag_colat"] - 90.0) < 1e-12
    with pytest.raises(PM.SpecError) as e:
        PM.build(_field_section(dip=0.0, mag=3.0e-5))
    assert "magnetic equator" in str(e.value)


def _field_of_pole(colat, lat=-43.6, lon=170.1397, h=200e3):
    """(lat, lon, h, dip, decl, mag) at the fa_m box centre of the dipole whose pole lies
    at colatitude colat (the forward evaluation, no code of the fit)."""
    return (lat, lon, h) + PM.dipole_field(lat, lon, h, colat, 287.32, 7.94e22, A)


#: the review's aligned statements (declination 0, tan I = 2 tan lat), whose fitted pole
#: lies within rounding of the geographic axis (1.3e-14 deg at the fa_m box centre, whose
#: mesh then spanned 270 deg of magnetic longitude; 1.1e-18 deg on the equator), and
#: poles inside the axis bound
NEAR_AXIS = [(-43.6, 170.1397, 200e3, -62.298203989539466, 0.0, 5.0e-5),
             (0.0, 30.0, 200e3, 0.0, 0.0, 3.0e-5),
             _field_of_pole(1e-9), _field_of_pole(1e-6),
             _field_of_pole(PM.POLE_AXIS_MIN_DEG * (1.0 - 1e-6))]


@pytest.mark.parametrize("args", NEAR_AXIS)
def test_a_pole_on_or_near_the_axis_is_refused(args):
    with pytest.raises(PM.FitError) as e:
        PM.fit_field(*(args + (A,)))
    assert "of the geographic axis" in str(e.value), str(e.value)


def test_the_neighbour_outside_the_axis_bound_is_admitted_and_placed():
    # control: just outside the bound the fit is admitted, its pole lies in the open
    # interval (0, 180) of check_mesh(), and the box is placed as the aligned geometry
    # gives: 120 km at 43.6 deg take 8 steps of d / ((a + z_bottom) cos lat) in phi
    lat, lon, h, dip, dec, mag = _field_of_pole(PM.POLE_AXIS_MIN_DEG * (1.0 + 1e-6))
    fit = PM.fit_field(lat, lon, h, dip, dec, mag, A)
    assert PM.POLE_AXIS_MIN_DEG < fit["pole_colat"] < 1.00001 * PM.POLE_AXIS_MIN_DEG
    hdr, _x1, _x2, x3 = PM.build(_field_section(dip=dip, decl=dec, mag=mag))
    dphi = 20e3 / ((A + 80e3) * math.cos(math.radians(43.6)))
    assert hdr["lx3all"] == 9 and abs((x3[-3] - x3[2]) / (8.0 * dphi) - 1.0) < 1e-3


def test_the_aligned_statement_is_refused_located(capsys):
    lat, lon, h, dip, dec, mag = NEAR_AXIS[0]
    with pytest.raises(PM.FitError) as e:
        PM.build(_field_section(dip=dip, decl=dec, mag=mag))
    msg = str(e.value)
    assert msg.startswith("plasma_mesh.field at the centre (-43.6, 170.1397): the fitted "
                          "northern magnetic pole (colatitude ") and "tilted at least" in msg
    argv = ["fit", "--site=%r,%r" % (lat, lon), "--height-km", "200",
            "--field=%r,%r,%r" % (dip, dec, mag)]
    assert PM.main(argv) == 3
    err = capsys.readouterr().err
    assert "fit refused" in err and "of the geographic axis" in err, err


def _stated_pole(colat):
    return _section(pole=dict(_section()["pole"], value={"colat_deg": colat,
                                                         "lon_deg": 287.32}))


@pytest.mark.parametrize("colat", [0.0, 1e-12, PM.POLE_AXIS_MIN_DEG * (1.0 - 1e-6),
                                   180.0 - PM.POLE_AXIS_MIN_DEG * (1.0 - 1e-6),
                                   179.9999999999, 180.0])
def test_a_stated_pole_near_the_axis_is_refused(colat):
    # the file reader refuses only 0 and 180; the generator built 1e-12 deg with 15
    # lines over 3.43 deg of magnetic longitude instead of 9 over 1.96
    with pytest.raises(PM.SpecError) as e:
        PM.build(_stated_pole(colat))
    msg = str(e.value)
    assert msg.startswith("plasma_mesh.pole: the stated northern magnetic pole (colatitude "
                          "%r deg" % colat) and "of the geographic axis" in msg, msg


def test_a_stated_pole_just_outside_the_axis_bound_is_placed():
    # controls at both ends of the axis: placed as the aligned geometry gives
    dphi = 20e3 / ((A + 80e3) * math.cos(math.radians(43.6)))
    for colat, cls in ((PM.POLE_AXIS_MIN_DEG * (1.0 + 1e-6), 2),
                       (180.0 - PM.POLE_AXIS_MIN_DEG * (1.0 + 1e-6), 1)):
        hdr, _x1, _x2, x3 = PM.build(_stated_pole(colat))
        assert (hdr["pole_colat"], hdr["class"], hdr["lx3all"]) == (colat, cls, 9)
        assert abs((x3[-3] - x3[2]) / (8.0 * dphi) - 1.0) < 1e-3


@pytest.mark.parametrize("dip,frag", [
    (-89.99, "contains the magnetic pole"),     # a traceback (math domain error) before
    (-89.9, "contains the magnetic pole"),      # refusal code 11, p not positive, before
    (-89.5, "with their ghost lines reach p = "),
])
def test_a_centre_near_the_magnetic_pole_is_refused_by_the_placement(dip, frag):
    with pytest.raises(PM.SpecError) as e:
        PM.build(_field_section(dip=dip))
    assert type(e.value) is PM.SpecError and frag in str(e.value), str(e.value)
    hdr = PM.build(_field_section(dip=-89.0))[0]   # control: 222 km from the pole
    assert hdr["class"] == 2


@pytest.mark.parametrize("edit,frag", [
    ({"field": {"value": {"dip_deg": -69.15, "decl_deg": 23.85, "mag_T": 5.25e-5,
                          "height_km": 200.0}}}, "plasma_mesh.field.provenance"),
    ({"field": {"value": {"dip_deg": -69.15, "decl_deg": 23.85, "mag_T": 5.25e-5},
                "provenance": "user-stated"}}, "takes exactly dip_deg"),
    ({"field": {"value": {"dip_deg": -69.15, "decl_deg": 23.85, "mag_T": 0.0,
                          "height_km": 200.0}, "provenance": "user-stated"}},
     "plasma_mesh.field at the centre (-43.6, 170.1397): the magnitude 0.0 T"),
    ({"field": {"value": {"dip_deg": 69.15, "decl_deg": 23.85, "mag_T": 5.25e-5,
                          "height_km": 200.0}, "provenance": "user-stated"}},
     "reversed polarity"),
])
def test_section_field_refusals(edit, frag):
    sec = _section()
    del sec["pole"], sec["moment_Am2"]
    sec.update(edit)
    with pytest.raises(PM.SpecError) as e:
        PM.build(sec)
    assert frag in str(e.value), str(e.value)


def test_section_states_one_dipole():
    both = _field_section()
    both["pole"] = _section()["pole"]
    with pytest.raises(PM.SpecError) as e:
        PM.build(both)
    assert "not both" in str(e.value)
    neither = _section()
    del neither["pole"], neither["moment_Am2"]
    with pytest.raises(PM.SpecError) as e:
        PM.build(neither)
    assert "neither" in str(e.value)


def test_field_path_gives_the_bytes_of_the_stated_pole(tmp_path):
    info = {}
    sec = _field_section()
    hdr, x1, x2, x3 = PM.build(sec, info=info)
    fit = info["fit"]
    box = sec["footprint"]["box"]
    assert info["site"] == (box["ctr_lat_deg"], box["ctr_lon_deg"])
    assert fit == PM.fit_field(box["ctr_lat_deg"], box["ctr_lon_deg"], 200e3, -69.15, 23.85,
                               5.25e-5, A)
    assert (hdr["pole_colat"], hdr["pole_lon"], hdr["moment"], hdr["class"]) == (
        fit["pole_colat"], fit["pole_lon"], fit["moment"], 2)
    stated = json.loads(json.dumps(_section(
        pole={"value": {"colat_deg": fit["pole_colat"], "lon_deg": fit["pole_lon"]},
              "provenance": "derived"},
        moment_Am2={"value": fit["moment"], "provenance": "derived"})))
    pa, pb = str(tmp_path / "field.dat"), str(tmp_path / "stated.dat")
    PM.write_mesh(pa, hdr, x1, x2, x3)
    PM.write_mesh(pb, *PM.build(stated))
    with open(pa, "rb") as fa, open(pb, "rb") as fb:
        assert fa.read() == fb.read()


def _no_libm(monkeypatch):
    """Replace plasma_mesh's math by one whose transcendental functions raise."""
    banned = {"sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
              "exp", "expm1", "log", "log10", "log1p", "log2", "pow", "hypot", "radians",
              "degrees"}

    def refuse(name):
        def f(*a):
            raise AssertionError("math.%s entered the fit" % name)
        return f
    proxy = types.SimpleNamespace(**{k: (refuse(k) if k in banned else getattr(math, k))
                                     for k in dir(math) if not k.startswith("_")})
    monkeypatch.setattr(PM, "math", proxy)


def test_certificate_verdict_uses_no_libm(monkeypatch):
    # the certificate's verdict, near its threshold too (sites within 1e-3 deg of the
    # dipole axis, admitted and refused), is a function of the binary64 inputs alone
    sample = CASES[::3] + [(-43.6, 170.1, 200e3, d, 23.85, 5.25e-5)
                           for d in (-89.9995, -89.99995, -89.99998, -89.99999)]

    def verdict(c):
        try:
            return PM.fit_field(*(c + (A,)))
        except PM.FitError as e:
            return str(e)
    want = [verdict(c) for c in sample]
    assert any(isinstance(v, str) for v in want) and any(isinstance(v, dict) for v in want)
    _no_libm(monkeypatch)
    assert [verdict(c) for c in sample] == want


def test_inversion_uses_no_libm_and_is_correctly_rounded(monkeypatch):
    sample = [c for c in CASES[::3]]
    want = [PM.fit_dipole(*(c + (A,))) for c in sample]
    _no_libm(monkeypatch)
    assert [PM.fit_dipole(*(c + (A,))) for c in sample] == want
    from decimal import Context
    monkeypatch.setattr(PM, "_CTX", Context(prec=80))
    assert [PM.fit_dipole(*(c + (A,))) for c in sample] == want


def test_fit_command_and_departure_report(capsys):
    lat, lon, h, dip, dec, mag = -43.6, 170.1, 200e3, -69.15, 23.85, 5.25e-5
    argv = ["fit", "--site=%r,%r" % (lat, lon), "--height-km", "200",
            "--field=%r,%r,%r" % (dip, dec, mag), "--box", "380,64",
            "--report-height-km", "200", "--report-height-km", "550"]
    assert PM.main(argv) == 0
    out = capsys.readouterr().out.splitlines()
    fit = PM.fit_field(lat, lon, h, dip, dec, mag, A)
    assert any(ln.startswith("FIT pole_colat_deg %r pole_lon_deg %r moment_Am2 %r"
                             % (fit["pole_colat"], fit["pole_lon"], fit["moment"]))
               for ln in out), out
    rows = [ln.split() for ln in out if ln.startswith("DEPARTURE ")][2:]
    assert len(rows) == 18
    pts = PM.box_points(lat, lon, 380.0, 64.0, A)
    for k, (label, la, lo) in enumerate(pts):
        r200 = [float(v) for v in rows[k][-10:]]
        r550 = [float(v) for v in rows[k + 9][-10:]]
        assert abs(r200[0] - la) < 1e-6 and abs(r200[1] - lo) < 1e-6
        d, D, F = _rotation_field(la, lo, 200e3, fit["pole_colat"], fit["pole_lon"],
                                  fit["moment"])
        assert abs(r200[3] - d) < 1e-5 and abs(r200[4] - D) < 1e-5
        assert abs(r200[5] / F - 1.0) < 1e-6
        # the magnitude falls as 1/r^3 along the radius, the direction unchanged
        assert abs(r550[5] / r200[5] - ((A + 200e3) / (A + 550e3)) ** 3) < 3e-6
        assert abs(r550[3] - r200[3]) < 2e-5 and abs(r550[4] - r200[4]) < 2e-5
    # at the centre, at the field's height, no departure in dip, declination or angle
    assert all(abs(float(v)) < 1e-5 for v in rows[0][-4:-2] + rows[0][-1:]), rows[0]
    assert max(float(r[-1]) for r in rows[:9]) > 1.0          # the NZ3D-sized box corners


@pytest.mark.parametrize("argv,frag", [
    (["fit", "--site=-43.6,170.1", "--height-km", "200", "--field=-90,23.85,5.25e-5"],
     "on the dipole axis"),
    (["fit", "--site=-43.6,170.1", "--height-km", "200", "--field=-69.15,23.85,0"],
     "not positive"),
    (["fit", "--site=-43.6,170.1", "--field=-69.15,23.85,5.25e-5"], "missing: height_km"),
    (["fit", "--site=-43.6,170.1", "--height-km", "200", "--field=-69.15,23.85"],
     "--field takes 3"),
    (["fit", "--site=-43.6,170.1", "--height-km", "200", "--field=-69.15,23.85,5.25e-5",
      "--report-height-km", "-5", "--box", "10,10"], "report-height-km"),
])
def test_fit_command_refusals(argv, frag, capsys):
    assert PM.main(argv) == 3
    err = capsys.readouterr().err
    assert "fit refused" in err and frag in err, err


def test_fit_command_from_a_specification(tmp_path, capsys):
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps({"plasma_mesh": _field_section()}))
    assert PM.main(["fit", str(p)]) == 0
    out = capsys.readouterr().out
    assert out.count("DEPARTURE corner") == 4 and "site lat -43.6 lon 170.1397" in out
    p.write_text(json.dumps({"plasma_mesh": _section()}))
    assert PM.main(["fit", str(p)]) == 3
    assert "nothing to fit" in capsys.readouterr().err
    assert PM.main(["fit", str(p), "--height-km", "200"]) == 3
    assert "not combined" in capsys.readouterr().err


def test_field_at_the_centre_of_a_grid_dat(tmp_path, capsys):
    # a shell grid.dat footprint: the fit is taken at its frame reference point, on its
    # sphere, and the fit mode reports at the corners of its node lattice
    import test_grid_header as TGH                    # the generation-3 fixture writer
    g = tmp_path / "grid.dat"
    TGH.write_grid(g, TGH.gen3_record(pole=2)[0])
    fr = TGH.FRAME
    sec = _field_section(R_earth_m=fr["R_earth"])
    sec["footprint"] = {"grid_dat": str(g)}
    info = {}
    hdr = PM.build(sec, info=info)[0]
    fit = PM.fit_field(fr["lat_ref"], fr["lon_ref"], 200e3, -69.15, 23.85, 5.25e-5,
                       fr["R_earth"])
    assert info["site"] == (fr["lat_ref"], fr["lon_ref"]) and info["fit"] == fit
    assert (hdr["pole_colat"], hdr["pole_lon"], hdr["moment"]) == (
        fit["pole_colat"], fit["pole_lon"], fit["moment"])
    p = tmp_path / "case-spec.json"
    p.write_text(json.dumps({"plasma_mesh": sec}))
    assert PM.main(["fit", str(p)]) == 0
    out = capsys.readouterr().out
    assert out.count("DEPARTURE corner") == 4 and out.count("DEPARTURE centre") == 1


def test_spec_check_audits_the_field():
    import spec_check as SC  # noqa: E402  (skill/warmx/scripts, conftest.py)
    sec = _field_section()
    assert SC.plasma_mesh_audit({"plasma_mesh": sec}) == ([], 0)
    for bad, key in ((dict(sec, field=dict(sec["field"], provenance="guessed")),
                      "plasma_mesh.field"),
                     (dict(sec, field=dict(sec["field"], provenance="defaulted",
                                           rationale="")),
                      "plasma_mesh.field"),
                     (dict(sec, pole=_section()["pole"]), "two statements")):
        issues, silent = SC.plasma_mesh_audit({"plasma_mesh": bad})
        assert silent == 1 and len(issues) == 1 and key in issues[0], issues
    neither = {k: v for k, v in sec.items() if k != "field"}
    issues, silent = SC.plasma_mesh_audit({"plasma_mesh": neither})
    assert silent == 2 and "plasma_mesh.pole" in issues[0], issues


def test_spec_check_compares_the_field_with_the_deck():
    import spec_check as SC  # noqa: E402
    deck = {k: {"value": v, "provenance": "measured"} for k, v in (
        ("b_dip", -69.15), ("b_decl", 23.85), ("b_mag", 5.25e-5), ("lat_ref", -43.6),
        ("lon_ref", 170.1))}
    box = dict(_section()["footprint"]["box"], ctr_lon_deg=170.1)
    same = _field_section(footprint={"box": box})
    rows = SC.plasma_mesh_field_check({"plasma_mesh": same, "physical_decisions": deck})
    assert len(rows) == 1 and rows[0][1] and len(rows[0]) == 3, rows
    # another declination, over the fa_m box (centred 0.0397 deg east of lon_ref)
    rows = SC.plasma_mesh_field_check({"plasma_mesh": _field_section(decl=24.203),
                                       "physical_decisions": deck})
    assert not rows[0][1] and rows[0][3] == "warn", rows
    assert "decl_deg 24.203, b_decl 23.85" in rows[0][2], rows
    assert "box centre (-43.6, 170.1397), (lat_ref, lon_ref) (-43.6, 170.1)" in rows[0][2]
    # nothing to compare: the deck states no field, or the section states the pole
    assert SC.plasma_mesh_field_check({"plasma_mesh": same}) == []
    assert SC.plasma_mesh_field_check({"plasma_mesh": _section(),
                                       "physical_decisions": deck}) == []
