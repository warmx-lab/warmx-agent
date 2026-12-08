"""imex_stage_model.py -- the 1-D linear-stability and order instrument of the per-stage IMEX stage.

Recurring task: before a change to the per-stage implicit-diffusion stage of the IMEX core (i_dycore 1,
i_imp_lie 0: imex_krylov_diffusion.f imex_krylov_update() and its forest twin
amr_krylov.f amr_krylov_stage()) lands, read the amplification of one step over (diffusion number, Courant
number, wavenumber) and the time order of the diffusion-coupled step, for the stage arrangement the code runs
and for the one it is compared with.  The instrument located the one-stage density lag of issue #886 (the
solve's metric at the stage-start density) and decided the lifted linearization the code runs since.

The model is 1-D compressible Navier-Stokes with the energy row on a periodic uniform grid (gamma 5/3,
R 878, T 900 K): central two-point inviscid fluxes (the rhs1 form), the face-compact stress (4/3) mu dv/dx,
its work uf*tau and the conduction, coefficients frozen at the step start (update_vis).  Each stage is the
code's: the Wray registers as kry_stage_rhs forms them, the momentum then energy solves with the triangular
substitution, exact dense solves in place of the PCG.  Omitted: y and z, gravity and the deviation
background, wall, interface, seam and terrain closures (an explicit remainder enters only as the share f of
the operator: L uses (1 - f) mu), the sponge, the ceiling, the filters and the solver tolerance.

Forms (STAGE_FORMS):
  lagged  the solve's metric, frozen velocities and temperature metric at the stage-start density, the
          density applied after the solve (the one-stage density lag of issue #886, the form compared with)
  lifted  the solve linearized about H = (rho^s, rho^s v^{s-1}, rho^s e^{s-1}): right-hand side shifted by
          -drho*(v, e), metric at rho^s, frozen velocities v^{s-1} (kry_stage_lift(), the production form),
          H's momentum and energy formed as the increments m + drho*v, E + drho*e of the stage start's words
  lie     the whole-step Lie split: diffusion-free stages, one solve over dt at the end-of-step state
          (i_imp_lie 1)

Usage:
  imex_stage_model.py point [--nu 2e8] [--dx 500] [--dt 0.54] [--u -132] [--f 0] [--theta 1]
      growth rate [1/s] of every form at kdx = 2 pi/5 and the largest over the grid's wavenumbers
  imex_stage_model.py map [--f 0] [--theta 1]
      the largest growth rate over kdx of each form on the (D, C) grid D 1..1e4, C 0.01..0.3
  imex_stage_model.py order [--nu 2e6] [--theta 1]
      observed time order of each form on a smooth variable-density state (self-convergence)
"""
import argparse
import sys

import numpy as np

GAM = [8/15, 5/12, 3/4]
ZET = [0.0, -17/60, -5/12]
BET = [g + z for g, z in zip(GAM, ZET)]
STAGE_FORMS = ('lagged', 'lifted', 'lie')
R_GAS, GAMMA, T_REF = 878.0, 5/3, 900.0


