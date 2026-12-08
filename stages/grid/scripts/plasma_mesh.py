#!/usr/bin/env python3
"""plasma_mesh.py - the plasma mesh file plasma_mesh.dat: generator, reader and checks.

Recurring task: build the node lines of the dipole field-aligned plasma mesh of a case
(the carried mesh of issue #1051, ``src/ionosphere/fa_mesh/``) from the ``plasma_mesh``
section of its ``case-spec.json`` or from explicit arguments, write them with the pole, the
moment, the radius, the active bottom and the stamps as ``plasma_mesh.dat``, and check such
a file with every refusal of the solver's reader.

    plasma_mesh.py plan  <case-spec.json> [--grid-dat grid.dat]           geometry, counts, blocks, memory
    plasma_mesh.py make  <case-spec.json> [--grid-dat grid.dat] -o FILE   write the file
    plasma_mesh.py make  --kind open --box LAT,LON,HE,HN ... -o FILE      the same from explicit arguments
    plasma_mesh.py check FILE [--grid LID2xLID3 ...] [--retired]          refusals; process grids; retired tests
    plasma_mesh.py fit   --site LAT,LON --height-km H --field DIP,DECL,MAG [--box HE,HN]
                         [--report-height-km H ...] [--R-earth-m R]       the dipole fitted to a stated field
    plasma_mesh.py fit   <case-spec.json> [--grid-dat grid.dat] [--report-height-km H ...]

Exit status: 0 done; 1 a file refused (``check``: the code of ``fa_mesh_file.f`` and its
sentence on stderr); 2 usage; 3 a specification or a stated field refused (its sentence).

**The fitted dipole** (the owner's rule: the pole and the moment of a case are fitted to
the field it states at its domain centre).  The stated field at a site (geographic
latitude, east longitude, height h above the sphere a, 6 371 000 m for the carried mesh):
the dip I in degrees, positive downward, so negative in the southern magnetic hemisphere
(the sign of the decks' ``b_dip``); the declination D in degrees, positive east of
geographic north (``b_decl``); the magnitude F in tesla (``b_mag``); both angles in the
local spherical frame of the sphere (radial up, geographic north on the sphere).  The
tracked decks' ``b_dip``, ``b_decl``, ``b_mag`` are the IGRF field in the geodetic frame;
read here they carry that frame's difference (at the New Zealand site 0.31 deg in dip and
0.35 deg in declination, which moves the fitted pole 0.36 deg in colatitude and 1.08 deg
in longitude).  A centred dipole of
moment m = -M n, n the unit vector of its northern pole, gives at magnetic colatitude
theta tan I = 2 cot theta, a horizontal field pointing along the great circle toward the
pole, and F = mu0 M (1 + 3 cos^2 theta)^(1/2) / (4 pi r^3), r = a + h, mu0 = 4 pi 1e-7.
So :func:`fit_dipole` takes theta = atan2(2 cos I, sin I), places the pole at angular
distance theta from the site on the bearing D, and M from F; the fit is unique, and it is
evaluated in the decimal arithmetic below, so the pole and the moment written into the
header do not depend on the host.  :func:`fit_field` adds the certificate: the forward
evaluation :func:`dipole_field` (the field vector in Cartesian components, no formula of
the inversion, in the same decimal arithmetic, so its verdict does not depend on the host)
reproduces I and D within :data:`CERT_DEG` and F within :data:`CERT_REL` relative.  The
two share the decimal elementary functions, not a formula: an error of those is caught
by the tests' frame-rotation check (``math``), not by the certificate.
Refused, one sentence each: a value not finite; a site latitude of +-90 deg (no
geographic north); a height below the sphere; a magnitude not positive; a dip of +-90 deg
(the site on the dipole axis: the declination cannot place the pole); a fitted northern
pole at or south of the geographic equator (a field of reversed polarity: a dip of the
wrong sign, or a declination pointing away from the northern magnetic pole); a fitted
pole within :data:`POLE_AXIS_MIN_DEG` of the geographic axis (:func:`build` refuses a
stated pole within it of either end by the same sentence); a fit the certificate
refuses (ill-conditioned near the dipole axis).  The axis bound is a chosen tolerance on
the error of the carried transform: ``fa_dipole.f fa_geomag2geog()`` (mirrored by
:meth:`Dipole.geog2geomag`) divides an arc cosine's argument by the sine of the pole
colatitude c, and near the pole's meridian the arc cosine turns its rounding into an
angular position error of a node up to (8 eps / sin c)^(1/2), eps = 2**-52 (the
per-point bound of ``fa_verify.f g11bf()``; measured near (eps / sin c)^(1/2)), which
grows without bound toward the axis, where an aligned dipole (declination 0,
tan I = 2 tan lat) fits a pole at 1e-14 deg, whose mesh of the fa_m box would span 270
deg of magnetic longitude instead of 2.  The bound 1e-3 deg is chosen so that this
worst-case scatter is at most 1.0e-5 rad, 64 m on the sphere (24 m measured): 3.2e-3 of
the 20 km lateral cell of the fa_m mesh, at most 1e-2 of a cell where d_lateral_km is
6.4 or more; the scatter is absolute, so a finer mesh about a pole that near the axis
carries a proportionally larger fraction of its cell.  The fitted poles of the present
field (IGRF-14 at 200 km on a 2.5 deg grid) lie at least 0.086 deg from the axis (at
most 6.9 m).  A dip of 0 is admitted: the pole lies a
quarter circle away on the bearing D (an open mesh there is refused by the placement,
which finds no hemisphere).  The fit
matches the field at one point; ``fit --box`` prints the fitted dipole's dip, declination
and magnitude, and their departures from the stated field, at the corners and edge
midpoints of a lateral box (the generator's equirectangular map about the site) at each
stated height.

**The file** (``fa_mesh_file.f`` states it; this module mirrors it).  1 024 bytes of header,
eight lines of 128 bytes (text left-justified, blank-padded to 127 characters, a newline at
bytes 128, 256, ..., 1 024)::

    # warmx_plasma_mesh form= 1 class= I lx1= I lx2all= I lx3all= I
    # R_earth= R pole_colat= R pole_lon= R
    # moment= R alt_null= R ctr_lat= R
    # ctr_lon= R
    # body_bytes= I body_s1= I body_s2= I
    # neutral_bytes= I neutral_s1= I neutral_s2= I
    # generator= <token>
    #

then the body: x1(-1:lx1+2) (q), x2all(-1:lx2all+2) (p), x3all(-1:lx3all+2) (magnetic
longitude phi, radians) as IEEE binary64 little-endian.  ``I`` is ``'%d'`` (Fortran ``I0``),
``R`` is ``format(v, '24.16E')`` (Fortran ``ES24.16E2``; a value that is not finite or whose
exponent needs three digits is refused, code 5).  class: 0 closed, 1 open inverted
(northern), 2 open non-inverted (southern).  body_s1, body_s2: the Fletcher-64 sums of the
body (``report_stamp.fletcher64_bytes()``, ``fileop_subs.f fletcher64_fold()``);
neutral_*: ``report_stamp.fletcher64()`` of the ``grid.dat`` the footprint was taken from,
or -1, 0, 0 for a stated box.  The body stamp binds the body, not the header.  Refusal
codes (:class:`MeshFileError` ``.code``): 1 missing or unreadable; 2 not a plasma mesh file
of form 1; 3 a header key absent or unreadable, or counts whose body exceeds 2**31 - 1
32-bit words; 4 a size or the class invalid (lx1 below 2, lx2all or lx3all below 1); 5 a
value not finite or not renderable; 6 R_earth not positive; 7 the pole refused
(``coord_geometry.f cg_frame_set()``, here ``geo.frame_set()``) or on the geographic axis;
8 the moment not positive; 9 body or file size inconsistent; 10 body stamp mismatch; 11 a node
line not finite or not strictly increasing, or a p node not positive; 12 a process grid
inadmissible; 13 the class disagrees with the lines (``check`` only, the test of
``fa_mesh.f``); 15 a neutral stamp field invalid.

**Bytes independent of the host.**  Header values the specification states (R_earth,
the pole, the moment, alt_null, the centre) are decimal text parsed by ``float()``
(correctly rounded) and written with 17 significant digits, which every correctly rounded
reader (Python, gfortran) takes back to the same binary64.  Every node is formed from
those binary64 values by IEEE operations (+, -, *, /, ``math.sqrt``, ``math.floor``,
``math.fmod``: correctly rounded or exact on every IEEE 754 host) and by the elementary
functions of this module (:func:`d_sin`, :func:`d_cos`, :func:`d_atan`, :func:`d_asin`,
:func:`d_acos`, :func:`d_tanh`), evaluated in 40-digit decimal arithmetic (``decimal``,
a specified, platform-independent arithmetic) and rounded once to binary64.  No ``libm``
function, no numpy ufunc and no ``**`` enters a written value, so the body is the same
on every host.  Exception: a footprint taken from a ``grid.dat`` maps the neutral nodes
through ``geo.py`` (``math`` trigonometry); its (p, phi) extremes are rounded outward to a
multiple of 2**-30 before any node is formed, so a host difference of a few ulps changes
the file only when an extreme lies within those ulps of a multiple (about one case in
10**6).

**Placement** (both hemispheres): the centre's magnetic colatitude decides the hemisphere
(south: class 2, north: class 1, mirrored, q -> -q); lateral spacing ``d_lateral_km`` at
``z_bottom_km`` over the centre; x1 by the altitude rule ``dz = 10 + 8 tanh((z - 500)/150)``
km along the middle line from the bottom (``z_bottom_km`` on the largest p) to the top
(``z_top_km`` on the smallest p), the last interval merged into the one before when shorter
than half a step; p uniform over the footprint; phi uniform, or a uniform core of half-width
``core_km`` then a geometric ``stretch``; counts rounded up to multiples of the process
grids' factors (the least common multiple of the listed lid2, of the listed lid3) and to at
least two cells per block; two ghost nodes each side at the edge spacing (a sheet's p ghosts
at the lateral spacing).  ``sheet``: one p line through ``z_line_km`` over the centre.
``closed``: ``n_lines`` lines through the column ``z_bottom_km`` .. ``z_top_km`` over the
centre, q from foot to foot, symmetric about the apex.  Refused by one sentence each, an
open mesh or a sheet: whose footprint contains the magnetic pole (the magnetic longitudes
of its samples span 180 deg or more about the centre; p is unbounded at the pole); whose
p lines, with their ghost lines, reach p <= 0 (the p step of the lateral spacing at the
centre too large near the pole).

The ``plasma_mesh`` section (the specification's, or built from the arguments)::

    {"kind": "open" | "sheet" | "closed",
     "footprint": {"box": {"ctr_lat_deg": .., "ctr_lon_deg": .., "half_east_km": ..,
                           "half_north_km": ..}}  |  {"grid_dat": "grid.dat"},
     "d_lateral_km": .., "z_bottom_km": .., "z_top_km": ..,
     "core_km": .., "stretch": ..,          (optional, open only, both or neither)
     "z_line_km": ..,                       (sheet)
     "n_lines": ..,                         (closed)
     "R_earth_m": .., "alt_null_m": .., "process_grids": [[lid2, lid3], ...],
     "field": {"value": {"dip_deg": .., "decl_deg": .., "mag_T": .., "height_km": ..},
               "provenance": .., "rationale": ..},
       or
     "pole": {"value": {"colat_deg": .., "lon_deg": ..}, "provenance": .., "rationale": ..},
     "moment_Am2": {"value": .., "provenance": .., "rationale": ..},
     "generator": ".."}                     (optional token; default plasma_mesh.py@<commit>)

The section states either ``field``, the field at the mesh centre (the box centre, or the
reference point of the ``grid.dat`` frame) at ``height_km`` above the sphere ``R_earth_m``,
from which the pole and the moment are fitted (``plan`` and ``make`` print the fit and its
certificate), or ``pole`` and ``moment_Am2``; the same pole and moment give the same bytes
by either path.

Core dependencies: numpy; grid_io.py, geo.py (postprocess) and report_stamp.py (report),
imported by path.  Tests: ``skill/stages/grid/tests/test_plasma_mesh.py``, and for the
fitted dipole ``test_plasma_mesh_fit.py``.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
from decimal import Decimal, Context, ROUND_HALF_EVEN, localcontext

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
_PP = os.path.normpath(os.path.join(HERE, "..", "..", "postprocess", "scripts"))
_RP = os.path.normpath(os.path.join(HERE, "..", "..", "report", "scripts"))
for _d in (_PP, _RP):
    if _d not in sys.path:
        sys.path.insert(0, _d)
import grid_io  # noqa: E402  (the grid.dat reader and the header key scan)
import geo  # noqa: E402  (the frame of coord_geometry.f)
import report_stamp as RS  # noqa: E402  (the Fletcher-64 mirror)

#: the header: bytes, line length, form, magic
HDR_BYTES = 1024
HDR_LINE = 128
FORM = 1
MAGIC = b"# warmx_plasma_mesh "
#: integer keys, in the order fa_mesh_file.f fa_mesh_hdr_parse() reads them
INT_KEYS = ("form", "class", "lx1", "lx2all", "lx3all", "body_bytes", "body_s1",
            "body_s2", "neutral_bytes", "neutral_s1", "neutral_s2")
#: real keys, in the same order
REAL_KEYS = ("R_earth", "pole_colat", "pole_lon", "moment", "alt_null", "ctr_lat",
             "ctr_lon")
#: the keys of a default (4-byte) integer in the Fortran record
DEFAULT_INT_KEYS = INT_KEYS[:5]
#: the Fletcher-64 modulus (fileop_subs.f)
F64_MOD = 2147483647
#: the generator token's characters and length
TOKEN_RE = re.compile(r"^[A-Za-z0-9_.@+-]{1,100}$")
_INT_RE = re.compile(r"^[+-]?[0-9]{1,18}$")
_REAL_RE = re.compile(r"^[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([Ee][+-]?[0-9]+)?$")
_WORD_RE = re.compile(r"^[+-]?(nan|inf|infinity)$", re.IGNORECASE)
#: the provenance tags of case-spec.md section 4
PROVENANCE = ("user-stated", "defaulted", "derived", "measured", "corrected")
#: the kinds of mesh the generator places
KINDS = ("open", "sheet", "closed")
#: the outward rounding quantum of a footprint taken from grid.dat
FOOTPRINT_QUANTUM = 2.0 ** -30
#: the sphere of the carried plasma mesh [m]: the radius of ``fit``'s explicit arguments
#: unless ``--R-earth-m`` states another (a specification states its ``R_earth_m``)
SPHERE_M = 6371000.0
#: the keys of a stated field (``plasma_mesh.field.value``)
FIELD_KEYS = ("dip_deg", "decl_deg", "mag_T", "height_km")
#: the certificate of a fit: the forward evaluation at the site reproduces the stated dip
#: and declination within CERT_DEG degrees and the magnitude within CERT_REL relative
CERT_DEG = 1e-9
CERT_REL = 1e-12
#: the least distance of a pole, fitted or stated, from the geographic axis [deg] (module
#: docstring, *The fitted dipole*): a chosen tolerance, at which the carried transform's
#: worst-case node scatter (8 eps/sin c)^(1/2) is 1.0e-5 rad
POLE_AXIS_MIN_DEG = 1e-3


class MeshFileError(ValueError):
    """A refusal of a mesh record or file: ``.code`` the ierr of fa_mesh_file.f,
    ``str()`` the sentence."""

    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class SpecError(ValueError):
    """A ``plasma_mesh`` section the generator refuses (its sentence)."""


class FitError(SpecError):
    """A site or a stated field the dipole fit refuses (its sentence)."""


# --------------------------------------------------------------------------- #
# elementary functions in decimal arithmetic, rounded once to binary64         #
# --------------------------------------------------------------------------- #

_CTX = Context(prec=40, rounding=ROUND_HALF_EVEN)
_PI_D = Decimal("3.141592653589793238462643383279502884197169399375105820974944592")
#: pi rounded to binary64 (math.pi is the same double)
PI = float(_PI_D)


def _dsin(x):
    """sin of the Decimal x (|x| <= 4) by its series, in the active context."""
    s = term = x
    x2 = x * x
    k = 1
    eps = Decimal(10) ** -(_CTX.prec + 2)
    while abs(term) > eps:
        term = -term * x2 / ((2 * k) * (2 * k + 1))
        s += term
        k += 1
    return s


def _dcos(x):
    s = term = Decimal(1)
    x2 = x * x
    k = 1
    eps = Decimal(10) ** -(_CTX.prec + 2)
    while abs(term) > eps:
        term = -term * x2 / ((2 * k - 1) * (2 * k))
        s += term
        k += 1
    return s


def _reduce(x):
    """x - 2 pi k in (-pi, pi], in the active context (x a Decimal)."""
    twopi = 2 * _PI_D
    k = (x / twopi).to_integral_value()
    return x - k * twopi


def _datan(x):
    """atan of the Decimal x in the active context."""
    if x < 0:
        return -_datan(-x)
    if x > 1:
        return _PI_D / 2 - _datan(1 / x)
    for _ in range(3):                      # atan x = 2 atan(x / (1 + sqrt(1 + x^2)))
        x = x / (1 + (1 + x * x).sqrt())
    s = term = x
    x2 = x * x
    k = 1
    eps = Decimal(10) ** -(_CTX.prec + 2)
    while abs(term) > eps:
        term = -term * x2
        s += term / (2 * k + 1)
        k += 1
    return 8 * s


def d_sin(x):
    """sin x for the binary64 x, rounded once to binary64 (host-independent)."""
    with localcontext(_CTX):
        return float(_dsin(_reduce(Decimal(x))))


def d_cos(x):
    """cos x for the binary64 x, rounded once to binary64 (host-independent)."""
    with localcontext(_CTX):
        return float(_dcos(_reduce(Decimal(x))))


def d_atan(x):
    """atan x, rounded once to binary64 (host-independent)."""
    with localcontext(_CTX):
        return float(_datan(Decimal(x)))


def _dasin(x):
    if abs(x) > 1:
        raise ValueError("asin of %r: outside [-1, 1]" % float(x))
    if abs(x) == 1:
        return x * _PI_D / 2
    return _datan(x / (1 - x * x).sqrt())


def d_asin(x):
    """asin x for x in [-1, 1], rounded once to binary64 (host-independent)."""
    with localcontext(_CTX):
        return float(_dasin(Decimal(x)))


def d_acos(x):
    """acos x for x in [-1, 1], rounded once to binary64 (host-independent)."""
    with localcontext(_CTX):
        return float(_PI_D / 2 - _dasin(Decimal(x)))


def d_tanh(x):
    """tanh x, rounded once to binary64 (host-independent)."""
    with localcontext(_CTX):
        if abs(x) > 50.0:
            return math.copysign(1.0, x)
        e = (2 * Decimal(x)).exp()
        return float((e - 1) / (e + 1))


# --------------------------------------------------------------------------- #
# the centred dipole (dipole.f90, geomagnetic.f90 of the reference)            #
# --------------------------------------------------------------------------- #

class Dipole:
    """The pole and the sphere of one mesh: geog2geomag in the reference's formulas,
    the maps between (r, theta) and (q, p), and the inversion by bisection, each in
    the host-independent arithmetic of this module."""

    def __init__(self, R_earth, pole_colat, pole_lon):
        self.R = float(R_earth)
        self.thetan = float(pole_colat) * PI / 180.0
        self.phin = float(pole_lon) * PI / 180.0
        self.ctn, self.stn = d_cos(self.thetan), d_sin(self.thetan)

    def geog2geomag(self, glon, glat):
        """(phi, theta) [rad] of the geographic (glon, glat) [deg]
        (``geomagnetic.f90 geog2geomag()``)."""
        glonwrap = math.fmod(glon, 360.0)
        thetag = PI / 2 - glat * PI / 180.0
        phig = glonwrap * PI / 180.0
        ctg, stg = d_cos(thetag), d_sin(thetag)
        theta = d_acos(max(-1.0, min(1.0, ctg * self.ctn
                                     + stg * self.stn * d_cos(phig - self.phin))))
        st = d_sin(theta)
        if st * self.stn == 0.0:
            return 0.0, theta
        arg = (ctg - d_cos(theta) * self.ctn) / (st * self.stn)
        alpha = d_acos(max(min(arg, 1.0), -1.0))
        phin = self.phin
        if (phin > phig and phin - phig > PI) or (phin < phig and phig - phin < PI):
            phi = PI - alpha
        else:
            phi = alpha + PI
        return phi, theta

    def rtheta2qp(self, r, theta):
        """(q, p) of (r [m], theta [rad]) (``dipole.f90 rtheta2qp()``)."""
        s = d_sin(theta)
        a = self.R / r
        return a * a * d_cos(theta), r / self.R / (s * s)

    def qp2r(self, q, p):
        """r [m] on the line p where |q| is reached, by bisection on r in
        (1e-3 R, p R]: |q| decreases with r along a line."""
        lo, hi = 1e-3 * self.R, p * self.R
        aq = abs(q)
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            a = self.R / mid
            f = a * a * math.sqrt(max(1.0 - mid / (p * self.R), 0.0))
            if f > aq:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def alt(self, q, p):
        """Altitude [m] of the point (q, p)."""
        return self.qp2r(q, p) - self.R

    def h_p(self, r, theta):
        """The metric factor of p [m] (``meshobj_dipole.f90``)."""
        s, c = d_sin(theta), d_cos(theta)
        return self.R * s * s * s / math.sqrt(1.0 + 3.0 * c * c)

    def q_at_alt(self, p, z_km):
        """q < 0 (the southern branch) of the line p at the altitude z [km]."""
        r = self.R + z_km * 1e3
        s2 = r / (p * self.R)
        if s2 > 1.0:
            raise SpecError("the altitude %.6g km lies above the apex of the line p = %.9g"
                            % (z_km, p))
        th = PI - d_asin(math.sqrt(s2))
        return self.rtheta2qp(r, th)[0]


def dz_rule_km(z_km):
    """The x1 spacing rule, dz = 10 + 8 tanh((z - 500)/150) km."""
    return 10.0 + 8.0 * d_tanh((z_km - 500.0) / 150.0)


def _wrap(a):
    """a - 2 pi k in (-pi, pi] (binary64 operations)."""
    twopi = 2.0 * PI
    a = math.fmod(a, twopi)
    if a > PI:
        a -= twopi
    elif a <= -PI:
        a += twopi
    return a


def with_ghosts(x):
    """x with two ghost nodes each side at the edge spacing."""
    d0 = x[1] - x[0]
    d1 = x[-1] - x[-2]
    return [x[0] - 2.0 * d0, x[0] - d0] + list(x) + [x[-1] + d1, x[-1] + 2.0 * d1]


def q_nodes_line(dip, p_ref, qa, qb):
    """Nodes from q = qa to q = qb (qa < qb, both < 0 or qb = 0) along the line p_ref,
    spaced by the altitude rule; the last interval merged into the one before when it
    is shorter than half a step."""
    nodes = [qa]
    q = qa
    while True:
        r = dip.qp2r(q, p_ref)
        dz = dz_rule_km((r - dip.R) / 1e3)
        dq = 1e-6 * max(abs(q), 1e-3)
        r2 = dip.qp2r(q + dq, p_ref)
        dzdq = (r2 - r) / 1e3 / dq
        if dzdq == 0.0:
            raise SpecError("the line p = %.9g is degenerate at q = %.9g" % (p_ref, q))
        step = dz / abs(dzdq)
        if q + step >= qb:
            if len(nodes) > 1 and qb - q < 0.5 * step:
                nodes.pop()
            break
        q = q + step
        nodes.append(q)
    nodes.append(qb)
    return nodes


# --------------------------------------------------------------------------- #
# the dipole fitted to a stated field (module docstring, *The fitted dipole*)  #
# --------------------------------------------------------------------------- #

def _datan2(y, x):
    """atan2 of the Decimals y, x in (-pi, pi], in the active context."""
    if x > 0:
        return _datan(y / x)
    if x < 0:
        return _datan(y / x) + (_PI_D if y >= 0 else -_PI_D)
    if y > 0:
        return _PI_D / 2
    if y < 0:
        return -_PI_D / 2
    return Decimal(0)


def _fit_inputs(lat, lon, height_m, dip, decl, mag, R):
    """FitError, one sentence, for a site or a stated field the fit refuses."""
    for name, v in (("the site latitude", lat), ("the site longitude", lon),
                    ("the height", height_m), ("the dip", dip), ("the declination", decl),
                    ("the magnitude", mag), ("the sphere radius", R)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise FitError("%s = %r is not a finite number" % (name, v))
    if not -90.0 < lat < 90.0:
        raise FitError("the site latitude %r deg is not strictly between -90 and 90: at a "
                       "geographic pole geographic north, and so the declination, is "
                       "undefined" % lat)
    if not R > 0.0:
        raise FitError("the sphere radius %r m is not positive" % R)
    if not height_m >= 0.0:
        raise FitError("the height %r m lies below the sphere of radius %r m"
                       % (height_m, R))
    if not mag > 0.0:
        raise FitError("the magnitude %r T is not positive" % mag)
    if not -90.0 < dip < 90.0:
        raise FitError("the dip %r deg is not strictly between -90 and 90: at +-90 deg the "
                       "site lies on the dipole axis, where the horizontal field vanishes "
                       "and the declination cannot place the pole (the fit is singular)"
                       % dip)


def fit_dipole(lat, lon, height_m, dip, decl, mag, R=SPHERE_M):
    """The centred dipole that gives the stated field at the site (module docstring,
    *The fitted dipole*): a dict of ``pole_colat`` and ``pole_lon`` [deg] (the
    geographic colatitude and east longitude in [0, 360) of its northern pole),
    ``moment`` [A m^2] and ``mag_colat`` [deg] (the site's magnetic colatitude).
    Every value is formed in decimal arithmetic and rounded once to binary64, so it does
    not depend on the host.  FitError, one sentence each, for the refusals of the
    module docstring but the certificate's (:func:`fit_field`)."""
    _fit_inputs(lat, lon, height_m, dip, decl, mag, R)
    with localcontext(_CTX):
        d2r = _PI_D / 180
        inc = Decimal(dip) * d2r
        th = _datan2(2 * _dcos(inc), _dsin(inc))          # in (0, pi)
        st, ct = _dsin(th), _dcos(th)
        dd = _reduce(Decimal(decl) * d2r)
        sd, cd = _dsin(dd), _dcos(dd)
        p1 = Decimal(lat) * d2r
        sp1, cp1 = _dsin(p1), _dcos(p1)
        sp2 = max(Decimal(-1), min(Decimal(1), sp1 * ct + cp1 * st * cd))
        colat = 90 - _dasin(sp2) / d2r
        plon = (Decimal(lon) + _datan2(sd * st * cp1, ct - sp1 * sp2) / d2r) % 360
        if plon < 0:
            plon += 360
        r = Decimal(R) + Decimal(height_m)
        # M = 4 pi r^3 F / (mu0 (1 + 3 cos^2 theta)^(1/2)), mu0/(4 pi) = 1e-7
        moment = r * r * r * Decimal(mag) / (Decimal("1e-7") * (1 + 3 * ct * ct).sqrt())
        out = {"pole_colat": float(colat), "pole_lon": float(plon),
               "moment": float(moment), "mag_colat": float(th / d2r)}
    if out["pole_lon"] >= 360.0:
        out["pole_lon"] = 0.0
    if not out["pole_colat"] < 90.0:
        raise FitError("the fitted northern magnetic pole lies at colatitude %.6f deg, at or "
                       "south of the geographic equator: the stated dip and declination "
                       "describe a field of reversed polarity (a dip of the wrong sign: it "
                       "is positive downward, negative in the southern magnetic hemisphere; "
                       "or a declination pointing away from the northern magnetic pole, "
                       "about 180 deg from its bearing)" % out["pole_colat"])
    why = axis_refusal("fitted", out["pole_colat"], out["pole_lon"])
    if why:
        raise FitError(why)
    return out


def axis_refusal(which, colat, lon):
    """The sentence refusing a northern magnetic pole (`which` ``"fitted"`` or
    ``"stated"``, colatitude and east longitude [deg]) that lies within
    :data:`POLE_AXIS_MIN_DEG` of either end of the geographic axis (module docstring,
    *The fitted dipole*), or None.  A colatitude outside [0, 180] is left to
    :func:`check_mesh` (code 7)."""
    if not 0.0 <= colat <= 180.0 or POLE_AXIS_MIN_DEG <= colat <= 180.0 - POLE_AXIS_MIN_DEG:
        return None
    remedy = ("state a field whose dipole is tilted at least %g deg from the geographic axis "
              "(an axial dipole, declination 0 with tan dip = 2 tan latitude, is not "
              "represented; a measured field is tilted)" if which == "fitted" else
              "state a pole at least %g deg from either end of the geographic axis (an axial "
              "dipole is not represented)") % POLE_AXIS_MIN_DEG
    return ("the %s northern magnetic pole (colatitude %r deg, east longitude %r deg) lies "
            "within %g deg of the geographic axis, where the carried transform "
            "fa_dipole.f fa_geomag2geog(), which divides by the sine of the pole colatitude, "
            "places a node only to (8 eps / sin colatitude)^(1/2) rad, 1.0e-5 rad at the "
            "bound: %s" % (which, colat, lon, POLE_AXIS_MIN_DEG, remedy))


def dipole_field(lat, lon, height_m, pole_colat, pole_lon, moment, R=SPHERE_M):
    """(dip, declination [deg], magnitude [T]) of the centred dipole at the geographic
    point (lat, lon, height above the sphere R), from the field vector
    B = mu0/(4 pi r^3) (3 (m.s) s - m), m = -moment n, in geographic Cartesian
    components projected on the local east, north and up: no formula of
    :func:`fit_dipole`.  Evaluated in the module's decimal arithmetic and rounded once,
    so the certificate's verdict (:func:`fit_field`) does not depend on the host; no
    value it forms is written.  The declination is nan where the horizontal field
    vanishes (a point on the axis)."""
    with localcontext(_CTX):
        d2r = _PI_D / 180

        def unit(la, lo):
            a, b = Decimal(la) * d2r, _reduce(Decimal(lo) * d2r)
            ca, sa, cb, sb = _dcos(a), _dsin(a), _dcos(b), _dsin(b)
            return (ca * cb, ca * sb, sa), (sa, ca, sb, cb)

        def dot(u, v):
            return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
        s, (sla, cla, slo, clo) = unit(lat, lon)
        n = unit(90 - Decimal(pole_colat), pole_lon)[0]
        r = Decimal(R) + Decimal(height_m)
        k = Decimal("1e-7") * Decimal(moment) / (r * r * r)
        ms = -dot(n, s)                                    # (m.s) / moment
        b = [k * (3 * ms * s[i] + n[i]) for i in range(3)]  # - m = + moment n
        east = (-slo, clo, 0)
        north = (-sla * clo, -sla * slo, cla)
        be, bn, bu = dot(b, east), dot(b, north), dot(b, s)
        bh = (be * be + bn * bn).sqrt()
        decl = float(_datan2(be, bn) / d2r) if bh > 0 else float("nan")
        return (float(_datan2(-bu, bh) / d2r), decl, float((bh * bh + bu * bu).sqrt()))


def _ddeg(a, b):
    """a - b [deg] wrapped into (-180, 180]."""
    d = math.fmod(a - b, 360.0)
    if d > 180.0:
        d -= 360.0
    elif d <= -180.0:
        d += 360.0
    return d


def fit_field(lat, lon, height_m, dip, decl, mag, R=SPHERE_M):
    """:func:`fit_dipole` with its certificate: the dict of the fit plus ``forward``
    (dip, declination, magnitude of :func:`dipole_field` at the site) and ``residual``
    (forward minus stated: dip [deg], declination [deg], magnitude relative).
    FitError when a residual exceeds :data:`CERT_DEG` or :data:`CERT_REL`."""
    fit = fit_dipole(lat, lon, height_m, dip, decl, mag, R)
    fwd = dipole_field(lat, lon, height_m, fit["pole_colat"], fit["pole_lon"],
                       fit["moment"], R)
    res = (fwd[0] - dip, _ddeg(fwd[1], decl), fwd[2] / mag - 1.0)
    if not (abs(res[0]) <= CERT_DEG and abs(res[1]) <= CERT_DEG and abs(res[2]) <= CERT_REL):
        raise FitError("the fitted dipole reproduces the stated field at the site only to "
                       "%.3e deg in dip, %.3e deg in declination and %.3e in magnitude "
                       "(certificate %g deg, %g relative): the fit is ill-conditioned there, "
                       "near the dipole axis" % (res[0], res[1], res[2], CERT_DEG, CERT_REL))
    fit["forward"], fit["residual"] = fwd, res
    return fit


def fit_lines(fit, lat, lon, height_m, dip, decl, mag, R):
    """The lines that state a fit: the site and the stated field, the pole and the
    moment (``repr``: a specification that restates them gets the same binary64), the
    forward evaluation and its residuals."""
    f, r = fit["forward"], fit["residual"]
    return [
        "FIT site lat %r lon %r deg, height %.6g km above the sphere %.1f m; stated dip %r "
        "deg, declination %r deg, magnitude %r T" % (lat, lon, height_m / 1e3, R, dip, decl,
                                                     mag),
        "FIT pole_colat_deg %r pole_lon_deg %r moment_Am2 %r (site magnetic latitude %.6f "
        "deg)" % (fit["pole_colat"], fit["pole_lon"], fit["moment"], 90.0 - fit["mag_colat"]),
        "FIT forward at the site: dip %.12f deg, declination %.12f deg, magnitude %.12e T; "
        "residuals %.2e deg, %.2e deg, %.2e relative (certificate %g deg, %g relative): PASS"
        % (f[0], f[1], f[2], r[0], r[1], r[2], CERT_DEG, CERT_REL)]


def box_points(lat, lon, half_east_km, half_north_km, R):
    """(label, lat, lon) [deg] of the centre, the four corners and the four edge
    midpoints of the lateral box about (lat, lon), on the local equirectangular plane of
    the generator's stated box (:func:`_box_samples`)."""
    cosc = d_cos(lat * PI / 180.0)
    out = []
    for label, x, y in (("centre", 0.0, 0.0), ("corner SW", -1, -1), ("corner SE", 1, -1),
                        ("corner NE", 1, 1), ("corner NW", -1, 1), ("edge W", -1, 0),
                        ("edge E", 1, 0), ("edge S", 0, -1), ("edge N", 0, 1)):
        xe, yn = x * half_east_km, y * half_north_km
        out.append((label, lat + (yn * 1e3 / R) * 180.0 / PI,
                    lon + (xe * 1e3 / (R * cosc)) * 180.0 / PI))
    return out


def departure_lines(fit, dip, decl, mag, points, heights_m, R):
    """Lines: at each point and height, the fitted dipole's dip, declination and
    magnitude and their departures from the field stated at the centre (dip and
    declination in degrees, the magnitude relative, and the angle between the two
    directions, the stated one applied in the point's local frame)."""
    i0, d0 = math.radians(dip), math.radians(decl)
    u0 = (math.cos(i0) * math.sin(d0), math.cos(i0) * math.cos(d0), -math.sin(i0))
    out = ["DEPARTURE of the fitted dipole from the field stated at the centre (dip %r deg, "
           "declination %r deg, magnitude %r T)" % (dip, decl, mag),
           "DEPARTURE %-10s %11s %12s %8s %10s %10s %12s %9s %9s %10s %9s"
           % ("point", "lat", "lon", "h km", "dip", "decl", "|B| T", "dI deg", "dD deg",
              "d|B|/|B|", "angle deg")]
    for h in heights_m:
        for label, la, lo in points:
            d, D, F = dipole_field(la, lo, h, fit["pole_colat"], fit["pole_lon"],
                                   fit["moment"], R)
            ii, dd = math.radians(d), math.radians(D)
            u = (math.cos(ii) * math.sin(dd), math.cos(ii) * math.cos(dd), -math.sin(ii))
            c = max(-1.0, min(1.0, sum(a * b for a, b in zip(u, u0))))
            out.append("DEPARTURE %-10s %11.6f %12.6f %8.2f %10.5f %10.5f %12.6e %+9.5f "
                       "%+9.5f %+10.3e %9.5f"
                       % (label, la, lo, h / 1e3, d, D, F, d - dip, _ddeg(D, decl),
                          F / mag - 1.0, math.degrees(math.acos(c))))
    return out


# --------------------------------------------------------------------------- #
# the specification                                                            #
# --------------------------------------------------------------------------- #

_SECTION_KEYS = {"kind", "footprint", "d_lateral_km", "z_bottom_km", "z_top_km",
                 "core_km", "stretch", "z_line_km", "n_lines", "R_earth_m",
                 "alt_null_m", "process_grids", "pole", "moment_Am2", "field", "generator"}
_BOX_KEYS = ("ctr_lat_deg", "ctr_lon_deg", "half_east_km", "half_north_km")


def _num(sec, key, where="plasma_mesh"):
    v = sec.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise SpecError("%s.%s is absent or not a number" % (where, key))
    v = float(v)
    if not math.isfinite(v):
        raise SpecError("%s.%s = %r is not finite" % (where, key, v))
    return v


def _decision(sec, key):
    d = sec.get(key)
    if not isinstance(d, dict) or "value" not in d:
        raise SpecError("plasma_mesh.%s must be an object with value, provenance and "
                        "(when defaulted) rationale" % key)
    prov = d.get("provenance")
    if prov not in PROVENANCE:
        raise SpecError("plasma_mesh.%s.provenance = %r is not one of %s"
                        % (key, prov, ", ".join(PROVENANCE)))
    if prov == "defaulted" and not str(d.get("rationale", "")).strip():
        raise SpecError("plasma_mesh.%s is defaulted without a rationale" % key)
    return d["value"]


def _lcm(vals):
    m = 1
    for v in vals:
        m = m * v // math.gcd(m, v)
    return m


def check_section(sec):
    """The validated section as a dict of plain values, or SpecError naming the first
    field refused."""
    if not isinstance(sec, dict):
        raise SpecError("plasma_mesh must be an object")
    extra = sorted(set(sec) - _SECTION_KEYS)
    if extra:
        raise SpecError("plasma_mesh holds unknown keys: %s" % ", ".join(extra))
    s = {}
    kind = sec.get("kind")
    if kind not in KINDS:
        raise SpecError("plasma_mesh.kind = %r is not one of %s" % (kind, ", ".join(KINDS)))
    s["kind"] = kind
    fp = sec.get("footprint")
    if not isinstance(fp, dict) or len(fp) != 1 or not set(fp) <= {"box", "grid_dat"}:
        raise SpecError("plasma_mesh.footprint must be {\"box\": {...}} or "
                        "{\"grid_dat\": \"<path>\"}")
    if "box" in fp:
        box = fp["box"]
        if not isinstance(box, dict) or set(box) != set(_BOX_KEYS):
            raise SpecError("plasma_mesh.footprint.box takes exactly %s"
                            % ", ".join(_BOX_KEYS))
        b = {k: _num(box, k, "plasma_mesh.footprint.box") for k in _BOX_KEYS}
        if not -90.0 < b["ctr_lat_deg"] < 90.0:
            raise SpecError("footprint.box.ctr_lat_deg = %r lies outside (-90, 90)"
                            % b["ctr_lat_deg"])
        if not b["half_east_km"] > 0.0 or not b["half_north_km"] >= 0.0:
            raise SpecError("footprint.box: half_east_km must be positive and "
                            "half_north_km not negative")
        if kind == "open" and not b["half_north_km"] > 0.0:
            raise SpecError("footprint.box.half_north_km must be positive for an open mesh")
        s["box"] = b
    else:
        if not isinstance(fp["grid_dat"], str) or not fp["grid_dat"]:
            raise SpecError("plasma_mesh.footprint.grid_dat must name a file")
        s["grid_dat"] = fp["grid_dat"]
    for k in ("d_lateral_km", "z_bottom_km", "z_top_km", "R_earth_m", "alt_null_m"):
        s[k] = _num(sec, k)
    if not s["d_lateral_km"] > 0.0:
        raise SpecError("plasma_mesh.d_lateral_km must be positive")
    if not 0.0 <= s["z_bottom_km"] < s["z_top_km"]:
        raise SpecError("plasma_mesh: z_bottom_km must be at least 0 and below z_top_km")
    if not s["R_earth_m"] > 0.0:
        raise SpecError("plasma_mesh.R_earth_m must be positive")
    has_core = "core_km" in sec or "stretch" in sec
    if has_core:
        if kind != "open" or "core_km" not in sec or "stretch" not in sec:
            raise SpecError("plasma_mesh: core_km and stretch go together, on an open "
                            "mesh only")
        s["core_km"], s["stretch"] = _num(sec, "core_km"), _num(sec, "stretch")
        if not s["core_km"] > 0.0 or not s["stretch"] > 1.0:
            raise SpecError("plasma_mesh: core_km must be positive and stretch above 1")
    if kind == "sheet":
        s["z_line_km"] = _num(sec, "z_line_km")
        if not s["z_bottom_km"] < s["z_line_km"] < s["z_top_km"]:
            raise SpecError("plasma_mesh.z_line_km must lie between z_bottom_km and "
                            "z_top_km")
    elif "z_line_km" in sec:
        raise SpecError("plasma_mesh.z_line_km belongs to a sheet")
    if kind == "closed":
        n = sec.get("n_lines")
        if isinstance(n, bool) or not isinstance(n, int) or n < 2:
            raise SpecError("plasma_mesh.n_lines must be an integer of at least 2")
        s["n_lines"] = n
    elif "n_lines" in sec:
        raise SpecError("plasma_mesh.n_lines belongs to a closed mesh")
    grids = sec.get("process_grids")
    if (not isinstance(grids, list) or not 1 <= len(grids) <= 8
            or not all(isinstance(g, list) and len(g) == 2
                       and all(isinstance(v, int) and not isinstance(v, bool) and v >= 1
                               for v in g) for g in grids)):
        raise SpecError("plasma_mesh.process_grids must list one to eight [lid2, lid3] "
                        "pairs of positive integers")
    if kind == "sheet" and any(g[0] != 1 for g in grids):
        raise SpecError("plasma_mesh.process_grids: a sheet (lx2all = 1) takes lid2 = 1")
    s["process_grids"] = [tuple(g) for g in grids]
    stated_dipole = "pole" in sec or "moment_Am2" in sec
    if "field" in sec and stated_dipole:
        raise SpecError("plasma_mesh states the field at the centre and the pole or the "
                        "moment: state the field (the generator fits the pole and the "
                        "moment to it) or the pole and the moment, not both")
    if "field" not in sec and not stated_dipole:
        raise SpecError("plasma_mesh states neither the field at the centre (field) nor the "
                        "pole and the moment (pole, moment_Am2)")
    if "field" in sec:
        fv = _decision(sec, "field")
        if not isinstance(fv, dict) or set(fv) != set(FIELD_KEYS):
            raise SpecError("plasma_mesh.field.value takes exactly %s" % ", ".join(FIELD_KEYS))
        s["field"] = {k: _num(fv, k, "plasma_mesh.field.value") for k in FIELD_KEYS}
        s["pole_colat"] = s["pole_lon"] = s["moment"] = None
    else:
        pole = _decision(sec, "pole")
        if not isinstance(pole, dict) or set(pole) != {"colat_deg", "lon_deg"}:
            raise SpecError("plasma_mesh.pole.value takes exactly colat_deg and lon_deg")
        s["pole_colat"] = _num(pole, "colat_deg", "plasma_mesh.pole.value")
        s["pole_lon"] = _num(pole, "lon_deg", "plasma_mesh.pole.value")
        mom = _decision(sec, "moment_Am2")
        s["moment"] = _num({"value": mom}, "value", "plasma_mesh.moment_Am2")
    gen = sec.get("generator")
    if gen is not None and (not isinstance(gen, str) or not TOKEN_RE.match(gen)):
        raise SpecError("plasma_mesh.generator must be one word of [A-Za-z0-9_.@+-], "
                        "at most 100 characters")
    s["generator"] = gen
    return s


def generator_token():
    """``plasma_mesh.py@<12 hex>`` of the checkout this file lies in, with ``+dirty``
    when this file is modified or untracked there; ``plasma_mesh.py@unknown`` outside
    git."""
    try:
        sha = subprocess.run(["git", "-C", HERE, "rev-parse", "--short=12", "HEAD"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        dirty = subprocess.run(["git", "-C", HERE, "status", "--porcelain", "--",
                                os.path.basename(__file__)], capture_output=True,
                               text=True, timeout=20).stdout.strip() != ""
    except (OSError, subprocess.SubprocessError):
        return "plasma_mesh.py@unknown"
    if not re.match(r"^[0-9a-f]{12}$", sha):
        return "plasma_mesh.py@unknown"
    return "plasma_mesh.py@" + sha + ("+dirty" if dirty else "")


# --------------------------------------------------------------------------- #
# placement                                                                    #
# --------------------------------------------------------------------------- #

def _round_up(x, m):
    return int(math.ceil(x / m)) * m


def _box_samples(b, R, n=81):
    """(lat, lon) [deg] over the box on the local equirectangular plane about its
    centre: n points east, an odd count north in proportion."""
    clat, clon = b["ctr_lat_deg"], b["ctr_lon_deg"]
    he, hn = b["half_east_km"], b["half_north_km"]
    ny = 1 if hn == 0.0 else max(3, int(n * hn / he) | 1)
    cosc = d_cos(clat * PI / 180.0)
    out = []
    for j in range(ny):
        y = 0.0 if ny == 1 else -hn + 2.0 * hn * j / (ny - 1)
        for i in range(n):
            x = -he + 2.0 * he * i / (n - 1)
            out.append((clat + (y * 1e3 / R) * 180.0 / PI,
                        clon + (x * 1e3 / (R * cosc)) * 180.0 / PI))
    return out


def _grid_dat_samples(path, R, n=81):
    """(lat, lon) samples of the horizontal node lattice of a shell grid.dat, its
    centre (the frame's reference point) and its stamp (size, s1, s2)."""
    try:
        mesh = grid_io.read_mesh(path)
    except grid_io.GridFileError as e:
        raise SpecError(str(e)) from None
    if mesh.frame is None:
        raise SpecError("%s is not a mesh of the shell kind (generation 3): the plasma "
                        "mesh footprint is taken from a shell mesh only" % path)
    f = geo.frame_set(mesh.frame)
    if f["R_earth"] != R:
        raise SpecError("%s states R_earth = %r m, the plasma_mesh section %r m: one "
                        "sphere" % (path, f["R_earth"], R))

    def sub(a):
        a = list(a)
        if len(a) <= n:
            return a
        idx = sorted({round(k * (len(a) - 1) / (n - 1)) for k in range(n)})
        return [a[k] for k in idx]

    xs, ys = sub(mesh.x), sub(mesh.y)
    X, Y = np.meshgrid(np.asarray(xs, float), np.asarray(ys, float))
    lam, phi = geo.node2frame(f, X.ravel(), Y.ravel())
    lat, lon = geo.frame2geo(f, lam, phi)
    pts = list(zip((float(v) for v in np.ravel(lat)), (float(v) for v in np.ravel(lon))))
    return pts, (f["lat_ref"], f["lon_ref"]), RS.fletcher64(path)


def _quantize_out(lo, hi):
    q = FOOTPRINT_QUANTUM
    return math.floor(lo / q) * q, math.ceil(hi / q) * q


def _fit_centre(s, ctr):
    """:func:`fit_field` of the section's stated field at the centre `ctr`, its
    refusal located in the section."""
    f = s["field"]
    try:
        return fit_field(ctr[0], ctr[1], f["height_km"] * 1e3, f["dip_deg"], f["decl_deg"],
                         f["mag_T"], s["R_earth_m"])
    except FitError as e:
        raise FitError("plasma_mesh.field at the centre (%r, %r): %s"
                       % (ctr[0], ctr[1], e)) from None


def build(section, grid_dat=None, info=None):
    """(hdr, x1, x2all, x3all) of the ``plasma_mesh`` section (module docstring,
    *Placement*): hdr the header dict of :func:`render_header` without the body stamp,
    the node lines as lists of binary64 values, ghosts included.  `grid_dat` overrides
    the footprint's file name (a path beside the specification).  A section that states
    the field has its pole and moment fitted at the centre (:func:`fit_field`); a dict
    `info` then receives ``fit`` (that dict) and ``site`` (lat, lon)."""
    s = check_section(section)
    R = s["R_earth_m"]
    neutral = (-1, 0, 0)
    quant = False
    if "box" in s:
        pts = _box_samples(s["box"], R, n=401 if s["kind"] == "sheet" else 81)
        ctr = (s["box"]["ctr_lat_deg"], s["box"]["ctr_lon_deg"])
    else:
        path = grid_dat or s["grid_dat"]
        pts, ctr, neutral = _grid_dat_samples(path, R)
        quant = True
    if "field" in s:
        fit = _fit_centre(s, ctr)
        s["pole_colat"], s["pole_lon"], s["moment"] = (fit["pole_colat"], fit["pole_lon"],
                                                       fit["moment"])
        if info is not None:
            info["fit"], info["site"] = fit, (float(ctr[0]), float(ctr[1]))
    else:
        why = axis_refusal("stated", s["pole_colat"], s["pole_lon"])
        if why:
            raise SpecError("plasma_mesh.pole: %s" % why)
    dip = Dipole(R, s["pole_colat"], s["pole_lon"])
    phic, thc = dip.geog2geomag(ctr[1], ctr[0])
    south = thc > PI / 2
    if s["kind"] != "closed" and abs(thc - PI / 2) < 1e-3:
        raise SpecError("the centre lies on the magnetic equator, where an open mesh "
                        "has no hemisphere")
    m2 = _lcm(g[0] for g in s["process_grids"])
    m3 = _lcm(g[1] for g in s["process_grids"])
    w2 = 2 * max(g[0] for g in s["process_grids"])
    w3 = 2 * max(g[1] for g in s["process_grids"])
    zb, zt = s["z_bottom_km"], s["z_top_km"]
    rb = R + zb * 1e3
    ths = thc if south else PI - thc                  # the southern formulation
    d = s["d_lateral_km"] * 1e3
    dphi = d / (rb * d_sin(thc))

    def p_of(r, th):
        sn = d_sin(th)
        return r / R / (sn * sn)

    def p_lines(x2, dp):
        """x2 (the p line with its ghosts), or SpecError where it reaches p <= 0."""
        if not x2[0] > 0.0:
            raise SpecError("the p lines with their ghost lines reach p = %.6g, not positive "
                            "(p = r/(a sin^2 theta) > 0 on every line): at the centre, %.4f "
                            "deg from the magnetic pole, d_lateral_km = %g is a p step of "
                            "%.6g, too large so near the pole; reduce d_lateral_km or move "
                            "the centre away from the pole"
                            % (x2[0], min(thc, PI - thc) * 180.0 / PI, s["d_lateral_km"], dp))
        return x2

    if s["kind"] in ("open", "sheet"):
        phs, ths_s = [], []
        for lat, lon in pts:
            ph, th = dip.geog2geomag(lon, lat)
            phs.append(phic + _wrap(ph - phic))
            ths_s.append(th)
        phmin, phmax = min(phs), max(phs)
        if not phmax - phmin < PI:
            # a footprint that does not contain the pole subtends less than 180 deg at it
            raise SpecError("the footprint contains the magnetic pole (the magnetic "
                            "longitudes of its samples span %.3f deg about the centre, 180 "
                            "or more), where p is unbounded: an open mesh or a sheet needs "
                            "the pole outside its footprint; move the centre away from the "
                            "pole or shrink the footprint" % ((phmax - phmin) * 180.0 / PI))
        if quant:
            phmin, phmax = _quantize_out(phmin, phmax)
        phmid = 0.5 * (phmin + phmax)
    if s["kind"] == "open":
        pz = [p_of(R + z * 1e3, th) for z in (zb, zt) for th in ths_s]
        pmin, pmax = min(pz), max(pz)
        if quant:
            pmin, pmax = _quantize_out(pmin, pmax)
        dp = d / dip.h_p(rb, ths)
        n2 = max(_round_up((pmax - pmin) / dp, m2), _round_up(w2, m2))
        pmid = 0.5 * (pmin + pmax)
        p = [pmid + (i - (n2 - 1) / 2.0) * dp for i in range(n2)]
        half = 0.5 * (phmax - phmin)
        if "core_km" in s:
            core = s["core_km"] * 1e3 / (rb * d_sin(thc))
            xs, dx, x = [0.0], dphi, 0.0
            while x + dx <= core + 1e-12:
                x += dx
                xs.append(x)
            while x < half:
                dx *= s["stretch"]
                x += dx
                xs.append(x)
            edges = [-v for v in reversed(xs[1:])] + [0.0] + xs[1:]
            ctrs = [0.5 * (edges[k] + edges[k + 1]) for k in range(len(edges) - 1)]
            add = max(_round_up(len(ctrs), m3), _round_up(w3, m3)) - len(ctrs)
            outer = ctrs[-1] - ctrs[-2]
            for k in range(add):
                if k % 2 == 0:
                    ctrs.append(ctrs[-1] + outer)
                else:
                    ctrs.insert(0, ctrs[0] - outer)
            phi = [phmid + c for c in ctrs]
        else:
            n3 = max(_round_up((phmax - phmin) / dphi, m3), _round_up(w3, m3))
            phi = [phmid + (i - (n3 - 1) / 2.0) * dphi for i in range(n3)]
        x2all = p_lines(with_ghosts(p), dp)
        qa = dip.q_at_alt(max(p), zb)
        qb = dip.q_at_alt(min(p), zt)
        q = q_nodes_line(dip, pmid, qa, qb)
    elif s["kind"] == "sheet":
        p0 = p_of(R + s["z_line_km"] * 1e3, ths)
        dp = d / dip.h_p(rb, ths)
        x2all = p_lines([p0 - 2.0 * dp, p0 - dp, p0, p0 + dp, p0 + 2.0 * dp], dp)
        n3 = max(_round_up((phmax - phmin) / dphi, m3), _round_up(w3, m3))
        phi = [phmid + (i - (n3 - 1) / 2.0) * dphi for i in range(n3)]
        q = q_nodes_line(dip, p0, dip.q_at_alt(p0, zb), dip.q_at_alt(p0, zt))
    else:
        pmin = p_of(rb, ths)
        pmax = p_of(R + zt * 1e3, ths)
        n2 = max(_round_up(s["n_lines"], m2), _round_up(w2, m2))
        p = [pmin + i * (pmax - pmin) / (n2 - 1) for i in range(n2 - 1)] + [pmax]
        if "box" in s:
            he = s["box"]["half_east_km"]
        else:
            he = 0.5 * (max(lo for _, lo in pts) - min(lo for _, lo in pts)) \
                * PI / 180.0 * R * d_cos(ctr[0] * PI / 180.0) / 1e3
        n3 = max(_round_up(2.0 * he * 1e3 / d, m3), _round_up(w3, m3))
        phi = [phic + (i - (n3 - 1) / 2.0) * dphi for i in range(n3)]
        half = q_nodes_line(dip, max(p), dip.q_at_alt(max(p), zb), 0.0)
        q = half[:-1] + [0.0] + [-v for v in reversed(half[:-1])]
        x2all = with_ghosts(p)
        south = True
    if s["kind"] != "closed" and not south:
        q = [-v for v in reversed(q)]
    x1 = with_ghosts(q)
    x3all = with_ghosts(phi)
    hdr = {"form": FORM, "class": 0, "lx1": len(x1) - 4, "lx2all": len(x2all) - 4,
           "lx3all": len(x3all) - 4, "R_earth": R, "pole_colat": s["pole_colat"],
           "pole_lon": s["pole_lon"], "moment": s["moment"], "alt_null": s["alt_null_m"],
           "ctr_lat": float(ctr[0]), "ctr_lon": float(ctr[1]), "body_bytes": 0,
           "body_s1": 0, "body_s2": 0, "neutral_bytes": int(neutral[0]),
           "neutral_s1": int(neutral[1]), "neutral_s2": int(neutral[2]),
           "generator": s["generator"] or generator_token()}
    hdr["class"] = line_class(dip, x1, x2all, hdr["lx1"], hdr["lx2all"])
    want = 0 if s["kind"] == "closed" else (2 if south else 1)
    if hdr["class"] != want:
        raise SpecError("the lines read as class %d, not the class %d the placement "
                        "intends" % (hdr["class"], want))
    for g in s["process_grids"]:
        grid_ok(hdr["lx2all"], hdr["lx3all"], g[0], g[1])
    check_mesh(hdr, x1, x2all, x3all)
    return hdr, x1, x2all, x3all


def line_class(dip, x1, x2all, lx1, lx2all):
    """The class of the node lines by the three tests of ``meshobj.f90
    calc_gridflag()`` on every column j = 1..lx2all (the altitudes at x1 index 1, lx1
    and 2); -1 when the columns disagree (fa_mesh.f refuses such a mesh, code 13)."""
    q1, qn, q2 = x1[2], x1[lx1 + 1], x1[3] if lx1 > 1 else x1[2]
    found = set()
    for j in range(lx2all):
        p = x2all[j + 2]
        a1, an, a2 = dip.alt(q1, p), dip.alt(qn, p), dip.alt(q2, p)
        if abs(a1 - an) < 100e3:
            found.add(0)
        elif a1 > a2:
            found.add(1)
        else:
            found.add(2)
    return found.pop() if len(found) == 1 else -1


# --------------------------------------------------------------------------- #
# the record and the file (mirror of fa_mesh_file.f)                           #
# --------------------------------------------------------------------------- #

def _real_field(key, v):
    """The 24-character ES24.16E2 field of the real v; MeshFileError(5)."""
    v = float(v)
    if not math.isfinite(v):
        raise MeshFileError(5, "The header value %s is not finite, so ES24.16E2 cannot "
                               "render it." % key)
    t = format(v, "24.16E")
    if len(t) != 24 or not -99 <= int(t.split("E")[1]) <= 99:
        raise MeshFileError(5, "The header value %s = %r needs a three-digit exponent, so "
                               "ES24.16E2 cannot render it." % (key, v))
    return t


def render_header(hdr):
    """The 1 024 header bytes of the dict `hdr` (keys :data:`INT_KEYS`,
    :data:`REAL_KEYS`, ``generator``) (``fa_mesh_file.f fa_mesh_hdr_render()``)."""
    t = {k: _real_field(k, hdr[k]) for k in REAL_KEYS}
    gen = hdr.get("generator", "")
    if not isinstance(gen, str) or not TOKEN_RE.match(gen):
        raise MeshFileError(3, "The generator token is blank or holds a character outside "
                               "[A-Za-z0-9_.@+-].")
    i = {k: "%d" % int(hdr[k]) for k in INT_KEYS}
    lines = [
        "# warmx_plasma_mesh form= %s class= %s lx1= %s lx2all= %s lx3all= %s"
        % (i["form"], i["class"], i["lx1"], i["lx2all"], i["lx3all"]),
        "# R_earth= %s pole_colat= %s pole_lon= %s"
        % (t["R_earth"], t["pole_colat"], t["pole_lon"]),
        "# moment= %s alt_null= %s ctr_lat= %s" % (t["moment"], t["alt_null"], t["ctr_lat"]),
        "# ctr_lon= %s" % t["ctr_lon"],
        "# body_bytes= %s body_s1= %s body_s2= %s"
        % (i["body_bytes"], i["body_s1"], i["body_s2"]),
        "# neutral_bytes= %s neutral_s1= %s neutral_s2= %s"
        % (i["neutral_bytes"], i["neutral_s1"], i["neutral_s2"]),
        "# generator= %s" % gen,
        "#"]
    out = b""
    for ln in lines:
        b = ln.encode("ascii")
        if len(b) > HDR_LINE - 1:
            raise MeshFileError(5, "A header line exceeds 127 characters: %r" % ln)
        out += b.ljust(HDR_LINE - 1) + b"\n"
    return out


def _token(text, key):
    """The token after ``key=``, found as ``grid_hdr.f grid_hdr_get()`` finds it from
    the record start (the key preceded by a blank, a newline or the record start;
    blanks skipped; the token up to a blank or a newline), or None when the key is
    absent or no token follows it on its line."""
    needle = key + "="
    n = len(text)
    ks = 0
    while True:
        k = text.find(needle, ks)
        if k < 0:
            return None
        if k > 0 and text[k - 1] not in (" ", "\n"):
            ks = k + 1
            continue
        break
    ib = k + len(needle)
    while ib < n and text[ib] == " ":
        ib += 1
    if ib >= n or text[ib] == "\n":
        return None
    ie = ib
    while ie + 1 < n and text[ie + 1] not in (" ", "\n"):
        ie += 1
    return text[ib:ie + 1]


def parse_header(buf):
    """The header dict of the 1 024 bytes `buf` (``fa_mesh_hdr_parse()``):
    MeshFileError 2 for a missing newline, magic or form 1, 3 for an absent or
    unreadable key.  Values are not judged."""
    buf = bytes(buf)
    if len(buf) < HDR_BYTES:
        raise MeshFileError(2, "The header record is shorter than 1024 bytes.")
    for i in range(1, 9):
        if buf[i * HDR_LINE - 1:i * HDR_LINE] != b"\n":
            raise MeshFileError(2, "Header line %d does not end in a newline at its 128th "
                                   "byte: not a plasma mesh file." % i)
    if buf[:20] != MAGIC:
        raise MeshFileError(2, "The header does not open with the magic '# "
                               "warmx_plasma_mesh': not a plasma mesh file.")
    text = buf[:HDR_BYTES].decode("latin-1")
    h = {}
    for k in INT_KEYS:
        tok = _token(text, k)
        if tok is None or not _INT_RE.match(tok):
            raise MeshFileError(3, "The header key %s= is absent or its value is not an "
                                   "integer in range." % k)
        h[k] = int(tok)
    for k in REAL_KEYS:
        tok = _token(text, k)
        if tok is None or not (_REAL_RE.match(tok) or _WORD_RE.match(tok)):
            raise MeshFileError(3, "The header key %s= is absent or its value is not a "
                                   "readable number." % k)
        h[k] = float(tok)
    for k in DEFAULT_INT_KEYS:
        if abs(h[k]) > 2147483647:
            raise MeshFileError(3, "The header key %s= holds a value beyond the default "
                                   "integer range." % k)
    if 2 * (h["lx1"] + h["lx2all"] + h["lx3all"] + 12) > 2147483647:
        raise MeshFileError(3, "The counts lx1, lx2all, lx3all state a body of more than "
                               "huge(1) 32-bit words.")
    l7 = text[6 * HDR_LINE:7 * HDR_LINE - 1]
    if not l7.startswith("# generator= "):
        raise MeshFileError(3, "The header key generator= is absent from line 7.")
    gen = l7[13:].split(" ")[0]
    if not 1 <= len(gen) <= 100:
        raise MeshFileError(3, "The header key generator= holds no token or one longer "
                               "than 100 characters.")
    if not TOKEN_RE.match(gen):
        raise MeshFileError(3, "The generator token holds a character outside "
                               "[A-Za-z0-9_.@+-].")
    h["generator"] = gen
    if h["form"] != FORM:
        raise MeshFileError(2, "The file states form= %d; this reader knows form 1 only."
                            % h["form"])
    return h


def _sizes(h):
    if not 0 <= h["class"] <= 2:
        raise MeshFileError(4, "The class %d is not 0 (closed), 1 (open inverted) or 2 "
                               "(open non-inverted)." % h["class"])
    if h["lx1"] < 2 or h["lx2all"] < 1 or h["lx3all"] < 1:
        raise MeshFileError(4, "The cell counts lx1, lx2all, lx3all = %d, %d, %d are not "
                               "at least 2, 1, 1 (a field line takes two cells)."
                            % (h["lx1"], h["lx2all"], h["lx3all"]))


def _node_line(c):
    """(kbad, ibad) of ``grid_hdr.f grid_node_line()`` (1-based kbad, 0 when none)."""
    for k, v in enumerate(c):
        if not math.isfinite(v):
            return k + 1, 1
        if k > 0 and not v > c[k - 1]:
            return k + 1, 2
    return 0, 0


def frame_record(h):
    """The pole-3 frame record of the mesh record (``fa_mesh.f``'s ``fr``)."""
    return {"coord": 1, "pole": 3, "lat_ref": h["ctr_lat"], "lon_ref": h["ctr_lon"],
            "x_ref": 0.0, "y_ref": 0.0, "rot_coords": 0.0, "R_earth": h["R_earth"],
            "pole_colat": h["pole_colat"], "pole_lon": h["pole_lon"]}


def check_mesh(hdr, x1, x2all, x3all):
    """The one validity statement of a mesh record, in its order
    (``fa_mesh_file.f fa_mesh_check()``); MeshFileError with its code."""
    if hdr["form"] != FORM:
        raise MeshFileError(2, "The mesh record states form %d; form 1 only is known."
                            % hdr["form"])
    _sizes(hdr)
    for k in REAL_KEYS:
        if not math.isfinite(hdr[k]):
            raise MeshFileError(5, "The mesh value %s is not a finite number." % k)
    if not hdr["R_earth"] > 0.0:
        raise MeshFileError(6, "The sphere radius R_earth = %r m is not positive."
                            % hdr["R_earth"])
    try:
        geo.frame_set(frame_record(hdr))
    except ValueError as e:
        raise MeshFileError(7, str(e)) from None
    if not 0.0 < hdr["pole_colat"] < 180.0:
        # fa_dipole.f fa_geomag2geog() divides by the sine of the pole colatitude
        raise MeshFileError(7, "The pole colatitude %r deg is not strictly between 0 and "
                               "180: a pole on the geographic axis is refused."
                            % hdr["pole_colat"])
    if not hdr["moment"] > 0.0:
        raise MeshFileError(8, "The dipole moment = %r A m^2 is not positive."
                            % hdr["moment"])
    lines = (("x1", x1, hdr["lx1"]), ("x2all", x2all, hdr["lx2all"]),
             ("x3all", x3all, hdr["lx3all"]))
    if any(len(c) != n + 4 for _, c, n in lines):
        raise MeshFileError(4, "The node lines hold %d, %d, %d values, not lx + 4 of the "
                               "record." % tuple(len(c) for _, c, _n in lines))
    for name, c, _n in lines:
        kbad, ibad = _node_line([float(v) for v in c])
        if kbad:
            what = ("holds a value that is not finite" if ibad == 1
                    else "is not strictly increasing")
            raise MeshFileError(11, "The node line %s %s at index %d." % (name, what,
                                                                          kbad - 2))
    if not float(x2all[0]) > 0.0:
        # p = r/(a sin(theta)**2)
        raise MeshFileError(11, "The node line x2all starts at p = %r, not positive: p is "
                                "positive on every field line." % float(x2all[0]))


def grid_ok(lx2all, lx3all, lid2, lid3):
    """The process-grid rule (``fa_mesh_file.f fa_grid_ok()``); MeshFileError(12)."""
    def no(msg):
        raise MeshFileError(12, msg)
    if lid2 < 1 or lid3 < 1:
        no("The process grid %d x %d is not of at least one process on each axis."
           % (lid2, lid3))
    if lx2all < 1 or lx3all < 1:
        no("The mesh of lx2all, lx3all = %d, %d has no cell to divide." % (lx2all, lx3all))
    if lx2all % lid2:
        no("lid2 = %d does not divide lx2all = %d." % (lid2, lx2all))
    if lx3all % lid3:
        no("lid3 = %d does not divide lx3all = %d." % (lid3, lx3all))
    if lx2all == 1 and lid2 != 1:
        no("The sheet of lx2all = 1 takes lid2 = 1, not %d." % lid2)
    if lx3all == 1 and lid3 != 1:
        no("The sheet of lx3all = 1 takes lid3 = 1, not %d." % lid3)
    if lx2all > 1 and lx2all // lid2 < 2:
        no("lid2 = %d leaves blocks of one cell along x2 (lx2all = %d); a block needs at "
           "least two cells for its two ghost layers." % (lid2, lx2all))
    if lx3all > 1 and lx3all // lid3 < 2:
        no("lid3 = %d leaves blocks of one cell along x3 (lx3all = %d); a block needs at "
           "least two cells for its two ghost layers." % (lid3, lx3all))


def _body_bytes(x1, x2all, x3all):
    return np.concatenate([np.asarray(x1, "<f8"), np.asarray(x2all, "<f8"),
                           np.asarray(x3all, "<f8")]).tobytes()


def body_stamp(x1, x2all, x3all):
    """(bytes, s1, s2) of the body as written (``fa_mesh_file.f fa_body_stamp()``)."""
    buf = _body_bytes(x1, x2all, x3all)
    s1, s2 = RS.fletcher64_bytes(buf)
    return len(buf), s1, s2


def neutral_problem(h):
    """MeshFileError(15) when the neutral stamp fields are invalid: size below -1, a
    sum outside [0, 2147483646], or nonzero sums at size -1."""
    if h["neutral_bytes"] < -1:
        raise MeshFileError(15, "neutral_bytes= %d is below -1." % h["neutral_bytes"])
    if not (0 <= h["neutral_s1"] < F64_MOD and 0 <= h["neutral_s2"] < F64_MOD):
        raise MeshFileError(15, "neutral_s1= %d, neutral_s2= %d are not both in [0, "
                                "2147483646]." % (h["neutral_s1"], h["neutral_s2"]))
    if h["neutral_bytes"] == -1 and (h["neutral_s1"] or h["neutral_s2"]):
        raise MeshFileError(15, "neutral_bytes= -1 (a mesh from a stated box) states "
                                "nonzero neutral sums.")


def write_mesh(path, hdr, x1, x2all, x3all):
    """Write the file (``fa_mesh_file.f fa_mesh_write()``): form 1, the checks, the
    body stamp into the header, the header, the body.  Returns the header written."""
    h = dict(hdr)
    h["form"] = FORM
    check_mesh(h, x1, x2all, x3all)
    neutral_problem(h)
    h["body_bytes"], h["body_s1"], h["body_s2"] = body_stamp(x1, x2all, x3all)
    head = render_header(h)
    try:
        with open(path, "wb") as f:
            f.write(head)
            f.write(_body_bytes(x1, x2all, x3all))
    except OSError as e:
        raise MeshFileError(1, "The plasma mesh file %s could not be written: %s"
                            % (path, e)) from None
    return h


def read_mesh(path):
    """(hdr, x1, x2all, x3all) of the file (the node lines as numpy arrays), with
    every refusal in its order of ``fa_mesh_file.f fa_mesh_read()``."""
    def where(e):
        return MeshFileError(e.code, "%s: %s" % (path, e))
    if not os.path.isfile(path):
        raise MeshFileError(1, "The plasma mesh file %s does not exist." % path)
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raise MeshFileError(1, "The plasma mesh file %s cannot be opened for reading."
                            % path) from None
    if size < HDR_BYTES:
        raise MeshFileError(2, "The file %s holds %d bytes, fewer than the 1024 of a "
                               "plasma mesh header." % (path, size))
    try:
        h = parse_header(raw[:HDR_BYTES])
        _sizes(h)
    except MeshFileError as e:
        raise where(e) from None
    n1, n2, n3 = h["lx1"] + 4, h["lx2all"] + 4, h["lx3all"] + 4
    nbody = 8 * (n1 + n2 + n3)
    if h["body_bytes"] != nbody:
        raise MeshFileError(9, "%s: body_bytes= %d is not the %d bytes of the stated "
                               "counts." % (path, h["body_bytes"], nbody))
    if size != HDR_BYTES + nbody:
        raise MeshFileError(9, "%s: the file holds %d bytes, not the %d of its header "
                               "and body." % (path, size, HDR_BYTES + nbody))
    try:
        neutral_problem(h)
    except MeshFileError as e:
        raise where(e) from None
    body = raw[HDR_BYTES:]
    s1, s2 = RS.fletcher64_bytes(body)
    if (s1, s2) != (h["body_s1"], h["body_s2"]):
        raise MeshFileError(10, "%s: the body sums %d %d differ from the stamp %d %d of "
                                "the header." % (path, s1, s2, h["body_s1"], h["body_s2"]))
    v = np.frombuffer(body, dtype="<f8").astype(np.float64)
    x1, x2all, x3all = v[:n1], v[n1:n1 + n2], v[n1 + n2:]
    try:
        check_mesh(h, x1, x2all, x3all)
    except MeshFileError as e:
        raise where(e) from None
    return h, x1, x2all, x3all


# --------------------------------------------------------------------------- #
# reports: plan, memory, the retired tests                                     #
# --------------------------------------------------------------------------- #

def mesh_bytes(lx1, lx2, lx3, lx2all, lx3all, lnull):
    """``fa_mesh.f fa_mesh_bytes()``: bytes of one block's mesh arrays."""
    n1, n2, n3, N2, N3 = lx1, lx2, lx3, lx2all, lx3all
    reals = ((n1 + 4) + (n2 + 4) + (n3 + 4) + (n1 + 3) + (n2 + 3) + (n3 + 3)
             + (n1 + 1) + (n2 + 1) + (n3 + 1) + n1 + n2 + n3 + (N2 + 4) + (N3 + 4)
             + (N2 + 1) + (N3 + 1) + (N2 + 3) + (N3 + 3) + N2 + N3
             + 9 * (n1 + 4) * (n2 + 4) * (n3 + 4) + 3 * (n1 + 1) * n2 * n3
             + 3 * n1 * (n2 + 1) * n3 + 3 * n1 * n2 * (n3 + 1) + 18 * n1 * n2 * n3
             + 7 * n1 * n2 * n3 + n2 * n3)
    return 8 * reals + 4 * n1 * n2 * n3 + 12 * lnull


def _alt_np(R, q, p):
    """Altitudes [m] of the points (q, p) (numpy arrays) by the bisection of
    :meth:`Dipole.qp2r`, vectorized (a report: the bits are not written)."""
    q, p = np.broadcast_arrays(np.asarray(q, float), np.asarray(p, float))
    lo = np.full(q.shape, 1e-3 * R)
    hi = p * R
    aq = np.abs(q)
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        f = (R / mid) ** 2 * np.sqrt(np.clip(1 - mid / (p * R), 0, None))
        big = f > aq
        lo = np.where(big, mid, lo)
        hi = np.where(big, hi, mid)
    return 0.5 * (lo + hi) - R


def plan(hdr, x1, x2all, x3all, grids):
    """Lines of the plan report of a built mesh."""
    R = hdr["R_earth"]
    lx1, N2, N3 = hdr["lx1"], hdr["lx2all"], hdr["lx3all"]
    q = np.asarray(x1[2:-2], float)
    p = np.asarray(x2all[2:-2], float)
    Q, P = np.meshgrid(q, p, indexing="ij")
    alt = _alt_np(R, Q, P)
    null = alt < hdr["alt_null"]
    out = ["class %d (%s), lx1 x lx2all x lx3all = %d x %d x %d = %d cells"
           % (hdr["class"], ("closed", "open inverted (north)",
                             "open non-inverted (south)")[hdr["class"]], lx1, N2, N3,
              lx1 * N2 * N3),
           "centre (%.6f, %.6f) deg, pole (%.6f, %.6f) deg, moment %.6g A m^2, R_earth %.1f m"
           % (hdr["ctr_lat"], hdr["ctr_lon"], hdr["pole_colat"], hdr["pole_lon"],
              hdr["moment"], R),
           "q %.9g .. %.9g, p %.9g .. %.9g, phi %.6f .. %.6f deg"
           % (q[0], q[-1], p[0], p[-1], math.degrees(x3all[2]), math.degrees(x3all[-3])),
           "altitude of the cell centres %.3f .. %.3f km; spacing along x1 %.3f .. %.3f km"
           % (alt.min() / 1e3, alt.max() / 1e3, np.abs(np.diff(alt, axis=0)).min() / 1e3,
              np.abs(np.diff(alt, axis=0)).max() / 1e3),
           "null cells (alt < %.1f m): %d of %d"
           % (hdr["alt_null"], int(null.sum()) * N3, lx1 * N2 * N3),
           "neutral footprint stamp: %s" % ("stated box" if hdr["neutral_bytes"] == -1 else
                                            "%d bytes, %d %d" % (hdr["neutral_bytes"],
                                                                 hdr["neutral_s1"],
                                                                 hdr["neutral_s2"]))]
    for lid2, lid3 in grids:
        try:
            grid_ok(N2, N3, lid2, lid3)
        except MeshFileError as e:
            out.append("grid %d x %d: refused (%s)" % (lid2, lid3, e))
            continue
        lx2, lx3 = N2 // lid2, N3 // lid3
        worst = max(int(null[:, j * lx2:(j + 1) * lx2].sum()) * lx3 for j in range(lid2))
        b = mesh_bytes(lx1, lx2, lx3, N2, N3, worst)
        out.append("grid %d x %d: blocks %d x %d x %d, mesh arrays %.1f MB per block "
                   "(largest null count %d)" % (lid2, lid3, lx1, lx2, lx3, b / 1e6, worst))
    return out


def retired_tests(hdr, x1, x2all, x3all):
    """Lines: the verdict each retired test of the reference would give on this mesh
    (``check_mpi.f90 grid_check()`` thresholds and ranges, ``grid.f90
    detect_gridtype()``).  An engaged test is a mesh the reference would refuse or
    misclassify; the carried mesh tests none of them."""
    out = []
    x1, x2, x3 = (np.asarray(v, float) for v in (x1, x2all, x3all))

    def mono(name, a):
        d = np.diff(a)
        eng = []
        if np.any(d < 1e-6):
            eng.append("a difference below tol_inc 1e-6 (min %.3e)" % d.min())
        if np.any(d > 1e6):
            eng.append("a difference above tol_inc_big 1e6 (max %.3e)" % d.max())
        if np.any(np.abs(a) > 1e9):
            eng.append("a value above tol_big 1e9")
        out.append("retired grid_check monotonic %s: %s" % (name, "ENGAGED: " + "; ".join(eng)
                                                            if eng else "not engaged"))

    for name, a in (("x1", x1), ("x2", x2), ("x3", x3)):
        mono(name, a)
        mono(name + "i", 0.5 * (a[1:-2] + a[2:-1]))
    R = hdr["R_earth"]
    thetan = hdr["pole_colat"] * math.pi / 180
    phin = hdr["pole_lon"] * math.pi / 180
    Q, P = np.meshgrid(x1, x2, indexing="ij")
    r = _alt_np(R, Q, P) + R
    cth = np.sign(Q) * np.sqrt(np.clip(1 - r / (P * R), 0, None))
    theta = np.arccos(np.clip(cth, -1, 1)).ravel()
    gl = [np.inf, -np.inf, np.inf, -np.inf]
    for ph in x3:
        phiwrap = np.mod(ph, 2 * np.pi)
        tg = np.arccos(np.cos(theta) * np.cos(thetan)
                       - np.sin(theta) * np.sin(thetan) * np.cos(phiwrap))
        arg = (np.cos(theta) - np.cos(tg) * np.cos(thetan)) / (np.sin(tg) * np.sin(thetan))
        beta = np.arccos(np.clip(arg, -1, 1))
        pg = phin - beta if phiwrap > np.pi else phin + beta
        pg = np.fmod(pg, 2 * np.pi)
        glon = pg * 180 / np.pi
        glat = (np.pi / 2 - tg) * 180 / np.pi
        gl = [min(gl[0], glat.min()), max(gl[1], glat.max()),
              min(gl[2], glon.min()), max(gl[3], glon.max())]
    out.append("retired grid_check glat in [-90, 90]: %s (%.6f .. %.6f)"
               % ("ENGAGED" if gl[0] < -90 or gl[1] > 90 else "not engaged", gl[0], gl[1]))
    out.append("retired grid_check glon in [0, 360]: %s (%.6f .. %.6f)"
               % ("ENGAGED" if gl[2] < 0 or gl[3] > 360 else "not engaged", gl[2], gl[3]))
    dip = np.max(np.abs(x2)) < 1000 and np.max(np.abs(x3)) < 1000
    out.append("retired detect_gridtype magnitude 1000: %s (max |x2| %.6g, max |x3| %.6g)"
               % ("not engaged (dipole)" if dip else "ENGAGED (read as Cartesian)",
                  np.max(np.abs(x2)), np.max(np.abs(x3))))
    return out


# --------------------------------------------------------------------------- #
# command line                                                                 #
# --------------------------------------------------------------------------- #

def _section_from_file(path):
    try:
        with open(path) as f:
            spec = json.load(f)
    except (OSError, ValueError) as e:
        raise SpecError("%s: %s" % (path, e)) from None
    if not isinstance(spec, dict) or "plasma_mesh" not in spec:
        raise SpecError("%s holds no plasma_mesh section" % path)
    sec = dict(spec["plasma_mesh"])
    fp = sec.get("footprint")
    if isinstance(fp, dict) and isinstance(fp.get("grid_dat"), str) \
            and not os.path.isabs(fp["grid_dat"]):
        sec["footprint"] = {"grid_dat": os.path.join(os.path.dirname(os.path.abspath(path)),
                                                     fp["grid_dat"])}
    return sec


def _floats(text, n, name):
    try:
        v = [float(t) for t in text.split(",")]
    except ValueError:
        v = []
    if len(v) != n:
        raise SpecError("%s takes %d comma-separated numbers" % (name, n))
    return v


def _grid_arg(text):
    m = re.match(r"^(\d+)x(\d+)$", text)
    if not m:
        raise argparse.ArgumentTypeError("a process grid is LID2xLID3, e.g. 8x12")
    return int(m.group(1)), int(m.group(2))


def _section_from_args(o):
    """The plasma_mesh section of the explicit arguments (each user-stated)."""
    need = ("kind", "d_km", "z_bottom_km", "z_top_km", "R_earth_m", "alt_null_m", "pole",
            "moment", "grid")
    miss = [k for k in need if getattr(o, k) in (None, [])]
    if miss or (o.box is None and o.grid_dat is None):
        raise SpecError("explicit arguments need --kind, --box or --grid-dat, --d-km, "
                        "--z-bottom-km, --z-top-km, --R-earth-m, --alt-null-m, --pole, "
                        "--moment and at least one --grid (missing: %s)"
                        % ", ".join(miss + ([] if o.box or o.grid_dat else ["box"])))
    sec = {"kind": o.kind, "d_lateral_km": o.d_km, "z_bottom_km": o.z_bottom_km,
           "z_top_km": o.z_top_km, "R_earth_m": o.R_earth_m, "alt_null_m": o.alt_null_m,
           "process_grids": [list(g) for g in o.grid]}
    if o.box is not None:
        b = _floats(o.box, 4, "--box")
        sec["footprint"] = {"box": dict(zip(_BOX_KEYS, b))}
    else:
        sec["footprint"] = {"grid_dat": o.grid_dat}
    colat, lon = _floats(o.pole, 2, "--pole")
    sec["pole"] = {"value": {"colat_deg": colat, "lon_deg": lon},
                   "provenance": "user-stated"}
    sec["moment_Am2"] = {"value": o.moment, "provenance": "user-stated"}
    for k, a in (("core_km", o.core_km), ("stretch", o.stretch), ("z_line_km", o.z_line_km),
                 ("n_lines", o.n_lines), ("generator", o.generator)):
        if a is not None:
            sec[k] = a
    return sec


def _fit_command(o):
    """The lines of ``fit`` (explicit arguments, or a specification's field at its
    centre); SpecError or FitError naming the refusal."""
    if o.spec:
        given = [k for k in ("site", "height_km", "field", "R_earth_m", "box")
                 if getattr(o, k) is not None]
        if given:
            raise SpecError("a specification file and explicit arguments (%s) are not "
                            "combined" % ", ".join(given))
        sec = _section_from_file(o.spec)
        s = check_section(sec)
        if "field" not in s:
            raise SpecError("%s: plasma_mesh states the pole and the moment, not the field: "
                            "there is nothing to fit" % o.spec)
        R = s["R_earth_m"]
        if "box" in s:
            b = s["box"]
            lat, lon = b["ctr_lat_deg"], b["ctr_lon_deg"]
            points = box_points(lat, lon, b["half_east_km"], b["half_north_km"], R)
        else:
            corners, (lat, lon), _st = _grid_dat_samples(o.grid_dat or s["grid_dat"], R, n=2)
            points = [("centre", lat, lon)] + [("corner %d" % (k + 1), la, lo)
                                               for k, (la, lo) in enumerate(corners)]
        fd = s["field"]
        h, dip, decl, mag = (fd["height_km"] * 1e3, fd["dip_deg"], fd["decl_deg"],
                             fd["mag_T"])
        fit = _fit_centre(s, (lat, lon))
    else:
        miss = [k for k in ("site", "height_km", "field") if getattr(o, k) is None]
        if miss:
            raise SpecError("fit takes --site, --height-km and --field, or a specification "
                            "(missing: %s)" % ", ".join(miss))
        lat, lon = _floats(o.site, 2, "--site")
        dip, decl, mag = _floats(o.field, 3, "--field")
        h = o.height_km * 1e3
        R = SPHERE_M if o.R_earth_m is None else o.R_earth_m
        fit = fit_field(lat, lon, h, dip, decl, mag, R)
        points = None
        if o.box is not None:
            he, hn = _floats(o.box, 2, "--box")
            if not (he >= 0.0 and hn >= 0.0):
                raise SpecError("--box takes two half-widths of at least 0 km")
            points = box_points(lat, lon, he, hn, R)
    lines = fit_lines(fit, lat, lon, h, dip, decl, mag, R)
    bad = [v for v in o.report_height_km if not (math.isfinite(v) and v >= 0.0)]
    if bad:
        raise SpecError("--report-height-km %r is not a height of at least 0 km" % bad[0])
    if points:
        heights = [v * 1e3 for v in o.report_height_km] or [h]
        lines += departure_lines(fit, dip, decl, mag, points, heights, R)
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "make"):
        a = sp.add_parser(name)
        a.add_argument("spec", nargs="?", help="case-spec.json holding plasma_mesh")
        a.add_argument("--grid-dat", help="the neutral mesh of the footprint")
        a.add_argument("--kind", choices=KINDS)
        a.add_argument("--box", help="CTR_LAT,CTR_LON,HALF_EAST_KM,HALF_NORTH_KM")
        a.add_argument("--d-km", type=float)
        a.add_argument("--z-bottom-km", type=float)
        a.add_argument("--z-top-km", type=float)
        a.add_argument("--core-km", type=float)
        a.add_argument("--stretch", type=float)
        a.add_argument("--z-line-km", type=float)
        a.add_argument("--n-lines", type=int)
        a.add_argument("--R-earth-m", type=float)
        a.add_argument("--alt-null-m", type=float)
        a.add_argument("--pole", help="COLAT_DEG,LON_DEG")
        a.add_argument("--moment", type=float, help="A m^2")
        a.add_argument("--grid", type=_grid_arg, action="append", default=[],
                       help="a process grid LID2xLID3 (repeat)")
        a.add_argument("--generator", help="the generator token (default "
                                           "plasma_mesh.py@<commit>)")
        if name == "make":
            a.add_argument("-o", "--output", required=True)
    c = sp.add_parser("check")
    c.add_argument("file")
    c.add_argument("--grid", type=_grid_arg, action="append", default=[])
    c.add_argument("--retired", action="store_true",
                   help="the verdict of each retired test of the reference")
    f = sp.add_parser("fit", description="The centred dipole fitted to the field stated at "
                      "a site (module docstring, The fitted dipole): dip positive downward "
                      "(negative in the southern magnetic hemisphere), declination positive "
                      "east of geographic north, magnitude in T, at a height above the "
                      "sphere.")
    f.add_argument("spec", nargs="?", help="case-spec.json whose plasma_mesh states field")
    f.add_argument("--grid-dat", help="the neutral mesh of the footprint")
    f.add_argument("--site", help="LAT,LON: geographic latitude, east longitude [deg]")
    f.add_argument("--height-km", type=float, help="the height of the stated field above "
                                                   "the sphere [km]")
    f.add_argument("--field", help="DIP,DECL,MAG: dip [deg] positive downward, declination "
                                   "[deg] positive east, magnitude [T]")
    f.add_argument("--R-earth-m", type=float, help="the sphere [m] (default %.0f)" % SPHERE_M)
    f.add_argument("--box", help="HALF_EAST_KM,HALF_NORTH_KM: report the departure at the "
                                 "corners and edge midpoints of this box about the site")
    f.add_argument("--report-height-km", type=float, action="append", default=[],
                   help="a height of the report [km] (repeat; default the field's)")
    o = ap.parse_args(argv)

    if o.cmd == "fit":
        try:
            lines = _fit_command(o)
        except SpecError as e:
            print("plasma_mesh.py: fit refused: %s" % e, file=sys.stderr)
            return 3
        for ln in lines:
            print(ln)
        return 0

    if o.cmd == "check":
        try:
            h, x1, x2all, x3all = read_mesh(o.file)
        except MeshFileError as e:
            print("REFUSED code %d: %s" % (e.code, e), file=sys.stderr)
            return 1
        print("%s: form 1, class %d, %d x %d x %d, body stamp verified, generator %s"
              % (o.file, h["class"], h["lx1"], h["lx2all"], h["lx3all"], h["generator"]))
        rc = 0
        dip = Dipole(h["R_earth"], h["pole_colat"], h["pole_lon"])
        cls = line_class(dip, list(x1), list(x2all), h["lx1"], h["lx2all"])
        if cls != h["class"]:
            print("REFUSED code 13: the lines read as class %d, the header states %d"
                  % (cls, h["class"]), file=sys.stderr)
            rc = 1
        for lid2, lid3 in o.grid:
            try:
                grid_ok(h["lx2all"], h["lx3all"], lid2, lid3)
                print("grid %d x %d: admitted" % (lid2, lid3))
            except MeshFileError as e:
                print("REFUSED code 12: grid %d x %d: %s" % (lid2, lid3, e), file=sys.stderr)
                rc = 1
        if o.retired:
            for ln in retired_tests(h, x1, x2all, x3all):
                print(ln)
        return rc

    try:
        if o.spec:
            given = [k for k in ("kind", "box", "d_km", "z_bottom_km", "z_top_km",
                                 "core_km", "stretch", "z_line_km", "n_lines", "R_earth_m",
                                 "alt_null_m", "pole", "moment")
                     if getattr(o, k) is not None] + (["grid"] if o.grid else [])
            if given:
                raise SpecError("a specification file and explicit arguments (%s) are not "
                                "combined" % ", ".join(given))
            sec = _section_from_file(o.spec)
            if o.generator:
                sec["generator"] = o.generator
            info = {}
            hdr, x1, x2all, x3all = build(sec, grid_dat=o.grid_dat, info=info)
            if "fit" in info:
                fv = sec["field"]["value"]
                for ln in fit_lines(info["fit"], info["site"][0], info["site"][1],
                                    fv["height_km"] * 1e3, fv["dip_deg"], fv["decl_deg"],
                                    fv["mag_T"], hdr["R_earth"]):
                    print(ln)
        else:
            sec = _section_from_args(o)
            hdr, x1, x2all, x3all = build(sec)
        grids = [tuple(g) for g in sec["process_grids"]]
        if o.cmd == "plan":
            for ln in plan(hdr, x1, x2all, x3all, grids):
                print(ln)
            return 0
        h = write_mesh(o.output, hdr, x1, x2all, x3all)
    except SpecError as e:
        print("plasma_mesh.py: specification refused: %s" % e, file=sys.stderr)
        return 3
    except MeshFileError as e:
        print("plasma_mesh.py: REFUSED code %d: %s" % (e.code, e), file=sys.stderr)
        return 1
    print("WROTE %s: class %d, %d x %d x %d, %d bytes, body stamp %d %d, generator %s"
          % (o.output, h["class"], h["lx1"], h["lx2all"], h["lx3all"],
             HDR_BYTES + h["body_bytes"], h["body_s1"], h["body_s2"], h["generator"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
