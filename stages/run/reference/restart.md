# Restart — continue a run from a checkpoint frame

A restart is a mode of the [run](../SKILL.md) skill: it resumes an interrupted run, or extends a
finished one in time, on the **same grid**, and it launches through the same gate as a fresh run.
The container itself (row grammar, sections, digests, commit protocol) is described in
[file-flow-and-invariants.md §2.1](../../../warmx/reference/file-flow-and-invariants.md#21-the-checkpoint-container-headerext--velext);
the user manual's chapter is [`doc/source/user/running.rst`](../../../../doc/source/user/running.rst).
A wallclock chain restarts its segments by itself; its rules are the chain contract,
[run-manifest.md](run-manifest.md).

Contents: [Frame rules](#frame-rules) ·
[The step extension and the restart token](#the-step-extension-and-the-restart-token) ·
[Plain restart](#plain-restart-same-grid) · [AMR restart](#amr-restart-native-and-carve) ·
[Header compatibility](#header-compatibility) ·
[What a continued run writes](#what-a-continued-run-writes)

## Frame rules

- A frame is two files on every deck class: the payload `vel.<ext>` and the ASCII
  `header.<ext>`. **The header is the commit record**, written last: a header on disk means the
  frame is complete; a `vel.<ext>` with no header beside it is an interrupted write and never a
  restart source.
- `#end <nsec> <payload_bytes>` states the payload size; a `vel.<ext>` of another size is a
  truncated frame (`chain_step.sh`, `hpc_reattach.sh`, `triage.sh` and `manifest.py inventory`
  apply that test). Every read re-checks each section's payload digest and refuses a frame that
  does not match it.
- Only container version 2 is read; regenerate an earlier frame from its run.
- There are no sidecar files (`header_<zone>`, `header_ion`, `spref`, `topen`, `header_amr`): a
  restart leg stages the two files of one frame, and the pair of the step it resumes from is
  kept together ([file-flow §3](../../../warmx/reference/file-flow-and-invariants.md#3-invariants-must-hold),
  invariant #6).
- A missing `ion` section cold-starts the ion state with a warning, so `chain_step.sh decide`
  refuses such a frame rather than lose a spun-up trunk; a missing `ema` section is
  cold-seeded with an advisory.
- An add-zones restart (`i_restart 2`) starts a zone absent from the frame's block table from the
  deck's initial field and the ion cold seed. A zero-step add-zones leg (`n_steps 0`) rewrites
  the frame it resumed from: copy the source frame first when it is to be restarted from again.
- A restart keeps the grid. There is no remesh path onto a new or finer grid.

## The step extension and the restart token

The six-digit extension (`002000` = step 2000) is the `nt_scale 1` default. A deck that sets
`nt_scale` to `100`, `1000` or `1000000` names every dump with the five-digit quotient
`nt/nt_scale` plus a magnitude letter (`c` = 100, `k` = 1000, `m` = 1000000), so step 12000 at
`nt_scale 1000` is `vel.00012k`; any other value is refused at deck check (issue #215).
`nt_scale` is the only way to keep names unique past step 999999. **The deck token carries the
same suffix**: the reader takes the magnitude from the `nt_restart` token, not from `nt_scale`.

| Frame on disk | Deck keys |
|---|---|
| `vel.002000` | `i_restart 1`, `nt_restart 2000` |
| `vel.00012k` | `i_restart 1`, `nt_restart 12k` |
| `vel.00012c` | `i_restart 1`, `nt_restart 12c` |
| `vel.00012m` | `i_restart 1`, `nt_restart 12m` |

`nt_restart 12000` for `vel.00012k` names no file on disk. The step counter and the model clock
are restored from the header, so the token only has to name the file. The extension encodes
`floor(nt/nt_scale)`, so two dumps inside one `nt_scale` decade share a name and the later
overwrites the earlier: align `n_skip_v` with `nt_scale` and make `n_steps` a whole multiple of
`n_skip_v` (or set `i_write_vel_end 0`); the deck check advises on these classes. A run
directory carrying both extension families is refused as ambiguous by the chain controller.

## Plain restart (same grid)

1. Pick a **committed** frame: a `header.<ext>` with `vel.<ext>` beside it at its declared size.
   `python3 skill/stages/run/scripts/manifest.py inventory <run_dir>` lists every frame with its
   payload-size verdict.
2. Set the restart keys, `i_restart 1` and `nt_restart <token>` (the token that names the
   frame, table above), and the horizon keys the continuation changes (`n_steps` counts this
   leg's own steps; `t_finish` is model time):
   - **A run directory with a `case-spec.json`** (every case a user requests): set them in the
     spec's `mechanical_params` (a suffixed token as a string, `"12k"`) and regenerate the deck
     with `skill/stages/case-setup/scripts/gen_deck.py`
     ([case-setup, Changing a deck](../../case-setup/SKILL.md#changing-a-deck)). The run gate
     compares the deck with the spec on every launch but a managed chain segment
     (`spec_gate.sh --chain-managed`), so a key edited in the deck alone is a `MISMATCH` where
     the spec states it and an unrecorded change where it does not. These keys are mechanical:
     the continuation is approved at the run launch, with no new science CONFIRM.
   - **A deck without a specification**: `skill/stages/run/scripts/deck_edit.sh set`.
3. Launch through the [run](../SKILL.md) gate on the **same grid**, from a directory that holds
   the frame pair (the gate refuses a deck whose named `header.<ext>`/`vel.<ext>` is absent),
   the `grid.dat` and background files the frame was written with
   ([Header compatibility](#header-compatibility)) and, on a case with a specification, the
   stage ledger with its approved `grid` entry. The rank count and the pencil shape are free:
   the payload layout is a function of the block table alone, so a frame written at one
   decomposition restarts at any other.

On an `i_pencil_ion 1` deck that states no `w_pencil_ion`, the leg resolves its band weight from
the header's calibration record and adopts a new pencil layout whenever the layout objective
gains more than 2 % (issue #332): bitwise inert under the deterministic-summation keys, round-off
otherwise. For a restart-versus-straight byte comparison, a bit-reproducibility study or the
reproduction of a terminated run, **state `w_pencil_ion`** at the effective weight the earlier
leg's `reproducing keys:` line printed; that freezes the layout. Parameter definitions:
[warmx-inp-parameters.md](../../../warmx/reference/warmx-inp-parameters.md).

## AMR restart (native and carve)

**Native forest frame** (`#ckpt` engine `2`, written by an `i_amr 1` run):

- The forest topology and every patch's state are restored **bit-exactly** (a zero-step restart
  rewrites the frame byte for byte) at any rank count: ownership is never stored, the partition
  is re-derived on read. The restarted trajectory continues the uninterrupted run bitwise, with
  the grid-scale filters on or off, because every dump is a fixpoint of the restart path
  (issue #503).
- Across rank counts the trajectory is bitwise only under ordered reductions: `i_ipot_det_sum 1`
  and, under the Krylov diffusion (`i_dycore 1`), `i_imp_det_sum 1`; otherwise
  the two counts agree at round-off.
- Regrid scheduling resumes where it stopped (the quiet streak and the newborn ramp countdowns
  ride the block table), and the product ledgers are healed from disk, so frame numbering
  continues. `t_amr_start` is a plain gate on model time: a restart past it resumes with regrids
  active.
- The forest-geometry keys must not change: a native frame whose `Nx/Ny/Nz`, `amr_bx`/`amr_bz`,
  `amr_max_level` or field counts contradict the deck is fatal. A static leaf map
  (`i_amr_static_map 1`) is not read on a native restart (a NOTE says so). With the
  forest-resident plasma armed, a leg that states no `w_amr_ion` re-resolves the ion-leaf weight,
  so a restart-versus-straight comparison states it.

**Carve** (a frame the zone engine wrote, `#ckpt` engine `1`, under a deck with `i_amr 1`):

- The patches are carved from the frame's state, the loader runs its consistency pass and the
  static spin-up refines from scratch, so the start is **not bit-faithful** at fine scales, and
  the `tau_open` running mean is shifted by the spin-up's change of each row's composite mean
  (issue #463).
- The header comparison reads `i_amr`, `amr_max_level`, `amr_bx` and `amr_bz` as non-fixed keys
  under one `NOTE: carve start` line (`run_header_io.f read_header()`), while `k_interface` and
  the mesh stay fixed: a zoned forest's production start is a zone-engine frame of the same
  zoned deck. `chain_step.sh decide` prints a NOTE naming a carve.

On both paths a torn or absent frame at the restart extension is fatal, and on the Cartesian 1-D
class in deviation form a frame without the header row `#bak col 1` is refused before any header
comparison (continue it with the program that wrote it). The forest's ion sections and their
entry rules: [`doc/source/user/amr.rst`](../../../../doc/source/user/amr.rst), *Restart* and
*Ionosphere on the forest*.

## Header compatibility

The full list is in [`doc/source/user/input.rst`](../../../../doc/source/user/input.rst) under
`i_restart` (its header rows and fixed keys), `nt_restart` and `i_hdr_stamp`. The rules to act on:

- **The frame form.** Every frame carries one row `#frame form <p>`, the constant `CK_FRAME_FORM`
  of the program that wrote it (`checkpoint_io.f ck_end()`). On a restart a program that steps
  checks it right after `init()` (`checkpoint_driver.f ckpt_form_check()`): another value, no row
  or several rows stop every rank before the first step and before any frame or history file is
  written (only `params.out`, the deck echo of every launch, precedes the check), with `ERROR: the frame header.<ext> states frame form <k> and this program is of frame form
  <p>: ...`. Continue such a frame with the program that wrote it (its milestone snapshot
  `src/warmx.<sha>`) or start afresh. A reader (vel2slice; atmos_verify on a
  restart deck, which reads the frame's time alone) does not refuse a frame for its form row
  and states a difference in one NOTE. A stored run is continued and read with the programs and
  tools of the commit that wrote it. The value is raised by one in the commit of a change after
  which a frame of the program before it cannot be continued correctly (the stored state, a
  header row or an engine row it depends on means something else, or the background the program
  regenerates beside the stored state, against which that state is balanced, differs); the
  container grammar is
  versioned separately by `#ckpt` (a change of both raises both).
- Header rows are matched by name (`run_header_io.f read_header()`): every dynamic row is
  required but `filt_form`, which an absent row reads as 0 with one NOTE; any other missing
  dynamic row stops the run with `ERROR: dynamic parameter <name> NOT found in the header file!`.
  A row of a label the program does not hold is not read and is stated in one NOTE.
- A frame the program refuses on a fixed key (for example the derived `lambda_z` or `omega` of the
  wave source, or the mask pair below) is continued with the program that wrote it, or its leg is re-run.
- The grid-scale filters carry no state (issue #903): a restart restores nothing of them, and
  `filt.dat` is pruned after the restored step and continued, or kept as
  `filt.dat.leg<nt_start>[.<k>]` with one NOTE when it is not a version-4 record of the run's
  component and level counts ([filter.rst](../../../../doc/source/user/filter.rst), *What a
  Restart Restores*).
- The wind-ramp mask pair at `i_damp_wind 1` (`zc_damp_wind`, `zw_damp_wind`, derived by the
  load when the deck leaves them unset) is a fixed key of the header: a restart whose deck
  derives or states another pair than the frame's is refused.
- `n_les` may change across a restart (the component set is admitted by field name,
  `checkpoint_driver.f ckpt_read_u()`, with a NOTE); any other change of the component set is
  refused.
- Companion stamps (`i_hdr_stamp 2`, the default) refuse a restart whose `grid.dat` or
  background files differ in content: keep the original mesh file for the continuation;
  `i_hdr_stamp 1` (advisory) is the last resort because it disarms the check for every
  companion. On an add-zones restart (`i_restart 2`) the `grid.dat` slot is advisory.

## What a continued run writes

Further rows of `history.out` and of the streams beside it (each pruned back to the restored step
and then appended, so a rewound leg leaves no duplicated rows), further `.vtu` products with
their `.series`/`.pvd` ledgers pruned the same way, and new `header.<ext>`/`vel.<ext>` frames past
the restart step. A restart is not a separate gate: it re-enters the run launch gate, and an
autonomous chain is approved once, at its pre-submit confirmation
([launch-hpc.md](launch-hpc.md#pre-submit-confirmation-allocation-gate)).