class Model:
    """One step of the 1-D model in a named stage arrangement (see the module docstring)."""

    def __init__(self, n, dx, gamma=GAMMA, r=R_GAS, mu=1.0, kappa=None, pr=2/3, theta=1.0, f_rem=0.0):
        self.n, self.dx, self.gam, self.r, self.th, self.f = n, dx, gamma, r, theta, f_rem
        self.cv = r/(gamma - 1)
        self.cp = gamma*self.cv
        self.mu0 = mu
        self.kap0 = mu*self.cp/pr if kappa is None else kappa

    def prim(self, u):
        rho, m, e = u
        v = m/rho
        p = (self.gam - 1)*(e - 0.5*m*v)
        return v, p, p/(rho*self.r)

    def nexp(self, u):
        rho, m, e = u
        v, p, _ = self.prim(u)
        flux = np.array([m, m*v + p, (e + p)*v])
        ff = 0.5*(flux + np.roll(flux, -1, axis=1))
        return -(ff - np.roll(ff, 1, axis=1))/self.dx

    def coefs(self, u):
        mu = np.full(self.n, self.mu0)
        kap = np.full(self.n, self.kap0)
        return (4/3)*0.5*(mu + np.roll(mu, -1)), 0.5*(kap + np.roll(kap, -1))

    def gdiff(self, u, muf, kapf):
        v, _, t = self.prim(u)
        tau = muf*(np.roll(v, -1) - v)/self.dx
        uf = 0.5*(v + np.roll(v, -1))
        q = kapf*(np.roll(t, -1) - t)/self.dx
        gm = (tau - np.roll(tau, 1))/self.dx
        ge = (uf*tau + q - np.roll(uf*tau + q, 1))/self.dx
        return np.array([np.zeros_like(v), gm, ge])

    def d2mat(self, cf):
        idx = np.arange(self.n)
        mat = np.zeros((self.n, self.n))
        cm = np.roll(cf, 1)
        mat[idx, idx] -= cf + cm
        mat[idx, (idx + 1) % self.n] += cf
        mat[idx, (idx - 1) % self.n] += cm
        return mat/self.dx**2

    def solve_pair(self, a, bm, be, rho_metric, vfrz, muf, kapf):
        """the momentum then energy solves of imex_krylov_update, metric rho_metric, frozen velocities vfrz"""
        rinv = 1.0/rho_metric
        lm = self.d2mat((1 - self.f)*muf)*rinv[None, :]
        dm = np.linalg.solve(np.eye(self.n) - a*lm, bm)
        du = dm*rinv
        um = vfrz*dm
        uf = 0.5*(vfrz + np.roll(vfrz, -1))
        ds = (1 - self.f)*muf*(np.roll(du, -1) - du)/self.dx
        w = (uf*ds - np.roll(uf*ds, 1))/self.dx
        le = self.d2mat((1 - self.f)*kapf)*(rinv/self.cv)[None, :]
        dtau = np.linalg.solve(np.eye(self.n) - a*le, be - um + a*w)
        return dm, dtau, um

    def step(self, u, dt, form):
        if form not in STAGE_FORMS:
            raise ValueError('unknown stage form %r' % form)
        u = u.copy()
        muf, kapf = self.coefs(u)
        if form == 'lie':
            nold = None
            for k in range(3):
                nn = self.nexp(u)
                u = u + dt*GAM[k]*nn + (dt*ZET[k]*nold if k else 0.0)
                nold = nn
            g = self.gdiff(u, muf, kapf)
            v, _, _ = self.prim(u)
            dm, dtau, um = self.solve_pair(self.th*dt, dt*g[1], dt*g[2], u[0], v, muf, kapf)
            u[1] += dm
            u[2] += dtau + um
            return u
        rold = gold = None
        for k in range(3):
            a = self.th*dt*BET[k]
            nn = self.nexp(u)
            gn = self.gdiff(u, muf, kapf)
            rn = nn + gn
            b = dt*GAM[k]*rn + (dt*ZET[k]*(rold + gn - gold) if k else 0.0)
            rho_new = u[0] + b[0]
            v0, _, _ = self.prim(u)
            if form == 'lagged':
                dm, dtau, um = self.solve_pair(a, b[1], b[2], u[0], v0, muf, kapf)
                u[1] += dm
                u[2] += dtau + um
            else:
                e0 = u[2]/u[0]
                dm, dtau, um = self.solve_pair(a, b[1] - b[0]*v0, b[2] - b[0]*e0, rho_new, v0, muf, kapf)
                u[1] = u[1] + b[0]*v0 + dm
                u[2] = u[2] + b[0]*e0 + dtau + um
            u[0] = rho_new
            rold, gold = rn, gn
        return u


def uniform(n, rho0, u0, t0=T_REF, r=R_GAS, gam=GAMMA):
    p0 = rho0*r*t0
    return np.array([np.full(n, rho0), np.full(n, rho0*u0), np.full(n, p0/(gam - 1) + 0.5*rho0*u0**2)])


def symbol(model, u0, dt, form, nk):
    """3x3 amplification symbol of one step at wavenumber index nk about the uniform state u0 (central
    differences of the nonlinear step)."""
    n = model.n
    kx = 2*np.pi*nk*np.arange(n)/n
    scale = np.array([u0[0, 0], max(abs(u0[1, 0]), u0[0, 0]*100.0), u0[2, 0]])
    sym = np.zeros((3, 3), complex)
    phase = np.exp(-1j*kx)
    for col in range(3):
        resp = []
        for shape in (np.cos(kx), np.sin(kx)):
            eps = 1e-6*scale[col]
            pert = np.zeros((3, n))
            pert[col] = shape*eps
            resp.append((model.step(u0 + pert, dt, form) - model.step(u0 - pert, dt, form))/(2*eps))
        jc = resp[0] + 1j*resp[1]
        for row in range(3):
            sym[row, col] = (phase*jc[row]).sum()/n/scale[row]*scale[col]
    return sym


