# Local remediation notes (macOS / Linux, Homebrew)

Notes the read-only detector ([detect_env.sh](../scripts/detect_env.sh)) **cannot** print, for the workstation path of the new-machine check ([build SKILL.md](../SKILL.md#new-machine)). The detector already prints each tool's status, why it is needed, and the exact `brew install …` command; the detect → report → **approve** → act → verify loop and its guardrails (no sudo, user-space only, no silent profile edits) live in that section and the [stage-gate protocol](../../../warmx/reference/stage-gate.md). For an HPC login node (Lmod/Tcl modules) use [check-hpc.md](check-hpc.md) instead.

## Homebrew is a meta-prerequisite

The remediation commands are `brew install …`, so **Homebrew itself must exist first**. If `brew` is missing, do **not** auto-run an install-from-internet script — point the user to the official installer to run **themselves**: <https://brew.sh>. Homebrew installs everything under its own prefix (`/opt/homebrew` on Apple Silicon, `/usr/local` on Intel) with **no sudo** and no system modification. Only after Homebrew is in place do the `brew install …` commands apply.

## netCDF (optional — `vel2netcdf.py` only)

Needed **only** for the `vel2netcdf.py` converter; nothing in the core build/run spine touches it.

```bash
brew install netcdf            # the C library + nc-config
pip3 install --user netCDF4    # the Python module vel2netcdf.py imports
```

`pip3 install --user` writes into your per-user site-packages — no sudo, no virtualenv required.

## ParaView (optional — GUI only)

```bash
brew install --cask paraview   # GUI app; large download; SEPARATE approval
```

A **GUI cask** (large app bundle) — gate it behind its own separate approval, not folded into the compiler/MPI batch. **Headless runs do not need ParaView.** A headless `pvbatch`/`pvpython` pipeline requires a custom **OSMesa / EGL** build of ParaView, which Homebrew **cannot** auto-install; for headless work, skip ParaView entirely.
