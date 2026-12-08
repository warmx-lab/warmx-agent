#!/usr/bin/env python3
"""scrub_interface_pencil.py -- the composite pencil of the conservative scrub at one zone interface.

Recurring task: before a change to the scrub of issue #970 at a zone interface (scrub_cons.f scr_cons_slab(),
its count scr_xt(), or a former it reads across the interface: halo_exchange.f exchange_i(), exchange_i_s(),
exchange_i_flt(), zone_flt_xchg_t()) lands, or before a statement of the scrub's bound or heat at an interface
is written, read the composite operator of one sweep at one interface: its row sums against max(X, X~), its
spectral radius with the code's count n = max(1, ceil(max(X, X~))) and with sc = 1/max(X, X~), its symmetric
part in the V rho inner product (a negative eigenvalue is a w whose booked heat Q is negative) and the
nonlinear operator's own readings.  The interior and the columns with walls are bounded by Gershgorin
(x~/n, sum_j |D_kj| = 16) and are not this tool's subject.

THE MODEL (a 2-D x-z pencil, or 3-D with a y ratio of 2; fine zone below, coarse above; x and y periodic;
uniform volumes per zone, V_c = rx ry V_f; the two zones share the deck rows), written from the statements of
the code, every former by its routine:
  w's state ghost   w = u3 rho_inv on the rows izs-1..ize+1 (scr_cons_slab() pass 1, wv = u(:,:,:,3)*rho_inv),
                    the ghost formed by exchange_i() in deviation form: dev3 = a3/a5 = w crosses, the receiver
                    rebuilds a3 = a5*dev3 and rho_inv = 1/a5 (imex_rkc_refresh(), recover_pt.f), so the ghost
                    of w is the transfer of w itself: up (coarse receiver) the bilinear at the coarse centre,
                    the children's width-weighted mean; down (fine receiver) the parent plus MINMOD-LIMITED
                    slopes times the centre offsets (sl1, sl2 one-sided; sl1*sl2 <= 0 gives 0)
                    (weights of magnitude up to 1.25 in 2-D, 1.5 in 3-D: 1 + 1/4 on the parent, -1/4 on a
                    neighbour, per direction);
  b's ghost         exchange_i_s( bb, ... ): the same pair (children's mean up, minmod slope down);
  g and r staged    exchange_i_flt(): the volume-weighted mean up; down the parent plus the UNLIMITED central
                    slope (dw(ip0+1) - dw(ip0-1))/(xp - xm) times the offset, x and y added (largest weight 1,
                    absolute weights summing to 1.25 in 2-D, 1.5 in 3-D); the receiver multiplies by its own
                    volume (ht, pt);
  the walls         b of the edge row 0, y of the two rows beside the face 0, every ghost 0 (lgzb, lgzt);
  the count         X~ = scr_xt() over the staged pt rows, n = max(1, ceil(max(X, X~)));
  the interface     the fine zone forms its interface faces' fluxes and keeps them; the coarse bottom row takes
                    the plain sum over its rx ry children (zone_flt_xchg_t(), tag 4510; ldef).
The minmod transfers make the sweep piecewise linear in w and positively homogeneous: A(w) w = A_s w with the
slope pattern s = s(w) (per coarse cell and direction: 0, the lower or the upper difference).  A piece A_s is
the sweep under a fixed pattern; the tool reads (i) the piece of a field's own w, (ii) random patterns (an
envelope over pieces, consistent or not), (iii) the nonlinear operator by power iteration and by an adversarial
search for a negative heat (the leading eigenvectors of the pieces' symmetric parts, iterated to the pattern
they themselves select).

FORMS: code (above), central (every transfer down the unlimited central slope), and the candidates
of a self-adjoint interface (issue #970, option (d); none is the code's): d1 (every transfer down piecewise
constant, the transpose of the volume-weighted restriction), d2 (every transfer down the unlimited central slope
P, every transfer up its adjoint P* = (V_c rho_c)^-1 P^T (V_f rho_f), in the V rho product for w and b and the V
product for the density-weighted words g, r), d3 and d3i (the flux side formed as the exact adjoint of the two
passes: A = (V rho)^-1 E^T G E/256, E = 16 y(w) with the central slope down and the mean up (d3) or piecewise
constant down (d3i), G = V W rho per cell; formed as a matrix, whose size grows with the square of the pencil:
the 3-D `smooth` pencil of d3 holds some 10 GB, a compute node's task).

Usage:
  scrub_interface_pencil.py selftest [--ry 1|2]       the three self-tests and the two controls that must fail
  scrub_interface_pencil.py check [--ry 1|2]          the registered bar on the fixed fields (exit 1 on failure)
  scrub_interface_pencil.py read [--ry 1|2] [--nf 400] [--form code] [--procs N]
                                                      the readings over the field classes (a compute node;
                                                      each field seeded by its class and index, so the readings
                                                      do not depend on --procs)
  scrub_interface_pencil.py smooth [--ry 1|2]         the response of each form to smooth fields at the interface
"""
import argparse
import math
import sys

import numpy as np

FORMS = ('code', 'central', 'd1', 'd2', 'd3', 'd3i')
# The registered bar of `check`: the spectral radius of every piece read there, at sc = 1/max(X, X~), below 1.
RHO_BAR = 1.0