def growth(model, u0, dt, form, nk):
    """growth rate [1/s] of the least-damped eigenmode at wavenumber index nk"""
    return np.log(np.abs(np.linalg.eigvals(symbol(model, u0, dt, form, nk))).max())/dt


def max_growth(model, u0, dt, form):
    """the largest growth rate over the grid's wavenumbers 1..n/2 - 1 (kdx = pi is the central null)"""
    return max(growth(model, u0, dt, form, nk) for nk in range(1, model.n//2))


def point(nu=2e8, dx=500.0, dt=0.54, u0=-132.0, f_rem=0.0, theta=1.0, n=20):
    """growth rates at kdx = 2 pi/5 (nk = n/5) and the largest over kdx, for every form"""
    m = Model(n, dx, mu=nu, f_rem=f_rem, theta=theta)
    base = uniform(n, 1.0, u0)
    return {form: (growth(m, base, dt, form, n//5), max_growth(m, base, dt, form)) for form in STAGE_FORMS}


def map_point(d_num, courant, f_rem=0.0, theta=1.0, n=20, dx=500.0, u0=-132.0, form='lifted'):
    """the largest growth rate over kdx at diffusion number D = nu dt/dx^2 and Courant number |u| dt/dx"""
    dt = courant*dx/abs(u0)
    nu = d_num*dx**2/dt
    m = Model(n, dx, mu=nu, f_rem=f_rem, theta=theta)
    return max_growth(m, uniform(n, 1.0, u0), dt, form)


def smooth_state(n=32, dx=500.0):
    x = (np.arange(n) + 0.5)*dx
    ln = n*dx
    rho = 1.0 + 0.2*np.sin(2*np.pi*x/ln)
    u = -132.0 + 20.0*np.sin(2*np.pi*x/ln + 0.7)
    t = T_REF*(1.0 + 0.05*np.cos(2*np.pi*x/ln + 0.3))
    p = rho*R_GAS*t
    return np.array([rho, rho*u, p/(GAMMA - 1) + 0.5*rho*u**2])


def order(form, nu=2e6, theta=1.0, n=32, dx=500.0, t_end=2.0, dt0=0.05, levels=3):
    """observed time order of the velocity by self-convergence: log2 of the ratio of successive differences
    of the solutions at dt0, dt0/2, ..., dt0/2^levels"""
    m = Model(n, dx, mu=nu, theta=theta)
    u_init = smooth_state(n, dx)
    sols = []
    for j in range(levels + 1):
        dt = dt0/2**j
        u = u_init.copy()
        for _ in range(int(round(t_end/dt))):
            u = m.step(u, dt, form)
        sols.append(u[1]/u[0])
    diffs = [np.abs(sols[j] - sols[j + 1]).max() for j in range(levels)]
    return [float(np.log2(diffs[j]/diffs[j + 1])) for j in range(levels - 1)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('what', choices=('point', 'map', 'order'))
    ap.add_argument('--nu', type=float, default=None)
    ap.add_argument('--dx', type=float, default=500.0)
    ap.add_argument('--dt', type=float, default=0.54)
    ap.add_argument('--u', type=float, default=-132.0)
    ap.add_argument('--f', type=float, default=0.0)
    ap.add_argument('--theta', type=float, default=1.0)
    a = ap.parse_args(argv)
    if a.what == 'point':
        res = point(2e8 if a.nu is None else a.nu, a.dx, a.dt, a.u, a.f, a.theta)
        for form in STAGE_FORMS:
            print('%-7s growth at kdx 2pi/5 %+.3e 1/s   largest over kdx %+.3e 1/s' % ((form,) + res[form]))
    elif a.what == 'map':
        ds = [1, 10, 100, 1000, 10000]
        cs = [0.01, 0.03, 0.1, 0.143, 0.3]
        for form in ('lagged', 'lifted'):
            print('%s, f = %g, theta = %g: largest growth over kdx [1/s], rows D, columns C %s'
                  % (form, a.f, a.theta, cs))
            for d in ds:
                print('  D %6g ' % d + ' '.join('%+.2e' % map_point(d, c, a.f, a.theta, form=form) for c in cs))
    else:
        for form in STAGE_FORMS:
            print('%-7s observed order %s' % (form, ' '.join('%.2f' % o for o in
                                                             order(form, 2e6 if a.nu is None else a.nu,
                                                                   a.theta))))
    return 0


if __name__ == '__main__':
    sys.exit(main())
