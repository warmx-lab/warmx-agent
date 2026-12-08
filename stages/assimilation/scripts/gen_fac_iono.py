#!/usr/bin/env python3
"""Generate a WARM-X 'fac.iono' file (issue #182).

Writes prescribed face normal-current lattices for the ion potential
solve (deck: i_ipot_fac_file 1; a 'top' face additionally requires
i_ipot_topbc 3).  SIGN CONVENTION: every value is the OUTWARD normal
total current density q = J.n_out [A/m^2], positive when current
LEAVES the domain through that face; on the top face positive q is
UPWARD current (out of the ionosphere).  Note that some published FAC
products use the opposite (downward-positive) sign -- check the source
convention before converting data.

The solver interpolates linearly in time between frames and
bilinearly in space from each face's rectilinear lattice with
clamped-edge extrapolation, and folds the result into the potential
RHS against the permanently homogeneous (masked Neumann) operator.
Every prescribed face must be a masked Neumann face of the solve.

BALANCE: on an all-Neumann (singular) solve the prescribed currents
must satisfy the exact discrete condition sum(q*dA) = 0 over the
prescribed faces, validated per frame at read time on the solve mesh
(policy: i_ipot_fac_bal).  --balance builds the top-face pattern as a
signed two-cell structure; give the deck's domain extent with
--xdom X0,X1 (or --ydom) and the lower-lobe amplitude is solved
analytically so the pattern integrates to zero over THAT extent on a
uniform mesh.  Without the extent the lower lobe is -1, which
balances only when the window is centered in the domain.  The
read-time check adjudicates the actual solve-mesh imbalance
(stretched meshes shift it at O(cell-width variation)), and the
projection policy (i_ipot_fac_bal 1) removes any residual
explicitly.

Examples
--------
Upward/downward FAC pair across x = -100..100 km, 0.5 uA/m^2, on a
deck spanning x = -320..320 km:
    gen_fac_iono.py --top 0.5e-6 --xramp=-1e5,1e5 --balance \\
                    --xdom=-3.2e5,3.2e5

Storm-onset ramp of the same pattern over 600 s:
    gen_fac_iono.py --top 0.5e-6 --xramp=-1e5,1e5 --balance \\
                    --xdom=-3.2e5,3.2e5 --times 0 600 --scales 0 1
"""
import argparse
import sys

HUGE = 5.0e6   # lattice half-extent [m]: clamping covers any deck

LATERAL = ('x1', 'x2', 'y1', 'y2')


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--top', type=float, default=None,
                   help='top-face amplitude q [A/m^2], outward '
                        '(= upward) positive')
    p.add_argument('--face', nargs=2, action='append', default=[],
                   metavar=('FACE', 'AMP'),
                   help='uniform lateral face current: FACE in '
                        'x1/x2/y1/y2, AMP [A/m^2] outward-positive '
                        '(repeatable)')
    p.add_argument('--xramp', default=None, metavar='X0,X1',
                   help='linear window in x [m] structuring the top '
                        'pattern (write --xramp=-5e4,5e4 for a '
                        'leading negative)')
    p.add_argument('--yramp', default=None, metavar='Y0,Y1',
                   help='linear window in y [m] structuring the top '
                        'pattern')
    p.add_argument('--balance', action='store_true',
                   help='signed two-cell top pattern (lower lobe '
                        'below the window, +1 above) integrating to '
                        'zero; requires --xramp or --yramp, and '
                        '--xdom/--ydom for an off-center window')
    p.add_argument('--xdom', default=None, metavar='X0,X1',
                   help='deck x extent [m]: with --balance the '
                        'lower-lobe amplitude is solved so the '
                        'pattern integrates to zero over this extent '
                        'on a uniform mesh')
    p.add_argument('--ydom', default=None, metavar='Y0,Y1',
                   help='deck y extent [m] (the --xdom analogue)')
    p.add_argument('--times', nargs='+', type=float, default=[0.0],
                   help='frame times [s], strictly increasing '
                        '(default: one static frame at t=0)')
    p.add_argument('--scales', nargs='+', type=float, default=None,
                   help='per-frame scale factors on the pattern '
                        '(default: 1 for every frame)')
    p.add_argument('-o', '--out', default='fac.iono')
    return p.parse_args()