class Pencil:
    """One sweep of the composite scrub at one interface; fields are (nx, ny, rows, batch)."""

    def __init__(self, ry=1, ncx=None, ncy=None, kf=None, kc=None, form='code', swap=False, plant_g=1.0):
        assert form in FORMS
        self.ry = ry
        self.ncx = ncx or (8 if ry == 1 else 4)
        self.ncy = ncy or (1 if ry == 1 else 4)
        self.kf = kf or (10 if ry == 1 else 8)
        self.kc = kc or (10 if ry == 1 else 8)
        self.nfx, self.nfy = 2*self.ncx, ry*self.ncy
        self.vf, self.vc = 1.0, float(2*ry)
        self.form, self.swap = form, swap
        # plant_g: a factor on the prolonged g rows the fine receiver stages (the code's 1: the receiver's own
        # volume times the prolonged g; V_c/V_f, the donor's volume in place of the receiver's, is the control)
        self.cg = plant_g
        self.nuf = self.nfx*self.nfy*self.kf
        self.nu = self.nuf + self.ncx*self.ncy*self.kc

    # ---- transfers on one row, (nx, ny, B)
    def R(self, qf):
        nb = qf.shape[-1]
        return qf.reshape(self.ncx, 2, self.ncy, self.ry, nb).mean(axis=(1, 3))

    def _rep(self, q):
        return np.repeat(np.repeat(q, 2, axis=0), self.ry, axis=1)

    def _sgn(self):
        sx = np.tile(np.array([-1.0, 1.0]), self.ncx)[:, None, None]
        sy = np.tile(np.array([-1.0, 1.0]), self.ncy)[None, :, None] if self.ry == 2 else 0.0
        return sx, sy

    def Pc(self, q, cw=0.125):
        """exchange_i_flt(): parent plus the unlimited central slope, x and y added."""
        sx, sy = self._sgn()
        dx = (np.roll(q, -1, 0) - np.roll(q, 1, 0))*cw
        out = self._rep(q) + sx*self._rep(dx)
        if self.ry == 2:
            dy = (np.roll(q, -1, 1) - np.roll(q, 1, 1))*cw
            out = out + sy*self._rep(dy)
        return out

    def pattern(self, q):
        """The minmod choice per coarse cell of a row q (nx, ny, 1): 0 zero, 1 lower, 2 upper difference."""
        pats = []
        for ax in ((0,) if self.ry == 1 else (0, 1)):
            d1 = q - np.roll(q, 1, ax)
            d2 = np.roll(q, -1, ax) - q
            c = np.where(d1*d2 > 0.0, np.where(np.abs(d1) <= np.abs(d2), 1, 2), 0)
            pats.append(c[..., 0])
        return pats

    def Pm(self, q, pat):
        """exchange_i() and exchange_i_s(): parent plus minmod-limited slopes times the offsets, under pat."""
        sx, sy = self._sgn()
        out = self._rep(q)
        for n, ax in enumerate((0,) if self.ry == 1 else (0, 1)):
            d1 = q - np.roll(q, 1, ax)
            d2 = np.roll(q, -1, ax) - q
            c = pat[n][..., None]
            s = np.where(c == 1, d1, np.where(c == 2, d2, 0.0))*0.25
            out = out + (sx if ax == 0 else sy)*self._rep(s)
        return out

    def Pinj(self, q):
        return self._rep(q)

    def Padj(self, qf, wf):
        """d2: the adjoint of Pc in the product weighted by wf on the fine row (and its image on the coarse)."""
        nb = qf.shape[-1]
        # P^T applied to (wf qf): accumulate each fine value onto the coarse cells that produced it
        def PT(z):
            sx, sy = self._sgn()
            zz = z.reshape(self.ncx, 2, self.ncy, self.ry, nb)
            own = zz.sum(axis=(1, 3))
            zs = (z*sx).reshape(self.ncx, 2, self.ncy, self.ry, nb).sum(axis=(1, 3))*0.125
            out = own + np.roll(zs, 1, 0) - np.roll(zs, -1, 0)
            if self.ry == 2:
                zy = (z*sy).reshape(self.ncx, 2, self.ncy, self.ry, nb).sum(axis=(1, 3))*0.125
                out = out + np.roll(zy, 1, 1) - np.roll(zy, -1, 1)
            return out
        return PT(wf*qf)/PT(wf + 0.0*qf)

    # ---- the transfers of each form
    def down_state(self, q, pat):     # w's and b's ghost on the fine receiver
        if self.form == 'code':
            return self.Pm(q, pat)
        if self.form in ('d1', 'd3i'):
            return self.Pinj(q)
        return self.Pc(q)

    def down_word(self, q):           # g and r staged on the fine receiver
        if self.form in ('d1', 'd3i'):
            return self.Pinj(q)
        return self.Pc(q)

    def up(self, qf, wrow):           # every fine row the coarse side reads
        if self.form == 'd2':
            return self.Padj(qf, wrow)
        return self.R(qf)

    # ---- one sweep
    def sweep(self, wf, wc, fld, pats=None, sc=None, ret_heat=False, yonly=False):
        """wf (nfx, nfy, kf, B), wc (ncx, ncy, kc, B) the owned rows; fld the dose and density fields.
        Returns dwf, dwc (and Q per batch member when ret_heat), the count n, X, X~ and the scale used."""
        rf, rc, xf, xc = fld['rf'], fld['rc'], fld['xf'], fld['xc']
        kf, kc, o = self.kf, self.kc, 2
        nb = wf.shape[-1]
        def pad(a, nx, ny, k):
            p = np.zeros((nx, ny, k + 5, nb))
            p[:, :, o + 1:o + k + 1] = a
            return p
        Wf, Wc = pad(wf, self.nfx, self.nfy, kf), pad(wc, self.ncx, self.ncy, kc)
        rhof = rf[..., None]
        if pats is None:
            assert nb == 1
            pw = self.pattern(Wc[:, :, o + 1])
        else:
            pw = pats[0]
        Wf[:, :, o + kf + 1] = self.down_state(Wc[:, :, o + 1], pw)
        Wc[:, :, o + 0] = self.up(Wf[:, :, o + kf], rhof[:, :, kf - 1]*self.vf)
        bf, bc = np.zeros_like(Wf), np.zeros_like(Wc)
        for k in range(2, kf + 1):
            bf[:, :, o + k] = 0.25*(-Wf[:, :, o + k - 1] + 2*Wf[:, :, o + k] - Wf[:, :, o + k + 1])
        for k in range(1, kc):
            bc[:, :, o + k] = 0.25*(-Wc[:, :, o + k - 1] + 2*Wc[:, :, o + k] - Wc[:, :, o + k + 1])
        if pats is None:
            pb = self.pattern(bc[:, :, o + 1])
        else:
            pb = pats[1]
        bf[:, :, o + kf + 1] = self.down_state(bc[:, :, o + 1], pb)
        bc[:, :, o + 0] = self.up(bf[:, :, o + kf], rhof[:, :, kf - 1]*self.vf)
        yf, yc = np.zeros_like(Wf), np.zeros_like(Wc)
        for k in range(3, kf + 1):
            yf[:, :, o + k] = 0.25*(-bf[:, :, o + k - 1] + 2*bf[:, :, o + k] - bf[:, :, o + k + 1])
        for k in range(1, kc - 1):
            yc[:, :, o + k] = 0.25*(-bc[:, :, o + k - 1] + 2*bc[:, :, o + k] - bc[:, :, o + k + 1])
        if yonly:
            return yf[:, :, o + 1:o + kf + 1], yc[:, :, o + 1:o + kc + 1]
        # the words on the owned rows
        def words(rho, x, y, v, k, nx, ny):
            r = np.zeros((nx, ny, k + 5, 1)); r[:, :, o + 1:o + k + 1, 0] = rho*x
            g = r*y
            return r, g, v*r, v*g
        r_f, g_f, pt_f, ht_f = words(rf, xf, yf, self.vf, kf, self.nfx, self.nfy)
        r_c, g_c, pt_c, ht_c = words(rc, xc, yc, self.vc, kc, self.ncx, self.ncy)
        r_f = np.broadcast_to(r_f, Wf.shape).copy(); pt_f = np.broadcast_to(pt_f, Wf.shape).copy()
        r_c = np.broadcast_to(r_c, Wc.shape).copy(); pt_c = np.broadcast_to(pt_c, Wc.shape).copy()
        # the staging: fine rows kf+1, kf+2 from coarse rows 1, 2; coarse rows 0, -1 from fine rows kf, kf-1
        l1, l2 = (2, 1) if self.swap else (1, 2)
        for kk, ks in ((kf + 1, l1), (kf + 2, l2)):
            ht_f[:, :, o + kk] = self.cg*self.vf*self.down_word(g_c[:, :, o + ks])
            pt_f[:, :, o + kk] = self.vf*self.down_word(r_c[:, :, o + ks])
        for kk, ks in ((0, kf), (-1, kf - 1)):
            vrow = np.ones_like(rhof[:, :, ks - 1])*self.vf
            ht_c[:, :, o + kk] = self.vc*self.up(g_f[:, :, o + ks], vrow)
            pt_c[:, :, o + kk] = self.vc*self.up(r_f[:, :, o + ks], vrow)
        # the count
        X = max(xf.max(), xc.max())
        def xt(pt, rho, v, k):
            m = -np.inf
            for kk in range(1, k + 1):
                t = ((pt[:, :, o + kk - 2] + pt[:, :, o + kk + 2]) + 4*(pt[:, :, o + kk - 1] + pt[:, :, o + kk + 1])
                     + 6*pt[:, :, o + kk])[..., 0]/(16*v*rho[:, :, kk - 1])
                m = max(m, t.max())
            return m
        Xt = max(xt(pt_f, rf, self.vf, kf), xt(pt_c, rc, self.vc, kc))
        n = max(1, math.ceil(max(X, Xt)))
        s = 1.0/n if sc is None else sc
        hf, hc = ht_f*s, ht_c*s
        def F(h, k):
            return (h[:, :, o + k + 2] - h[:, :, o + k - 1]) - 3.0*(h[:, :, o + k + 1] - h[:, :, o + k])
        fzf = [F(hf, k) for k in range(0, kf + 1)]
        fzc = [None] + [F(hc, k) for k in range(1, kc + 1)]
        dmf = np.zeros((self.nfx, self.nfy, kf, nb)); dmc = np.zeros((self.ncx, self.ncy, kc, nb))
        for k in range(1, kf + 1):
            dmf[:, :, k - 1] = (1/16)*(fzf[k - 1] - fzf[k])/self.vf
        gsum = fzf[kf].reshape(self.ncx, 2, self.ncy, self.ry, nb).sum(axis=(1, 3))
        dmc[:, :, 0] = (1/16)*(gsum - fzc[1])/self.vc
        for k in range(2, kc + 1):
            dmc[:, :, k - 1] = (1/16)*(fzc[k - 1] - fzc[k])/self.vc
        dwf, dwc = dmf/rf[..., None], dmc/rc[..., None]
        out = dict(dwf=dwf, dwc=dwc, dmf=dmf, dmc=dmc, n=n, X=X, Xt=Xt, sc=s, fbot=fzf[0], ftop=fzc[kc],
                   pats=(pw, pb))
        if ret_heat:
            mf, mc = rf[..., None]*wf, rc[..., None]*wc
            qf = self.vf*(0.5*(mf - (mf + dmf))*(mf + (mf + dmf)))/rf[..., None]
            qc = self.vc*(0.5*(mc - (mc + dmc))*(mc + (mc + dmc)))/rc[..., None]
            out['Q'] = qf.sum(axis=(0, 1, 2)) + qc.sum(axis=(0, 1, 2))
        return out

    # ---- vectors, the matrix of a piece, the D weight
    def unpack(self, v):
        nb = v.shape[1]
        wf = v[:self.nuf].reshape(self.nfx, self.nfy, self.kf, nb)
        wc = v[self.nuf:].reshape(self.ncx, self.ncy, self.kc, nb)
        return wf, wc

    def pack(self, af, ac):
        return np.concatenate([af.reshape(self.nuf, -1), ac.reshape(self.nu - self.nuf, -1)])

    def dvec(self, fld):
        return np.concatenate([(self.vf*fld['rf']).ravel(), (self.vc*fld['rc']).ravel()])

    def apply(self, v, fld, sc=None):
        """The nonlinear operator A(w) w on one vector (the pattern of w itself)."""
        if self.form in ('d3', 'd3i'):
            A, o = self.piece(fld, None, sc=sc)
            Av = A @ v
            d = self.dvec(fld)
            o = dict(o)
            dw = -Av
            o['dwf'], o['dwc'] = self.unpack(dw[:, None])
            dm = dw*np.concatenate([fld['rf'].ravel(), fld['rc'].ravel()])
            o['dmf'], o['dmc'] = self.unpack(dm[:, None])
            o['fbot'] = o['ftop'] = np.zeros(1)
            m = np.concatenate([fld['rf'].ravel(), fld['rc'].ravel()])*v
            vol = np.concatenate([np.full(self.nuf, self.vf), np.full(self.nu - self.nuf, self.vc)])
            rho = np.concatenate([fld['rf'].ravel(), fld['rc'].ravel()])
            o['Q'] = np.array([float((vol*(0.5*(m - (m + dm))*(m + (m + dm)))/rho).sum())])
            o['pats'] = self.zero_pattern()
            return Av, o
        wf, wc = self.unpack(v[:, None])
        o = self.sweep(wf, wc, fld, sc=sc, ret_heat=True)
        return -self.pack(o['dwf'], o['dwc'])[:, 0], o

    def piece(self, fld, pats, sc=None):
        """The matrix A_s of the sweep under the fixed slope pattern pats (sc None: the code's count).  The forms
        d3 and d3i are formed as matrices: A = (V rho)^-1 E^T G E/256, E = 16 y(w) the two passes with their
        transfers (d3 the central slope down, d3i piecewise constant; the mean up), G = V W rho per cell."""
        if self.form in ('d3', 'd3i'):
            key = (id(fld), sc) + tuple(float(fld[k].sum()) for k in ('rf', 'rc', 'xf', 'xc'))
            if getattr(self, '_ck', None) == key:
                return self._cA, self._co
            wf, wc = self.unpack(np.eye(self.nu))
            yf, yc = self.sweep(wf, wc, fld, pats=self.zero_pattern(), yonly=True)
            E = 16.0*self.pack(yf, yc)
            n, X, Xt = self.count(fld)
            s = 1.0/n if sc is None else sc
            vol = np.concatenate([np.full(self.nuf, self.vf), np.full(self.nu - self.nuf, self.vc)])
            rho = np.concatenate([fld['rf'].ravel(), fld['rc'].ravel()])
            x = np.concatenate([fld['xf'].ravel(), fld['xc'].ravel()])
            G = vol*x*s*rho
            A = (E.T @ (G[:, None]*E))/(256.0*(vol*rho)[:, None])
            o = dict(n=n, X=X, Xt=Xt, sc=s)
            self._ck, self._cA, self._co = key, A, o
            return A, o
        wf, wc = self.unpack(np.eye(self.nu))
        o = self.sweep(wf, wc, fld, pats=pats, sc=sc)
        return -self.pack(o['dwf'], o['dwc']), o

    def count(self, fld):
        wf, wc = self.unpack(np.zeros((self.nu, 1)))
        o = self.sweep(wf, wc, fld)
        return o['n'], o['X'], o['Xt']

    def rand_pattern(self, rng):
        sh = (self.ncx, self.ncy)
        nd = 1 if self.ry == 1 else 2
        return ([rng.integers(0, 3, sh) for _ in range(nd)], [rng.integers(0, 3, sh) for _ in range(nd)])

    def zero_pattern(self):
        sh = (self.ncx, self.ncy)
        nd = 1 if self.ry == 1 else 2
        return ([np.zeros(sh, int) for _ in range(nd)], [np.zeros(sh, int) for _ in range(nd)])

    def pattern_of(self, v, fld):
        _, o = self.apply(v, fld)
        return o['pats']


def piece_readings(pen, A1, d, X, Xt, n):
    """A1 the piece at sc = 1.  Readings at the code's count (1/n) and at 1/max(X, X~)."""
    m = max(X, Xt)
    Dh = np.sqrt(d)
    lam = np.linalg.eigvals(A1)
    B = (Dh[:, None]*A1)/Dh[None, :]
    S = 0.5*(B + B.T)
    ev, vec = np.linalg.eigh(S)
    asym = np.abs(B - B.T).max()/np.abs(B).max()
    return dict(rho_code=np.abs(lam).max()/n, rho_m=np.abs(lam).max()/m,
                row_m=np.abs(A1).sum(axis=1).max()/m,
                amp_code=np.abs(1.0 - lam/n).max() - 1.0,
                smin=ev[0]/ev[-1], smax=ev[-1], asym=asym,
                vneg=vec[:, 0]/Dh, vpos=vec[:, -1]/Dh)


# ---------------------------------------------------------------- the field classes
CLASSES = ('random', 'spikes', 'coarse_alt', 'fine_alt', 'random_rho', 'adversarial')


def make_field(pen, kind, rng, rho_random=False):
    nfx, nfy, ncx, ncy, kf, kc = pen.nfx, pen.nfy, pen.ncx, pen.ncy, pen.kf, pen.kc
    if kind in ('random', 'random_rho', 'adversarial'):
        xf, xc = rng.random((nfx, nfy, kf)), rng.random((ncx, ncy, kc))
    elif kind == 'spikes':
        xf, xc = 0.02*rng.random((nfx, nfy, kf)), 0.02*rng.random((ncx, ncy, kc))
        for _ in range(3):
            xc[rng.integers(ncx), rng.integers(ncy), rng.integers(0, 3)] = 1.0
            xf[rng.integers(nfx), rng.integers(nfy), rng.integers(kf - 3, kf)] = rng.random()
    elif kind == 'coarse_alt':
        xf, xc = rng.random((nfx, nfy, kf)), rng.random((ncx, ncy, kc))
        alt = ((np.arange(ncx)[:, None] + np.arange(ncy)[None, :]) % 2 == 0)
        xc[:, :, 0:3] = np.where(alt[..., None], 1.0, 0.0)
    elif kind == 'fine_alt':
        xf, xc = rng.random((nfx, nfy, kf)), np.ones((ncx, ncy, kc))
        alt = ((np.arange(nfx)[:, None] + np.arange(nfy)[None, :]) % 2 == 0)
        xf[:, :, kf - 3:] = np.where(alt[..., None], 1.0, 0.0)
    else:
        raise ValueError(kind)
    rr = rho_random or kind == 'random_rho' or (kind == 'adversarial' and rng.random() < 0.5)
    rf = 0.3 + rng.random((nfx, nfy, kf)) if rr else np.ones((nfx, nfy, kf))
    rc = 0.3 + rng.random((ncx, ncy, kc)) if rr else np.ones((ncx, ncy, kc))
    return dict(rf=rf, rc=rc, xf=xf, xc=xc)