def axis(window, signed, dom=None):
    """Lattice knots + weight function for one top axis.  With
    `signed` and a domain extent, the lower-lobe amplitude solves
    lo*(a-X0) + (lo+1)/2*(b-a) + (X1-b) = 0, the exact zero-integral
    condition for the clamped piecewise-linear pattern over [X0,X1]
    on a uniform mesh."""
    if window is None:
        return [-HUGE, HUGE], lambda q: 1.0
    try:
        a, b = (float(v) for v in window.split(','))
    except ValueError:
        sys.exit('window must be W0,W1 (numbers)')
    if not b > a:
        sys.exit('window needs W1 > W0')
    if not (-HUGE < a and b < HUGE):
        sys.exit('window must lie strictly inside +-%g m '
                 '(the lattice half-extent; a window edge at the '
                 'extent would write a non-ascending lattice the '
                 'solver refuses)' % HUGE)
    lo = 0.0
    if signed:
        lo = -1.0
        if dom is not None:
            try:
                x0, x1 = (float(v) for v in dom.split(','))
            except ValueError:
                sys.exit('domain extent must be X0,X1 (numbers)')
            if not (x0 < a and b < x1):
                sys.exit('--balance needs the window strictly '
                         'inside the domain extent (window %g..%g '
                         'vs extent %g..%g)' % (a, b, x0, x1))
            lo = -((x1 - b) + 0.5*(b - a))/((a - x0) + 0.5*(b - a))

    def fade(q):
        if q <= a:
            return lo
        if q >= b:
            return 1.0
        return lo + (1.0 - lo)*(q - a)/(b - a)
    return [-HUGE, a, b, HUGE], fade


def main():
    a = parse_args()
    scales = a.scales if a.scales is not None else [1.0]*len(a.times)
    if len(scales) != len(a.times):
        sys.exit('--scales must match --times in length')
    if any(t2 <= t1 for t1, t2 in zip(a.times, a.times[1:])):
        sys.exit('--times must be strictly increasing')
    if a.balance and a.xramp is None and a.yramp is None:
        sys.exit('--balance needs --xramp or --yramp (a uniform '
                 'single-face pattern cannot integrate to zero)')

    faces = []                     # (label, knots1, knots2, valfun)
    if a.top is not None:
        xs, fx = axis(a.xramp, a.balance, a.xdom)
        ys, fy = axis(a.yramp, a.balance and a.xramp is None, a.ydom)
        faces.append(('top', xs, ys,
                      lambda q1, q2, fx=fx, fy=fy: fx(q1)*fy(q2)))
        if a.balance and a.xdom is None and a.ydom is None:
            print('NOTE: --balance without --xdom/--ydom balances '
                  'only a window centered in the domain; give the '
                  'deck extent for an off-center window.')
    lat_amp = {}
    for name, amp in a.face:
        if name not in LATERAL:
            sys.exit('--face FACE must be one of %s' % (LATERAL,))
        if name in lat_amp:
            sys.exit('--face %s given twice' % name)
        lat_amp[name] = float(amp)
        faces.append((name, [-HUGE, HUGE], [-HUGE, HUGE],
                      lambda q1, q2: 1.0))
    if not faces:
        sys.exit('nothing to write: give --top and/or --face')

    def amp_of(label):
        return a.top if label == 'top' else lat_amp[label]

    with open(a.out, 'w') as f:
        f.write('# generated by gen_fac_iono.py\n')
        f.write('# q = J.n_out [A/m^2], positive = current leaving '
                'the domain (top: upward)\n')
        f.write('nframes %d\n' % len(a.times))
        f.write('nfaces %d\n' % len(faces))
        for label, c1, c2, _ in faces:
            f.write('face %s %d %d\n' % (label, len(c1), len(c2)))
            f.write('c1\n')
            f.write(' '.join('%.16e' % c for c in c1) + '\n')
            f.write('c2\n')
            f.write(' '.join('%.16e' % c for c in c2) + '\n')
        for t, s in zip(a.times, scales):
            f.write('t %.16e\n' % t)
            for label, c1, c2, val in faces:
                f.write('fac %s\n' % label)
                base = amp_of(label)
                for q2 in c2:
                    row = [base*s*val(q1, q2) for q1 in c1]
                    f.write(' '.join('%.16e' % v for v in row) + '\n')
    print('wrote %s: %d frame(s), faces %s' %
          (a.out, len(a.times), [fc[0] for fc in faces]))


if __name__ == '__main__':
    main()