def adversarial_dose(pen, fld, rng):
    """Concentrate the dose where the symmetric part of the zero-slope piece is negative: the dose of each cell
    scaled by the magnitude of the most negative eigenvector (normalized to 1), the rest kept small."""
    A1, _ = pen.piece(fld, pen.zero_pattern(), sc=1.0)
    d = pen.dvec(fld)
    n, X, Xt = pen.count(fld)
    r = piece_readings(pen, A1, d, X, Xt, n)
    v = np.abs(r['vneg']); v = v/v.max()
    xf, xc = pen.unpack(v[:, None])
    fld = dict(fld)
    fld['xf'] = 0.05 + 0.95*xf[..., 0]
    fld['xc'] = 0.05 + 0.95*xc[..., 0]
    return fld


def field_readings(pen, fld, rng, n_rand=2, n_adv=3):
    """The readings of one dose field.  Consistent readings (suffix none): the piece of a random w's own slope
    pattern, the zero-slope piece (the pattern of every field whose coarse rows alternate) and the nonlinear
    operator (power iteration rho_nl at the code's count; qmin, the most negative first-order heat w^T D A(w) w
    relative to the largest dissipation eigenvalue, over w found by the adversarial search, each w read with
    its own pattern).  Envelope readings (suffix _env): random slope patterns, consistent with some w or not."""
    n, X, Xt = pen.count(fld)
    d = pen.dvec(fld)
    keys = ('rho_code', 'rho_m', 'row_m', 'amp_code', 'asym')
    res = dict(n=n, X=X, Xt=Xt, smin=0.0, smin_env=0.0, qmin=0.0, rho_nl=0.0)
    for key in keys:
        res[key] = 0.0
        res[key + '_env'] = 0.0
    def take(r, suf):
        for key in keys:
            res[key + suf] = max(res[key + suf], r[key])
        res['smin' + suf] = min(res['smin' + suf], r['smin'])
    seeds = []
    if pen.form == 'code':
        own = [pen.pattern_of(rng.standard_normal(pen.nu), fld), pen.zero_pattern()]
        env = [pen.rand_pattern(rng) for _ in range(n_rand)]
    else:
        own, env = [pen.zero_pattern()], []
    for p in own + env:
        A1, _ = pen.piece(fld, p, sc=1.0)
        r = piece_readings(pen, A1, d, X, Xt, n)
        take(r, '' if any(p is q for q in own) else '_env')
        seeds += [r['vneg'], r['vpos']]
    for v in seeds[:2*n_adv]:
        for _ in range(4 if pen.form == 'code' else 1):
            p = pen.pattern_of(v, fld)
            A1, _ = pen.piece(fld, p, sc=1.0)
            r = piece_readings(pen, A1, d, X, Xt, n)
            take(r, '')
            v = r['vneg']
        Av, o = pen.apply(v, fld, sc=1.0)
        q1 = float(v @ (d*Av))/(r['smax']*float(v @ (d*v)))
        res['qmin'] = min(res['qmin'], q1)
    for key in keys + ('smin',):
        if pen.form != 'code' or not env:
            res[key + '_env'] = res[key]
        elif key == 'smin':
            res['smin_env'] = min(res['smin_env'], res['smin'])
        else:
            res[key + '_env'] = max(res[key + '_env'], res[key])
    v = rng.standard_normal(pen.nu)
    rat = []
    for it in range(120):
        Av, _ = pen.apply(v, fld)
        nv = math.sqrt(float(Av @ (d*Av))); nw = math.sqrt(float(v @ (d*v)))
        rat.append(nv/nw)
        v = Av/nv
    res['rho_nl'] = max(rat[-30:])
    return res


# ---------------------------------------------------------------- self-tests
D5 = np.array([1., -4., 6., -4., 1.])


def selftest(pen, rng, verbose=True):
    """(1) conservation and zero wall fluxes; (2) a fine column's rows 1..kf-4 against an independent E^T G E/256;
    (3) x(- and y)-uniform fields against one independent column with walls (known value).  Returns the dict of
    the three relative errors and the swapped-row reading of (3)."""
    out = {}
    fld = dict(rf=0.5 + rng.random((pen.nfx, pen.nfy, pen.kf)), rc=0.5 + rng.random((pen.ncx, pen.ncy, pen.kc)),
               xf=rng.random((pen.nfx, pen.nfy, pen.kf)), xc=rng.random((pen.ncx, pen.ncy, pen.kc)))
    v = rng.standard_normal(pen.nu)
    _, o = pen.apply(v, fld)
    tot = pen.vf*o['dmf'].sum() + pen.vc*o['dmc'].sum()
    gro = pen.vf*np.abs(o['dmf']).sum() + pen.vc*np.abs(o['dmc']).sum()
    out['cons'] = abs(tot)/gro
    out['wall'] = max(np.abs(o['fbot']).max(), np.abs(o['ftop']).max())
    # (2)
    wf, wc = pen.unpack(v[:, None])
    i0, j0 = pen.nfx//2 + 1, 0
    S = np.zeros((pen.kf + 1, pen.kf + 1))
    for c in range(3, pen.kf - 1):
        G = pen.vf*fld['rf'][i0, j0, c - 1]*fld['xf'][i0, j0, c - 1]*o['sc']
        idx = np.arange(c - 2, c + 3)
        S[np.ix_(idx, idx)] += G*np.outer(D5, D5)
    dm_ind = -(S[1:, 1:] @ wf[i0, j0, :, 0])/(256*pen.vf)
    m = pen.kf - 4
    out['col'] = np.abs(dm_ind[:m] - o['dmf'][i0, j0, :m, 0]).max()/np.abs(dm_ind[:m]).max()
    # (3)
    def uniform_case(p):
        kt = p.kf + p.kc
        r2 = np.random.default_rng(97)
        wz, xz, rz = r2.standard_normal(kt), r2.random(kt), 0.4 + r2.random(kt)
        f = dict(rf=np.broadcast_to(rz[:p.kf], (p.nfx, p.nfy, p.kf)).copy(),
                 rc=np.broadcast_to(rz[p.kf:], (p.ncx, p.ncy, p.kc)).copy(),
                 xf=np.broadcast_to(xz[:p.kf], (p.nfx, p.nfy, p.kf)).copy(),
                 xc=np.broadcast_to(xz[p.kf:], (p.ncx, p.ncy, p.kc)).copy())
        vv = p.pack(np.broadcast_to(wz[:p.kf], (p.nfx, p.nfy, p.kf))[..., None],
                    np.broadcast_to(wz[p.kf:], (p.ncx, p.ncy, p.kc))[..., None])[:, 0]
        _, oo = p.apply(vv, f)
        S = np.zeros((kt + 1, kt + 1))
        for c in range(3, kt - 1):
            G = rz[c - 1]*xz[c - 1]*oo['sc']
            idx = np.arange(c - 2, c + 3)
            S[np.ix_(idx, idx)] += G*np.outer(D5, D5)
        dw_ind = -(S[1:, 1:] @ wz)/(256*rz)
        got = np.concatenate([oo['dwf'][0, 0, :, 0], oo['dwc'][0, 0, :, 0]])
        xu = max(np.abs(oo['dwf'] - oo['dwf'][:1, :1]).max(), np.abs(oo['dwc'] - oo['dwc'][:1, :1]).max())
        return np.abs(got - dw_ind).max()/np.abs(dw_ind).max(), xu
    out['uni'], out['uni_x'] = uniform_case(pen)
    ps = Pencil(ry=pen.ry, ncx=pen.ncx, ncy=pen.ncy, kf=pen.kf, kc=pen.kc, form=pen.form, swap=True)
    out['uni_swap'], _ = uniform_case(ps)
    out['pass'] = (out['cons'] < 1e-14 and out['wall'] == 0.0 and out['col'] < 1e-13 and out['uni'] < 1e-13
                   and out['uni_x'] < 1e-15 and out['uni_swap'] > 1e-3)
    if verbose:
        print("(1) conservation: |sum V dm|/sum |V dm| = %.2e; wall fluxes max %.1e" % (out['cons'], out['wall']))
        print("(2) fine column rows 1..kf-4 against an independent E^T G E/256: rel err %.2e" % out['col'])
        print("(3) laterally uniform composite against one independent column: rel err %.2e (uniformity %.1e);"
              " swapped staged rows: %.2e (must exceed 1e-3)" % (out['uni'], out['uni_x'], out['uni_swap']))
    return out


# ---------------------------------------------------------------- the registered check
def check_fields(pen):
    """The fixed fields of `check`: the uniform dose 1 (the row-sum field of the central form), the coarse (0, 0.1, 1)
    pattern, and three seeded fields of each class but the adversarial one."""
    rng = np.random.default_rng(970 + pen.ry)
    one = dict(rf=np.ones((pen.nfx, pen.nfy, pen.kf)), rc=np.ones((pen.ncx, pen.ncy, pen.kc)),
               xf=np.ones((pen.nfx, pen.nfy, pen.kf)), xc=np.ones((pen.ncx, pen.ncy, pen.kc)))
    e4 = dict(one); e4['xc'] = np.zeros((pen.ncx, pen.ncy, pen.kc)); e4['xc'][3 % pen.ncx, :, 0:2] = 1.0
    e4['xc'][2 % pen.ncx, :, 0:2] = 0.1; e4['xc'][:, :, 2:] = 1.0
    flds = [('uniform dose 1', one), ('coarse (0, 0.1, 1)', e4)]
    for kind in CLASSES[:-1]:
        for t in range(3):
            flds.append(('%s %d' % (kind, t), make_field(pen, kind, rng)))
    return flds


def run_check(pen, verbose=True):
    rng = np.random.default_rng(1970)
    worst = (0.0, None)
    smin = (0.0, None)
    rowm = (0.0, None)
    asy = 0.0
    for name, fld in check_fields(pen):
        n, X, Xt = pen.count(fld)
        d = pen.dvec(fld)
        pats = [pen.zero_pattern(), pen.rand_pattern(rng), pen.pattern_of(rng.standard_normal(pen.nu), fld)]
        for p in pats:
            A1, _ = pen.piece(fld, p, sc=1.0)
            r = piece_readings(pen, A1, d, X, Xt, n)
            if r['rho_m'] > worst[0]:
                worst = (r['rho_m'], name)
            if r['smin'] < smin[0]:
                smin = (r['smin'], name)
            if r['row_m'] > rowm[0]:
                rowm = (r['row_m'], name)
            asy = max(asy, r['asym'])
    ok = worst[0] < RHO_BAR
    if verbose:
        print("check (ry %d, form %s): largest rho(A) at sc = 1/max(X, X~) %.4f (%s); bar %.1f: %s"
              % (pen.ry, pen.form, worst[0], worst[1], RHO_BAR, "PASS" if ok else "FAIL"))
        print("  largest row sum / max(X, X~) %.4f (%s); most negative symmetric-part eigenvalue %.3e of the"
              " largest (%s)" % (rowm[0], rowm[1], smin[0], smin[1]))
        print("  largest asymmetry |B - B^T|/|B| of the V-rho-scaled pieces %.3e" % asy)
    return ok, worst[0], rowm[0], smin[0]


# ---------------------------------------------------------------- smooth fields (accuracy of a form)
def smooth_response(ry, form, verbose=True):
    """The response A w of a form to smooth w crossing the interface, on a wide pencil (64 fine cells in x, 20
    rows per zone; in 3-D 64 x 8 fine cells, 14 rows), uniform dose 1 and rho 1, sc = 1.  Printed: the largest
    |A w| over the interface rows (fine kf-5..kf, coarse 1..6) as a fraction of the largest |A w| of the same
    field in the interior of the fine zone (rows 6..kf-7, no stencil reaching a wall or the interface), and both
    as fractions of the interior response of the unit 2-delta mode (cos(pi z/dz), the scrub's design target)."""
    if ry == 1:
        pen = Pencil(ry=1, ncx=32, ncy=1, kf=20, kc=20, form=form)
    else:
        pen = Pencil(ry=2, ncx=32, ncy=4, kf=14, kc=14, form=form)
    fld = dict(rf=np.ones((pen.nfx, pen.nfy, pen.kf)), rc=np.ones((pen.ncx, pen.ncy, pen.kc)),
               xf=np.ones((pen.nfx, pen.nfy, pen.kf)), xc=np.ones((pen.ncx, pen.ncy, pen.kc)))
    # cell centres in fine-cell units: fine dx 1, coarse dx 2 (y likewise in 3-D); dz 1 shared; interface z = kf
    xf_c = (np.arange(pen.nfx) + 0.5)[:, None, None]
    xc_c = (2*np.arange(pen.ncx) + 1.0)[:, None, None]
    if ry == 2:
        yf_c = (np.arange(pen.nfy) + 0.5)[None, :, None]
        yc_c = (2*np.arange(pen.ncy) + 1.0)[None, :, None]
    else:
        yf_c = np.zeros((1, 1, 1)); yc_c = np.zeros((1, 1, 1))
    zf = (np.arange(pen.kf) + 0.5)[None, None, :]
    zc = (pen.kf + np.arange(pen.kc) + 0.5)[None, None, :]
    Lx = float(pen.nfx)
    z0 = float(pen.kf)
    def field(fun):
        wf = np.broadcast_to(fun(xf_c, yf_c, zf), (pen.nfx, pen.nfy, pen.kf))
        wc = np.broadcast_to(fun(xc_c, yc_c, zc), (pen.ncx, pen.ncy, pen.kc))
        return pen.pack(wf[..., None], wc[..., None])[:, 0]
    sz = 1.0/pen.kf
    cases = [('linear z', lambda x, y, z: sz*(z - z0) + 0*x),
             ('quadratic z', lambda x, y, z: (sz*(z - z0))**2 + 0*x),
             ('cubic z', lambda x, y, z: (sz*(z - z0))**3 + 0*x),
             ('x one period, z cubic', lambda x, y, z: np.cos(2*np.pi*x/Lx)*(1 + (sz*(z - z0))**3))]
    if ry == 2:
        Ly = float(pen.nfy)
        cases.append(('y one period, z cubic', lambda x, y, z: np.cos(2*np.pi*y/Ly)*(1 + (sz*(z - z0))**3)))
    for lam in (16.0, 32.0):
        k = 2*np.pi/lam
        m = max(1, int(round(Lx/(lam*math.sqrt(2.0)))))
        kx = 2*np.pi*m/Lx
        kz = math.sqrt(max(k*k - kx*kx, 0.0))
        ang = math.degrees(math.atan2(kz, kx))
        ky = 0.0
        cases.append(('wave %d cells, %.0f deg' % (lam, ang),
                      lambda x, y, z, kx=kx, ky=ky, kz=kz: np.cos(kx*x + ky*y + kz*(z - z0) + 0.3)))
    alt = lambda x, y, z: np.cos(np.pi*(z - 0.5)) + 0*x
    A2, _ = pen.apply(field(alt), fld, sc=1.0)
    A2f, _ = pen.unpack(A2[:, None])
    ref = np.abs(A2f[:, :, 5:pen.kf - 7]).max()
    res = {}
    for name, fun in cases:
        v = field(fun)
        Av, _ = pen.apply(v, fld, sc=1.0)
        Af, Ac = pen.unpack(Av[:, None])
        inner = np.abs(Af[:, :, 5:pen.kf - 7]).max()
        iface = max(np.abs(Af[:, :, pen.kf - 6:]).max(), np.abs(Ac[:, :, :6]).max())
        res[name] = (iface/ref, inner/ref, iface/inner if inner > 1e-14*ref else float('inf'))
        if verbose:
            print("  %-26s interface/2-delta %.3e  interior/2-delta %.3e  interface/interior %s"
                  % (name, iface/ref, inner/ref,
                     "%.3g" % res[name][2] if math.isfinite(res[name][2]) else "(interior 0)"))
    return res


def field_seed(ry, ci, t):
    """The seed of field t of class ci: one per field, so the field set is the same for every --procs."""
    return [970, ry, ci, t]


def _reading_worker(args):
    ry, form, ci, t0, t1 = args
    import os
    os.environ.setdefault('OMP_NUM_THREADS', '1')
    pen = Pencil(ry=ry, form=form)
    kind = CLASSES[ci]
    rows = []
    for t in range(t0, t1):
        rng = np.random.default_rng(field_seed(ry, ci, t))
        fld = make_field(pen, kind, rng)
        if kind == 'adversarial':
            fld = adversarial_dose(pen, fld, rng)
        r = field_readings(pen, fld, rng)
        r['t'] = t
        rows.append(r)
    return kind, rows


def run_read(ry, form, nf, procs):
    import multiprocessing as mp
    chunks = []
    per = max(1, nf//max(1, procs//len(CLASSES)))
    for ci in range(len(CLASSES)):
        for t0 in range(0, nf, per):
            chunks.append((ry, form, ci, t0, min(nf, t0 + per)))
    with mp.Pool(procs) as pool:
        out = pool.map(_reading_worker, chunks)
    pen = Pencil(ry=ry, form=form)
    print("readings: ry %d form %s, mesh fine %dx%dx%d coarse %dx%dx%d, %d fields per class"
          % (ry, form, pen.nfx, pen.nfy, pen.kf, pen.ncx, pen.ncy, pen.kc, nf))
    allr = {}
    for kind, rows in out:
        allr.setdefault(kind, []).extend(rows)
    KEYS = (('row_m', 0), ('rho_code', 0), ('rho_m', 0), ('rho_nl', 0), ('amp_code', 0), ('smin', 1),
            ('qmin', 1), ('asym', 0), ('row_m_env', 0), ('rho_code_env', 0), ('rho_m_env', 0),
            ('amp_code_env', 0), ('smin_env', 1))
    tot = {key: (0, '') for key, _ in KEYS}
    for kind in CLASSES:
        rows = allr[kind]
        def mx(key, lo=False):
            vals = [r[key] for r in rows]
            i = int(np.argmin(vals) if lo else np.argmax(vals))
            return vals[i], rows[i]
        line = []
        for key, lo in KEYS:
            v, r = mx(key, lo)
            line.append("%s %.4g" % (key, v))
            better = v < tot[key][0] if lo else v > tot[key][0]
            if better:
                tot[key] = (v, "%s t=%d n=%d X=%.4f X~=%.4f" % (kind, r['t'], r['n'], r['X'], r['Xt']))
        print("  %-12s %d fields: %s" % (kind, len(rows), "; ".join(line)), flush=True)
    print("worst over all classes:")
    for key, (v, where) in tot.items():
        print("  %-9s %.6g  at %s" % (key, v, where))
    return tot


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('mode', choices=('selftest', 'check', 'read', 'smooth'))
    ap.add_argument('--ry', type=int, default=1, choices=(1, 2))
    ap.add_argument('--form', default='code', choices=FORMS)
    ap.add_argument('--nf', type=int, default=400)
    ap.add_argument('--procs', type=int, default=1)
    a = ap.parse_args(argv)
    pen = Pencil(ry=a.ry, form=a.form)
    if a.mode == 'selftest':
        r = selftest(pen, np.random.default_rng(970))
        # the two controls that must fail: the swapped staged rows (read in (3) above) and the prolonged g rows
        # staged with the donor's volume V_c in place of the receiver's V_f, which drives rho(A) above the bar
        bad = Pencil(ry=a.ry, form=a.form, plant_g=2.0*a.ry)
        okb, rb, _, _ = run_check(bad, verbose=False)
        print("control: staged g rows at the donor's volume (factor %d): rho(A) %.4f, the check %s"
              % (2*a.ry, rb, "REFUSES it" if not okb else "DOES NOT REFUSE IT"))
        ok = r['pass'] and not okb
        print("SELF-TESTS:", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    if a.mode == 'check':
        ok, *_ = run_check(pen)
        return 0 if ok else 1
    if a.mode == 'read':
        run_read(a.ry, a.form, a.nf, a.procs)
        return 0
    print("smooth-field response, ry %d form %s:" % (a.ry, a.form))
    smooth_response(a.ry, a.form)
    return 0


if __name__ == '__main__':
    sys.exit(main())
