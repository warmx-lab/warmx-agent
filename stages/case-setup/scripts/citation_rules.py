# -*- coding: utf-8 -*-
"""The tables the citation gate checks solver-source citations against
(issues #221, #225, #233, #309 and #917).

Why this file exists
--------------------
The hand-encoded tables in build_schema.py, the mirrored refusals in
validate_deck.py, the grid-stage deck checkers, the chain controller, the
parse-parity tests and a number of prose surfaces cite the solver sources as
the provenance the next editor of a rule follows.  Those citations are
scrubbed out of every generated artifact and nothing regenerates them, so a
citation that no longer names its rule misleads silently.  `build_schema.py
--check-citations` (which `--check` runs) re-reads the live solver sources
and fails on every citation that does not resolve.

Citations are written by NAME, never by line: an insertion shifts the lines
under a numeric pin with non-constant offsets on every solver landing, while
a routine name, a block name or a deck key does not move with them.

  <file>.f <routine>()      a subroutine, function, module, program or entry
                            the file declares (table-free)
  <file>.f <name> block     a named region or rule set with no routine of its
                            own, pinned by NAMED_BLOCK_RULES below
  <file>.f <param> range    a deck-key range check: a live set_labels.f label
                            the file mentions as a token (table-free)

Named blocks
------------
NAMED_BLOCK_RULES keys a solver file -> block name -> fragments.  A block is
the region or rule set its name stands for: a check_inputs.f block is named
by the deck key whose rules it states (i_kbg, n_les) or by its region
(gravity_wave, value_refusals); a block of another file by the section it
names (grid_cartesian.f zone_count, warmx.f step_loop).  The gate checks that a
cited name has a row, that every fragment of the row still occurs in the
cited file, and that every row is cited by some citation in the tracked
tree.  The existence test is FILE-scoped -- the fragments are sought in the
whole cited file, not inside the region -- so a fragment must be distinctive
in the file (a refusal message, a predicate that occurs once), never a bare
parameter name: a bare name survives gutting the whole block down to one
mention, which is a vacuous check.  Where a hand-encoded table mirrors
check_inputs.f (build_schema.py, validate_deck.py) the fragments are the
rule's own predicate and message, so a rewritten or deleted rule fails the
gate and points its editor at the mirror.  The name sits on ONE line with its
file (the sweep is a per-line regex), and it is an identifier plus the
punctuation a non-identifier name carries ('iubc_z1==11', a hyphen).

Numeric pins
------------
A numeric `<file>.f:N[-M]` pin -- with a chained tail `,N2[-M2]`, `/N2[-M2]`
or `/:N2[-M2]`, a bare `:N` read as N-N -- is refused everywhere outside
skill/, and under skill/ it is admitted only where no name identifies the
cited text and only with a SOURCE_CITATIONS row: path (relative to the skill/
root) -> [(rule, src, tokens)], rows matched to sites POSITIONALLY within
each cited solver file, the tokens case-sensitive substrings the cited range
must contain (a list per range for a chained tail).  The range must also be
at most MAX_RANGE_WIDTH lines unless WIDE_RANGE_ALLOW names it.  That gate is
aggregate -- a shifted range that still holds its tokens passes -- so a
landing that shifts lines under a pin re-points it by hand.  The tree carries
no numeric pin: every one was converted to a name (issue #917).

Where each form may be written, and its checker
-----------------------------------------------
"Tracked tree" means what `git ls-files -c -o --exclude-standard`
enumerates: the git index (committed or staged files) plus every untracked
file no .gitignore rule excludes -- so a stray citation is refused before its
file is even staged, and an ignored run directory inside the checkout is
never gated.  The tracked-file count the gate prints is the index alone, and
the suite refuses an untracked, non-ignored text file outside skill/ by name
(stage the file, ignore it or remove it).

  form                          scope          checker
  ----------------------------  -------------  ---------------------------
  <file>.f:N[-M] (chained too)  skill/ only    check_citations, against
                                               SOURCE_CITATIONS below
  <file>.f:N[-M] anywhere else  tracked tree   check_no_line_pins_outside_
                                               skill -- must be zero
  <file>.f <routine>()          tracked tree   check_symbol_citations: the
                                               file must declare the name
                                               (declares() below)
  <file>.f <name> block         tracked tree   check_citations, against
                                               NAMED_BLOCK_RULES below
  <file>.f <param> range        tracked tree   check_range_citations: a live
                                               set_labels.f label, present
                                               in the cited file (matched as
                                               a TOKEN, so a longer label
                                               containing it does not count)
  <file>.f + tail on next line  tracked tree   check_split_citations: a
                                               citation must sit on ONE line
                                               or nothing checks it

The gate prints the size of each population (line-range sites and ranges,
named-block sites, symbol sites, parameter-range sites, tracked files outside
skill/).  The totals are not pinned: a count moves with every text edit, and
every defect a count could reveal the resolve checks above already report by
name.  tests/test_source_citations.py holds only that each population that
the tree carries is non-empty, so a sweep that silently stops matching cannot
pass.

Two notational rules follow from the checkers being per-line regexes over
raw text.  A bare continuation tail -- ':N-M' with the file name only implied
by the surrounding prose -- is not used.  And a citation sits on ONE line:
a `<file>.f` left at the end of a line with its routine name, block name,
range keyword or line number on the next is invisible to the checkers above;
check_split_citations reports a `<file>.f` at the end of a line whose next
non-blank line opens with a citation tail (`<routine>()`, `<name> block`,
`<param> range` or ':N[-M]'), after an optional fixed-form or '#' comment
prefix and the asterisk run of the solver's banner comments.

Two files are deliberately NOT scanned: this table itself (its strings are
data, not citations) and tests/test_source_citations.py (its fixture strings
name a fake source file).  The third-party
stages/validate/scripts/iono_golden tree is exempt by path.  External sources
that are not in this tree -- the GEMINI `.f90:` references in
ionospheric_dynamics.f and iono_verify.f -- are cited freely and checked by
nothing; they are structurally exempt because the regex requires ':'
immediately after '.f'.

The declaration rule
--------------------
DECL_RE and declares() are the one statement of what it means for a solver file
to declare a routine: build_schema.py check_symbol_citations() calls declares()
for every `<file>.f <routine>()` citation, and the manuscript ledger's code and
equation evidence finds a routine's text through the same rule, so a citation
and a ledger item agree on what a declaration is.
"""
import re

# A Fortran declaration of <ident>, fixed-form and case-insensitive: a %s
# template of one identifier (re.escape()d by the caller).  The type prefix of
# a typed function ('real function foo', 'integer(8) function foo') and the
# `recursive` prefix are absorbed by matching on the keyword that immediately
# precedes the name.  A fixed-form comment line (column-1 c/C/*/!) is
# excluded, so prose naming a routine is not read as its declaration; a call
# site and a longer name with the same prefix are not declarations either.
DECL_RE = (r'(?im)^(?![cC*!])[^!\n]*?'
           r'\b(?:subroutine|function|module|program|entry)'
           r'\s+%s\s*(?:\(|$)')


def declares(text, ident):
    """True when the Fortran source TEXT declares IDENT as a subroutine,
    function, module, program or entry (DECL_RE)."""
    return re.search(DECL_RE % re.escape(ident), text) is not None


# The sweep walks the WHOLE skill/ tree ('.'), so a citation written into any
# stage -- grid, monitor, validate, warmx/scripts, a new stage -- is caught the
# first time the gate runs, instead of only inside a hand-listed set of
# directories.  Paths below are relative to the skill/ root.
SCAN_ROOTS = ('.',)

SCAN_EXCLUDE = (
    'stages/case-setup/scripts/citation_rules.py',
    'stages/case-setup/tests/test_source_citations.py',
)

# The repository-wide checkers (the numeric-pin prohibition outside skill/,
# the `<file>.f <routine>()` symbol check and the `<file>.f <param> range`
# check) enumerate the cached files plus the non-ignored untracked ones, so
# an ignored run directory inside the checkout is never gated while a file a
# landing is adding is.  Paths are repository-relative, POSIX separators.
SCAN_EXCLUDE_REPO = tuple('skill/' + p for p in SCAN_EXCLUDE)

# Third-party trees whose citations name sources that are NOT in this
# repository (the GEMINI3D golden-data tooling cites GEMINI's own .f90
# files).  Nothing here can resolve them, so every repository-wide citation
# checker skips them by path.
SCAN_EXEMPT_PREFIXES = ('skill/stages/validate/scripts/iono_golden/',)

# Directory names never descended into.  '.claude' is the agent-worktree
# root: the committed .gitignore ignores it (nothing under it is tracked)
# and it holds whole re-rooted copies of this checkout,
# whose skill/ trees would lose the skill/-prefix exemption of the numeric-pin
# prohibition and report as thousands of violations under the git-less
# fallback enumeration.
SCAN_SKIP_DIRS = ('.git', '.claude', '__pycache__', '.pytest_cache',
                  '.mypy_cache')

# Compiled/binary artifacts the tree carries (the iono_golden build products,
# Fortran .mod files, byte-compiled Python).  Everything else is read as text;
# the sweep additionally skips any file that is oversized or that carries a NUL
# byte in its first block, so a nameless binary can never be decoded here.
SCAN_SKIP_SUFFIXES = ('.pyc', '.pyo', '.mod', '.o', '.a', '.so', '.gz', '.tar',
                      '.zip', '.png', '.jpg', '.pdf', '.npy', '.nc', '.vtk',
                      '.vtr', '.vts', '.vtm')
SCAN_MAX_BYTES = 4 * 1024 * 1024

# A citation is provenance for ONE rule, so a very wide range points at a whole
# region rather than at a check.  A numeric pin whose range is wider than this
# is refused unless WIDE_RANGE_ALLOW names it with the reason (a genuine
# envelope block, where the rule really is the whole block).
MAX_RANGE_WIDTH = 60
WIDE_RANGE_ALLOW = set()


# The numeric pins under skill/: none (see the module docstring).  A pin
# written where no name identifies the cited text takes a row here,
#     'stages/<stage>/<file>': [(rule, '<file>.f:N-M', [tokens]), ...],
# and the reason no name serves is stated beside the pin.
SOURCE_CITATIONS = {}


# ==========================================================================
# The lineless `<file>.f <name> block` idiom (issues #225 and #917).
#
# Every named-block citation must name a block listed here, and the block's
# fragments must still be present SOMEWHERE in the cited file -- an
# existence check, not a location check: the whole point of the idiom is
# that the region moves.  Keyed source file -> block name -> fragments.
# ==========================================================================
# Fragments are chosen as SEVERAL distinctive strings spread across the block
# (refusal messages and predicates, not bare parameter names): a bare name
# survives gutting the whole block down to one mention, which is a vacuous
# check.  Deleting or rewriting the block fails on the fragments it removes.
NAMED_BLOCK_RULES = {
    'check_inputs.f': {
        'declination': ['b_decl', 'abs(b_decl) .gt. 180.0',
                        'b_decl must be in [-180, 180]'],
        # The i_decomp rules: the Ny = 1 reset of the stated pencil
        # decomposition to the slab (the value every rank reads back through
        # values(id); cited by the NZ2D case-specs, which state
        # i_decomp 2 on a 2-D deck), the range, the reset under the patch
        # forest at Ny > 1 and the reset for a program without pencils.
        'i_decomp': ['i_decomp .eq. 2 .and. Ny .eq. 1',
                     'Info: Using a slab decomposition for your 2D ',
                     'i_decomp = 1',
                     'i_decomp .lt. 1 .or. i_decomp .gt. 2',
                     'i_decomp .eq. 2 .and. i_amr .ge. 1 .and. Ny .gt. 1',
                     'Pencils not implemented for'],
        # The reflux fragment follows the refusal's own restatement: the
        # forest hosts one IMEX arrangement (the level-coupled implicit
        # diffusion solve), so the rule is stated on the core selector and
        # its message names the explicit core it requires.  The
        # mean-wind-ramp fragment pins the full-background requirement
        # the forest ramp's masters impose.  The non-periodic-z
        # fragment pins the topology refusal: amr_setup builds the forest
        # with pz = 0, so a periodic z condition has no wrap neighbour on
        # the base faces.  Issue #367 appended the three
        # block-preconditioner refusals and issue #368 the x refinement
        # window's periodic-wrap rule (issue #353 lifted the
        # code-8-with-ramp refusal that closed the block before them).
        # Issue #458 added the migration key of the forest-resident ion
        # plasma: its range and requirement guards above the block, its
        # refusals inside it, and the NOTE that stands in for the
        # band-overlap WARNING under the key, one fragment per message;
        # the i_iono_wprof refusal carries a second fragment for the
        # reason it stands on (the profile is not certified on the
        # forest, issue #459), so a reason restated out of step with
        # the schema row fails the gate.  Issue #460 added the range
        # and requirement guards of the ion conservation instrument
        # i_iono_budget beside the key's, one fragment per message, and
        # lifted the restart refusal; issue #461 lifted the refusal of
        # a refined forest (amr_max_level>0), whose fragment left with
        # it.  Issue #462 added, beside them, the range guards of the
        # three controls of the leaf ion vote and the two-currency
        # partition (amr_ion_lmax, amr_ion_nmin, w_amr_ion) and the
        # refusal of each when stated while its intent is off, one
        # fragment per message, and the refusal of the energy-budget
        # statistics (i_e_stats=1) on the forest, whose reduction rhs1
        # takes once per local patch.  Issue #464 added the range guard
        # of the release hold's disarm key i_amr_ion_hold and its
        # refusal when stated while the leaf ion vote is not armed, one
        # fragment per message.  Issue #482 added the range and
        # requirement guards of the static leaf-map key i_amr_static_map,
        # the refusal of an absent map file and its two NOTEs (the
        # windows it does not read, the restart), and issue #480 the NOTE
        # of the domain-top row guard inside the i_iono_forest=1 block
        # (removed with the guard's lift by issue #601), one fragment per
        # message.  Issue #481 (its neutral half, the
        # native start of refined leaves) appended at the block's tail
        # the refusals of a refined fresh static start, the NOTE on
        # initial noise there and the NOTE on a
        # refined forest whose momentum row carries the background
        # pressure force under gravity, one fragment per message; the
        # last of them closes the block now.
        # Issue #347 (coarsened levels on the forest) retired i_amr_reflux,
        # whose range and pairing fragments left with it, and admitted
        # k_interface under i_amr: the blanket zone refusal is replaced by
        # the zone rules and refusals of a zoned forest (one fragment per
        # rule family, the Ny rule heading them), and the key budget and the
        # patch-cap floor are restated in their path and static-set forms,
        # whose messages close the fragment list; a zoned terrain forest
        # outside the wind-column class is refused beside the refined
        # wind-column one.  The tree-line rule of a zoned forest under the
        # implicit diffusion (2**(n + amr_max_level) divides amr_bx) is
        # one more zone rule, with its own fragment.  The admission of the
        # IMEX core on a zoned forest retired the refusal of i_dycore=1
        # with zones, whose fragment left with it.  The admission of the
        # ionosphere on a zoned forest at host depth retired the refusal
        # of the ionosphere with zones (it carried no fragment of its own)
        # and added the refusals of a refined ion forest and of the ion
        # vote amr_ind=4 with zones, one fragment each.  The admission of
        # the leaf-resident ion plasma on a zoned forest retired the refusal
        # of i_iono_forest=1 with zones (no fragment of its own), named the
        # leaf ion conduction in the tree-line rule's predicate and message
        # and added the NOTE of an unstated w_amr_ion on a zoned keyed deck,
        # one fragment each.  That NOTE was then retired (an internal-tier
        # key is not advised by a deck-check message), its fragment with
        # it, and the tree-line message names the tree lines of the leaf
        # ion conduction beside those of the implicit solve, the fragment
        # following the restated line.  The admission of dynamic regrids on
        # a zoned forest retired the refusal of amr_regrid_int > 0 with
        # zones, whose fragment left with it, and restated the vote
        # refusal's reason (the scaling on the parent lattice of a (2,1)
        # family), one more fragment.  The per-zone frames column retired
        # the refusal of a refined zoned forest on a lattice (no fragment of
        # its own).  The admission of the key-off refined ionosphere on a
        # zoned forest narrowed the refusal of a refined ion forest to the
        # plasma on the leaves, its fragment following the restated line,
        # and added the NOTE of the key-off host resolution on a zoned
        # forest, one fragment.  The admission of the plasma on refined
        # zoned leaves retired that refusal, its fragment with it.  The admission
        # of level subcycling on a zoned deck (its time levels above the
        # deck alone) replaced the zoned refusal, which carried no fragment
        # of its own, by a NOTE, one fragment.  The admission of the ion vote
        # amr_ind=4 on a zoned deck (a leaf of a (2,1) family voting on its
        # family's parent lattice, the family held on the parent statement)
        # replaced the vote's refusal by a NOTE: its two fragments left with
        # it, the NOTE's one fragment in their place.  The admission of the
        # overturning closure on a zoned forest at amr_max_level 0 replaced
        # its refusal (no fragment of its own) by a NOTE, one fragment, and
        # named the closure in the tree-line rule's predicate and message,
        # the leaf ion conduction's fragment following the restated line.
        # The admission of the field-aligned promotion amr_bprom on a zoned
        # deck (the lattice read on the extents of the source's ancestor at
        # its zone's host depth) replaced its refusal (no fragment of its
        # own) by a NOTE, one fragment.  The admission of neutral level
        # subcycling under the leaf-resident ion plasma retired that
        # refusal of the i_iono_forest=1 block, its fragment with it.
        # The removal of the migration key i_iono_forest (issue #601)
        # retired its range and requirement guards and the key-off NOTE
        # of the zoned host resolution, their fragments with them, and
        # restated the forest's refusals under the ionosphere and the
        # band-overlap NOTE, their fragments following the restated
        # lines.
        'i_amr': ['i_amr must be 0 (off) or 1 (dynamic ',
                  'prognostic TKE closure (n_les=3): the',
                  'i_amr_subcycle=1 requires i_amr=1; level ',
                  'amr_rt_tol>0 requires i_amr=1; the ',
                  'amr_cf_ramp>0 requires i_amr=1; the C-F ',
                  'amr_ema_tau>0 requires i_amr=1; the ',
                  'amr_bprom>0 requires i_amr=1; the ',
                  'amr_bprom>0 requires i_ionosphere>=1; the ',
                  'i_amr_budget must be 0 (off) or 1 (the ',
                  'i_amr_budget=1 requires i_amr=1; the ',
                  'i_amr=1 with the wind ramp ',
                  'i_amr=1 on a zoned deck at Ny>1: ',
                  'requires every k_interface to be a ',
                  'Nx to be a multiple of',
                  'of the implicit solve, of the leaf ion ',
                  'i_amr=1 on a zoned deck with ',
                  'i_amr=1 on a zoned terrain deck ',
                  'NOTE: i_amr_subcycle=1 on a zoned deck: ',
                  'NOTE: amr_ind=4 on a zoned deck: a leaf ',
                  'the leaf ion conduction (i_ionosphere>=1)',
                  'NOTE: i_ovmix=1 on a zoned forest: the ',
                  'NOTE: amr_bprom>0 on a zoned deck: the ',
                  'i_amr=1 at Ny=1 holds one y block ',
                  'i_amr=1 y blocks: n_pencil_y must ',
                  'i_amr=1 refuses Ny=2: one y block',
                  'i_amr=1 requires non-periodic z: the ',
                  'Smagorinsky-Lilly closure (n_les=1):',
                  'energy-budget statistics (i_e_stats=1):',
                  'i_pcg_blk/=1 requires i_amr=1; the block ',
                  'pcg_blk_it requires i_amr=1; the block ',
                  'i_pcg_diag>0 requires i_amr=1 or ',
                  'x_amr_lo > x_amr_hi selects the ',
                  'i_iono_budget must be 0 (off) or 1 (the ',
                  'i_iono_budget=1 requires i_amr=1 with ',
                  'amr_ion_lmax (the level cap of ion-driven ',
                  'amr_ion_nmin (the amplitude gate of the ',
                  'w_amr_ion (the ion-leaf weight of the ',
                  'a stated amr_ion_lmax requires ',
                  'a stated amr_ion_nmin requires ',
                  'a stated w_amr_ion requires ',
                  'i_amr_ion_hold (the ion release hold of ',
                  'a stated i_amr_ion_hold requires ',
                  'i_amr_static_map must be 0 (off) or 1 (the ',
                  'i_amr_static_map=1 requires i_amr=1 with ',
                  'i_amr_static_map=1 requires the leaf map ',
                  'i_amr_static_map=1: the refinement ',
                  'i_amr_static_map=1 on a restart: a frame ',
                  'i_iono_bc_y/=0 at Ny>1: the',
                  'n_skip_iono>1: the leaf',
                  'i_iono_bc_x=1: the open ion',
                  'i_iono_sponge/=0: the ion',
                  'range [z_iono_bot, top].  The ion plasma ',
                  'NOTE: at this refined fresh static start ',
                  'the prolonged base-mesh start, not',
                  'the initial noise (flct_u or flct_t /= 0)',
                  'the AMR key budget is exceeded: the ',
                  'amr_patch_cap is below the static-set '],
        'i_dm_avg': ["'i_dm_avg'", 'i_dm_avg=13 (local volume average) is ',
                     'is not an ',
                     "'idm_beg'", "'n_dm_avg_y2'"],
        'i_ipot_e0_file': ['i_ipot_e0_file must be 0 (uniform ',
                           'i_ipot_e0_file = 1 requires ',
                           'i_ipot_e0_file = 1 is not supported '],
        'IMEX': ['i_dycore', 'i_imp_lie and ',
                 'i_imp_lie must be 0 (the per-stage ',
                 'The IMEX core requires nrk_max=3.',
                 'rkc_s_max must be >= 2'],
        # The ion-band partition block (issues #150/#276/#281): the four
        # unconditional range checks, the TWO armed refusals (the weight
        # floor and the ionosphere requirement), the forest-host NOTE that
        # replaced the patch-AMR exclusion when issue #347 lifted it, and
        # the value-aware presence guard that keeps the weight from doubling
        # as the switch.  The schema's cross-field rows assert both
        # refusals on this block's authority, so each carries its own token.
        # The two weight messages name a STATED weight since issue #332: the
        # checks run before the run-time resolution, which holds a resolved
        # weight to the same range at the resolution site instead.
        'i_pencil_ion': ['i_pencil_ion must be 0 (the historical ',
                         'a stated w_pencil_ion must lie in [0, ',
                         'f_pencil_ncap must lie in [1, 8] (hard ',
                         'n_pencil_zmin must lie in [1, 8] (minimum ',
                         'a stated w_pencil_ion must be >= ',
                         'i_pencil_ion = 1 needs an ionosphere ',
                         'i_pencil_ion = 1 under i_amr >= 1: the ',
                         'the base slab of the patch forest, which ',
                         'w_pencil_ion is set but the exact '],
        'iono': ['i_ionosphere', 'i_iono_bc_x', 'iono_date',
                 'i_iono_sza must be 0 (single-site zenith ',
                 'i_iono_floor_lock',
                 'n_count = i', 'Ny .gt. 1 .and. Ny/2**(n_count-1) .lt. 3',
                 'the 3-D zoned ionosphere needs ',
                 'Ny >= 3 in the topmost zone'],
        'ipot': ['ipot_tol', 'n_ipot_krylov', 'i_ipot_extrap',
                 'ipot_tol (the exit tolerance of the ',
                 'n_ipot_refac (banded-preconditioner '],
        'iubc_z1==11': ['iubc_z1 .eq. 11',
                        'iubc_z1=11 (surface forcing) has no ',
                        'iubc_z1=11 is not hosted on the AMR '],
        # The range check, the i_amr ownership refusal and the unzoned
        # advisory.
        'i_seam_budget': ['i_seam_budget .lt. 0 .or. i_seam_budget .gt. 2',
                          'i_seam_budget must be 0 (off), 1 (seam ',
                          'i_seam_budget >= 1 is not supported with ',
                          'flux capture (rfx_on) the patch forest owns; ',
                          'i_seam_budget >= 1 on a deck with no '],
        # The advisory of the full-field 2-delta-z scrub of issue #903 at
        # i_scrub 0 on the noise-seeded Cartesian-4D class.
        'i_scrub': ['flct_t /= 0) with i_scrub 0: this class carries ',
                    'WARNING: noise-seeded Cartesian-4D deck ',
                    'scrub (i_scrub 1, the default) for horizons '],
        'k_interface': ['k_interface', 'Nx is not divisable at interface',
                        'at least one rank per zone',
                        'z1_fade .le. 0.0'],
        'n_les': ['n_les', 'n_les=2', 'c_smag (Smagorinsky constant) must be ',
                  'the Miles-Howard gradient-',
                  'n_les must be 0 (molecular viscosity ',
                  'Info: Smagorinsky-Lilly closure (n_les=1): c_smag',
                  'seed_tke .eq. 0.0', 'WARNING: seed_tke = 0',
                  'initial state or a restart gave it', 'n_skip_model .ne. 1',
                  'n_les=3 requires n_skip_model=1', 'if( full_grid ) then',
                  'n_les=3 is not hosted on the full-grid',
                  'n_les=3 with iubc_z1=11', 'n_les=3 with periodic z'],
        # The background eddy-diffusivity profile (issue #408): the
        # range refusal of the switch, the four magnitude refusals, the
        # deviation-convention requirement and the announcement.
        # The deviation convention of the diffusive terms (issue #417): the
        # {0,1,2} range refusal and the full-background mode-2 refusal.
        'i_diff_mean': ['i_diff_meanU .lt. 0 .or. i_diff_meanU .gt. 2',
                        'i_diff_meanU and i_diff_meanT must be 0 ',
                        'i_diff_meanU/T=2 (the instantaneous planar ',
                        'at i_diff_meanU/T=1',
                        'is not formed by the implicit '],
        # The convective mixing of resolved overturning layers (issue
        # #418): the switch's range, the two magnitude refusals, the
        # refused subcycled refined forest, the refused dynamic refined
        # forest off the unit coefficient cadence, the convention
        # refusals, the note of the zoned zone-engine deck's interface
        # census, and the announcement.
        'i_ovmix': ['i_ovmix .lt. 0 .or. i_ovmix .gt. 1',
                    'i_ovmix must be 0 (no convective mixing ',
                    'c_ovmix (mixing-length fraction of the ',
                    'pr_ovmix (turbulent Prandtl number of ',
                    'i_ovmix=1 on a refined patch forest ',
                    'ERROR: i_ovmix=1 on a dynamic refined forest ',
                    'NOTE: i_ovmix=1 on a zoned deck: the unstable ',
                    'i_ovmix=1 requires non-periodic z: the ',
                    'i_ovmix=1 refuses i_diff_meanU/T=2: the ',
                    'i_ovmix=1 requires the deviation ',
                    'Info: convective mixing of resolved overturning ',
                    'c_ovmix or pr_ovmix is stated while '],
        'i_kbg': ['i_kbg .lt. 0 .or. i_kbg .gt. 1',
                  'i_kbg must be 0 (no background eddy-',
                  'i_kbg=1 requires the deck to state ',
                  'kbg_max (peak background eddy ',
                  'w_kbg (edge width of the background ',
                  'z2_kbg must exceed z1_kbg (the upper ',
                  'pr_kbg (turbulent Prandtl number of ',
                  'i_kbg=1 is not admitted on the pure ',
                  'i_kbg=1 refuses i_diff_meanU/T=2: the ',
                  'i_kbg=1 requires the deviation ',
                  'Info: background eddy-diffusivity profile ',
                  'is stated while i_kbg = 0: the profile ',
                  "index_param( 'kbg_max'"],
        'slice': ['slc_field', 'n_skip_slc', 'slc_field code 8 (direction-',
                  'slc_field ionosphere code',
                  'do i=2, size(slc_field)', 'slc_field(n) .eq. slc_field(i)',
                  'field must be listed once.'],
        'tau_mean_fac': ['tau_mean_fac .lt. 0.0',
                         'tau_mean_fac must be >= 0: multiplier on ',
                         'tau_mean_fac .ne. 0.0 .and. i_ionosphere .eq. 0 ',
                         'tau_mean_fac /= 0 needs the derived ',
                         'set i_ionosphere >= 1, or i_tau_open_neutral = 1 '],
        # The value-refusal region at the END of check_inputs.f (issues
        # #317/#318/#319): the divide-by-a-stated-zero class the arming
        # census surfaced.  build_schema.py's cross-field rows cite each of
        # its rules by this block, so the fragments name the message of
        # every rule a citation stands for: the domains of the two selectors
        # i_wave_source and i_damp_wind, the ramp duration and the NOTEs of
        # keys the stated intent does not read and of the packet windows
        # that one cell or a zero width leaves without effect, the
        # cleanse detector's saturation strength, the sponge faces, the wind
        # damping height and the gravity-wave wavelengths, and the presence
        # rules of the wind ramp's mask pair (issue #925).
        'value_refusals': ['i_wave_source must be 0 (no explicit wave ',
                           'i_damp_wind .lt. 0 .or. i_damp_wind .gt. 1',
                           'i_damp_wind must be 0 (no wind ramp) or 1 ',
                           't_force must be positive at i_damp_wind 1 ',
                           ' of the wave source, which i_wave_source 0 ',
                           'NOTE: the deck states t_force, which i_damp_wind 0 ',
                           ' = 1): the window multiplies the whole wave ',
                           ' window is formed, and the wave ',
                           'z_noise_cent must be >= 0: a centre ',
                           'packet_width_x/y/z must be >= 0 (a width).',
                           'every face selected by i_sponge needs ',
                           'osc_max must lie in (0, 1]: the cleanse ',
                           'of 0 is refused at the wave source',
                           'arms the altitude window',
                           'zw_damp_wind must be positive when stated ',
                           'ERROR: i_damp_wind 1 needs both ',
                           'zw_damp_wind shape the near-ground mask of ',
                           'positive w_sponge* and t_sponge*',
                           'set_sponge divides by both'],
        'vis_cap_nu': ['vis_cap_nu must be -1 (derive the sponge ',
                       'vis_cap_nu /= 0 requires the upper (z2) ',
                       'vis_cap_nu /= 0 is not supported on the ',
                       'vis_cap_nu .ne. 0.0', 'mod(i_sponge,10) .ne. 1',
                       'w_spongez2 .le. 0.0'],
        'w_sza_wrap': ['w_sza_wrap .lt. 0.0 .and. w_sza_wrap .ne. -1.0',
                       'w_sza_wrap must be -1 (auto), 0 '],
        'z_tmean': ['z_tmean1', 'z_tmean2',
                    'the T_band/Tb_band columns of '],
        # The rules the skill tree cites by key or region name (issue #917);
        # each comment names the rules a block stands for.
        # the b_mag plausibility advisories.
        'b_mag': ['b_mag .lt. 3.5e-5', 'b_mag .gt. 7.0e-5',
                  'abs(lat_ref) .ge. 35.0'],
        # b_dip and b_decl exclude the raw b_unit_x/y/z components.
        'b_unit': ["'b_dip'", "'b_unit_x'", 'not both', "'b_unit_y'",
                   "'b_unit_z'", "'b_decl'"],
        # dt0 required at i_cfl=0.
        'dt0': ['i_cfl     .eq. 0', "'dt0'"],
        # the consistency rules of the wave source (i_wave_source 1): a
        # horizontal wavelength and exactly one of omega and lambda_z.
        'gravity_wave': ["'ERROR: the wave source (i_wave_source 1) '",
                         'found(ind_lx) .or. found(ind_ly)',
                         'lambda_x or lambda_y',
                         'found(ind_lz) .eqv. found(ind_om)',
                         'states exactly one of omega and lambda_z; '],
        # the bar on the horizontal plane with its ghost layer,
        # (Nx+2)*(Ny+2), formed in 8-byte integers against the largest
        # default integer.
        'horizontal_plane_count': [
            'npl_chk = ( int(Nx,8) + 2 )*( int(Ny,8) + 2 )',
            'npl_chk .gt. int(huge(Nx),8)', ' give (Nx+2)*(Ny+2) = ',
            'which the solver counts horizontal points; lower Nx or '],
        # i_backg_flux=1 and no wave source at a fresh start on a lattice
        # background.neutral.
        'i_backg_flux': ['l_bg_lattice .and. i_restart .eq. 0',
                         'i_backg_flux .ne. 1', 'flux removed) on a lattice',
                         "'ERROR: a fresh start on a lattice '",
                         'forms no wave source: '],
        # the georeference promotions and the omega_earth refusal at
        # i_coriolis/=0.
        'i_coriolis': ['i_coriolis .ne. 0', "'R_earth'", "'omega_earth'",
                       "'lat_ref'", "'x_ref'", "'y_ref'",
                       'found(i2) .and. omega_earth .eq. 0.0',
                       'disables rotation silently'],
        # the per-probe time-series promotions.
        'i_dir_ts': ["'i_dir_ts'//ext", "'pos_ts'//ext", "'i_beg_ts'//ext",
                     "'i_end_ts'//ext", "'j_beg_ts'//ext", "'j_end_ts'//ext",
                     "'k_beg_ts'//ext", "'k_end_ts'//ext"],
        # the Cartesian-only energy statistics.
        'i_e_stats': ['i_e_stats .eq. 1 .and. i_grid .ne. 1',
                      'Energy stats only work for i_grid=1'],
        # the zoned full-grid refusal.
        'i_full': ['i_full .eq. 1 .and. k_interface(1) .ne. 0',
                   'issues #219/#226', 'lateral metric',
                   'rhs3 interface ghost'],
        # the lateral condition classes of the implicit Krylov diffusion.
        'krylov_lateral': ['call lateral_codes_certified( l_lat_ok )',
                           'increment-image classes certified',
                           'such a deck takes the'],
        # the two-way refusal of i_iono_floor_lock=0.
        'i_iono_floor_lock': ['i_iono_floor_lock .eq. 0',
                              'two-way coupling (i_ionosphere=2) '],
        # the i_iono_lya night-arm advisories.
        'i_iono_lya': ['i_iono_lya .eq. 1', 'i_iono_euv_night .eq. 0',
                       'the night arm is inert.', 'q_iono_night .ge. 1.0e4',
                       'still dominates at night'],
        # the patch-AMR refusal and the inert-scale advisory of i_iono_metal.
        'i_iono_metal': ['i_iono_metal .eq. 1 .and. i_amr .ge. 1',
                         'hosting carries the seven-species set',
                         'i_iono_metal .eq. 0', 'q_iono_met .gt. 0.0',
                         'have no effect '],
        # the ion sponge faces: open ion x/y need both faces, each selected
        # face its width and time.
        'i_iono_sponge': ['i_iono_spx1 .eq. 1', 'w_iono_spx1', 't_iono_spx1',
                          'i_iono_spx2 .eq. 1', 'w_iono_spx2', 't_iono_spx2',
                          'i_iono_spy1 .eq. 1', 'w_iono_spy1', 't_iono_spy1',
                          'i_iono_spy2 .eq. 1', 'w_iono_spy2', 't_iono_spy2',
                          'i_iono_sponge = 11??', 'i_iono_sponge = ??11',
                          'w_iono_spy2 .le. 0.0', 'needs positive w_iono_sp*'],
        # the georeference required at i_iono_sza=1.
        'i_iono_sza': ['i_iono_sza .eq. 1 .and. i_ionosphere .ge. 1',
                       "'lon_ref'"],
        # i_iono_wprof needs the deterministic fold; its advisory below
        # two-way.
        'i_iono_wprof': ['i_iono_wprof .eq. 1 .and. i_ipot_det_sum .ne. 1',
                         'deterministic feedback fold', 'i_iono_wprof .eq. 1',
                         'i_ionosphere .le. 1', 'iono_wprof.out will '],
        # the cell-count bar and the slice cadence of i_slc_vol=1.
        'i_slc_vol': ['i_slc_vol .eq. 1',
                      'int(Nx,8)*int(Ny,8)*int(Nz,8) .gt. 8000000_8',
                      'refused above 8 million ', 'vel2slice.',
                      'n_slc_xy + n_slc_xz + n_slc_yz .eq. 0 .and.',
                      'n_skip_slc .gt. n_steps .and. t_skip_slc .ge. 1.0e9',
                      'needs the slice cadence '],
        # the i_sponge mask decode and its face promotions.
        'i_sponge': ['i_spongex1 .ne. 0', "'w_spongex1'", "'t_spongex1'",
                     'i_spongex2 .ne. 0', "'w_spongex2'", "'t_spongex2'",
                     'i_spongey1 .ne. 0', "'w_spongey1'", "'t_spongey1'",
                     'i_spongey2 .ne. 0', "'w_spongey2'", "'t_spongey2'",
                     "'w_spongez1'", "'t_spongez1'", 'i_spongez2 .ne. 0',
                     "'w_spongez2'", "'t_spongez2'", 'is = i_sponge',
                     'i_spongex1 = 1', 'i_spongez2 = 1'],
        # the itbc_x1 set and its x1/x2 pairing.
        'itbc_x1': ['itbc_x1 .lt. 0', 'invalid itbc_x1',
                    'itbc_x1 .eq. 5 .and. itbc_x2 .ne. 5'],
        # the iubc_x1 pairings with iubc_x2 and itbc_x1.
        'iubc_x1': ['iubc_x1 .eq. 5 .and. iubc_x2 .ne. 5',
                    'iubc_x1 .eq. 4 .and. iubc_x2 .ne. 4',
                    'iubc_x1 .eq. 5 .and. itbc_x1 .ne. 5',
                    'iubc_x1 .eq. 4 .and. itbc_x1 .ne. 4'],
        # n_skip_b and t_skip_b exclusive.
        'n_skip_b': ["'n_skip_b'", "'t_skip_b'", 'both n_skip_b and t_skip_b'],
        # n_skip_h and t_skip_h exclusive.
        'n_skip_h': ["'n_skip_h'", "'t_skip_h'", 'both n_skip_h and t_skip_h'],
        # n_skip_s and t_skip_s exclusive.
        'n_skip_s': ["'n_skip_s'", "'t_skip_s'", 'both n_skip_s and t_skip_s'],
        # n_skip_v and t_skip_v exclusive.
        'n_skip_v': ["'n_skip_v'", "'t_skip_v'", 'both n_skip_v and t_skip_v'],
        # n_steps or t_finish required.
        'n_steps': ["'n_steps'", "'t_finish'", 'n_steps or t_finish'],
        # nt_restart required at i_restart>=1.
        'nt_restart': ["'nt_restart'"],
        # the nt_scale advisory pair.
        'nt_scale': ['floor(nt/nt_scale)', 'mod(n_skip_v,nt_scale) .ne. 0'],
        # the R_grav magnitude refusal of the default gravity law of
        # background.neutral (no #gravity line).
        'R_grav': ['R_grav .le. 1.0e6', 'the default gravity law of ',
                   'standard gravity'],
        # a region field code listed once.
        'sub_field': ['do i=2, size(sub_field)',
                      'sub_field(n) .eq. sub_field(i)',
                      'field must be listed once.'],
        # the subvolume box requests: complete pairs, strides, contiguous
        # numbering, request and cadence together.
        'subvolume': ['found(iu1) .neqv. found(iu2)',
                      'the x-axis pair of subvolume request ',
                      'found(iv1) .neqv. found(iv2)',
                      'the y-axis pair of subvolume request ',
                      'found(ii) .neqv. found(ij)',
                      'the z-axis pair of subvolume request ',
                      'i_skip_sub(n) .lt. 1 .or. j_skip_sub(n) .lt. 1 .or.',
                      'must each be >= 1.', 'n .ne. n_sub_chk + 1',
                      'number the box requests ', 'contiguously from 1.',
                      'a cadence is armed when its key is set',
                      'n_skip_s .lt. 1000000000 .or. t_skip_s .lt. 1.0e9',
                      'is armed but no box request',
                      'else if( n_sub_chk .gt. 0 ) then', 'never be written.'],
        # t_force required under the wind ramp (i_damp_wind 1).
        't_force': ["'t_force'"],
        # the zero gravity law of background.neutral (#gravity g0=0) and the
        # ionosphere, whose ion seed divides by g.
        'zero_law': ['if( nf_glaw .eq. NF_LAW_ZERO ) then',
                     'i_ionosphere >= 1: the ion seed divides by g; '],
        # vis_cap_zfrac consulted only under the derived cap.
        'vis_cap_zfrac': ["index_param( 'vis_cap_zfrac'",
                          'found(i) .and. vis_cap_nu .ne. -1.0',
                          'vis_cap_zfrac is set but the derived cap '],
        # z1_fade>0 on a zoned terrain deck.
        'z1_fade': ['i_grid .eq. 2 .and. z1_fade .le. 0.0',
                    'zonal refinement requires'],
    },
    # The grid.dat header wire format (issue #314).  The record is written by
    # grid_hdr_write/grid_hdr_write2 and recognized by grid_hdr_probe, and
    # skill/stages/postprocess/scripts/grid_io.py mirrors BOTH halves in
    # Python -- the offsets it computes are file offsets, so a silent change
    # to the layout would make every Python reader read node coordinates out
    # of the header.  The fragments bracket the writer head to tail (its
    # entry, its buffer refusal, the generation-1 prefix call it delegates
    # to, the third-line write, its format and the closing newline) and pin
    # the probe's decisions on BOTH generations: the size clamp and the
    # newline-at-159 test that decide whether a header exists at all (which
    # probe_header mirrors decision for decision, and whose loss would make
    # a short or headerless mesh read as a header), and the two
    # generation-2 tests.  A rewrite of either half therefore fails.
    'grid_hdr.f': {
        'generation2': ['subroutine grid_hdr_write2( hdr, i_dat_type, '
                        'n_fit, rot,',
                        'if( len(hdr) .lt. n_grid_hdr2 ) then',
                        'call grid_hdr_write( hdr(1:n_grid_hdr), '
                        'n_grid_hdr, i_dat_type,',
                        'write(hdr(n_grid_hdr+1:n_grid_hdr2),120) R_earth',
                        "120   format('# R_earth=', f16.6)",
                        'hdr(n_grid_hdr2:n_grid_hdr2) = newline',
                        'if( isize .lt. int(n_grid_hdr,8) ) return',
                        'if( hdr(n_grid_hdr:n_grid_hdr) .ne. achar(10) ) '
                        'then',
                        "if( hdr(n_grid_hdr+1:n_grid_hdr+2) .eq. '# ' .and.",
                        'hdr(n_grid_hdr2:n_grid_hdr2) .eq. achar(10) ) then',
                        'if( istat .eq. 0 .or. istat .eq. 2 ) then',
                        'n_len = n_grid_hdr2'],
    },
    # The solver's refusals of a mesh it reads (doc/source/user/grid.rst,
    # The solver's checks of grid.dat): the header counts against the deck's
    # (check_grid.f check_grid_header(); the early pass warns, the
    # metrics-time pass refuses) and the finiteness of the terrain zb
    # (grid_metrics.f metrics3()), each by its predicate and its message, so
    # a deleted refusal fails the citation gate.
    'check_grid.f': {
        'header_counts': ["'ERROR: grid.dat header carries no ',",
                          "'ERROR: grid.dat header states ',",
                          "'from this deck''s grid.inp, or state ',",
                          'else if( nint(values(i)) .ne. nint(val) ) then'],
    },
    'grid_metrics.f': {
        'zb_finite': ['call grid_finite( zb, Nxp1*Nyp1, kbad )',
                      "'ERROR: grid.dat: the lower '//",
                      "'boundary zb is not finite at node ('"],
    },
    # The params.out producer (issue #301).  The grammar test in
    # stages/validate pins the three CONSUMERS against a hand-written
    # fixture; this row is what binds that fixture to the writer, so a
    # producer-side reordering of the row's three fields, a change to the
    # tag tokens or a move of the routine fails the citation gate.
    'input_processing.f': {
        'write_params_out': ['subroutine write_params_out( iphase )',
                             "flag1 = 'DEFAULT'",
                             "flag2 = 'RESOLVED'",
                             "tags = adjustl( trim(flag1)//' '//flag2 )",
                             'write(i_unit,*) labels(i), vlive(i), tags',
                             "' BUILD_FFLAGS  ', trim(build_fflags)",
                             "call rename( 'params.out.tmp', 'params.out',"],
    },
    # The rhs dispatcher's cited region:
    # 'rhs3_energy_row' is the terrain energy row -- the enthalpy-flux
    # divergence on the density-weighted face mass flux, with the
    # gravitational work booked as the cell-local PARTNER of the weighted
    # mass row's potential-energy flux (issues #399, #411 and #414), which
    # both the patch driver and the reflux corrector reproduce.  The stage-1 statistics fold and the
    # dt selection moved into the shared stage of step_sequence.f (issue
    # #353) and are pinned there.
    'rhs_fluxes.f': {
        'rhs3_energy_row': ['r(i,j,k,4) = ( flux(i0,1,4) - flux(im,1,4) +',
                            'flux(k0,3,4) - flux(km,3,4)  )*vol_inv0 -',
                            'wb = vol_inv0*(',
                            '( wk0_n*u(i,j,k+1,3) + wk0_c*u(i,j,k  ,3) )'
                            '*nds3_k0 )'],
    },
    # The step-loop regions of the driver that the patch AMR engine mirrors
    # (issue #115).  warmx.f is one `program warmx` with no internal
    # routines, so each mirrored region is a named block rather than a
    # symbol; the AMR comments assert the POSITION of the region inside the
    # RK substep, which is exactly what the lineless idiom records.
    'warmx.f': {
        'final_frame': ['if( .not. wrote_field .and. i_write_vel_end '
                        '.eq. 1 .and.',
                        '.not. l_hzn ) then', 'nt = nt_done',
                        'call ckpt_write_frame( u )',
                        'i_pcg_warm .ge. 1 .and. l_root',
                        'i_ipot_precon .eq. 2', 'off the vel cadence'],
        'iono_hist': ['Ionosphere history columns: ALL ranks call',
                      'the NmF2 reduction is collective',
                      'call iono_hist( )'],
        'iono_step': ['Advance the optional ionosphere over the completed ',
                      'call prof_beg( pf_iono )',
                      'call iono_step( r_flat )'],
        # Head AND tail: the four head fragments alone all sit in the
        # loop's first eight lines, so any restructuring of the 640-line
        # mirrored body would leave this citation green (the existence
        # test is file-scoped).  The three tail fragments bracket the
        # region at its closing profile stop, its last-completed-step
        # store and its t_finish exit.
        'step_loop': ['do nt=nt_start+1, nt_last', 'call prof_beg( pf_step )',
                      'call step_base_step( r_flat, work )',
                      'call prof_end( pf_step )', 'nt_done = nt',
                      'if( time .ge. t_finish ) exit'],
        # The run-end census of the implicit-solver events, which
        # amr_driver.f mirrors because amr_main_loop finishes the run
        # itself; head at the first NOTE line, tail at the census calls
        # that close it (the citation was split across a comment line
        # break, and so unchecked, until issue #458's follow-up).
        'summary': ["' NOTE: imex Krylov single-' //",
                    'demotions to the Lie-split arrangement this run =',
                    'RKC fallbacks taken this run =',
                    'subdivided their interval this run =',
                    'call kzt_census( )', 'call zbb_census( )'],
        # The rules the skill tree cites by key or region name (issue #917);
        # each comment names the rules a block stands for.
        # the volume-frame cadence, counted from the leg start.
        'vel_cadence': ['mod(nt-nt_start,n_skip_v) .eq. 0',
                        'l_skip(time,dt, t_skip_v)'],
    },
    # The step library (issue #353): the stage bodies the base loop and
    # the patch forest share; the five blocks below were warmx.f blocks
    # before the library existed.
    'step_sequence.f': {
        'register_swap': ['rt => bs_rold', 'bs_rold => bs_rnew',
                          'bs_rnew => rt', 'ireg = 3 - ireg'],
        'state_update': ['dt_fac1 = dt*gamma(nrk)', 'dt_fac2 = dt*zeta( nrk)',
                         'if( i_dycore .eq. 0 ) then',
                         'dt_fac1*rn(i,j,k,n) +', 'dt_fac2*ro(i,j,k,n)'],
        'tau_open_relax': ['=== stage_sources ===',
                           'i_tau_open_neutral .eq. 1 ) then',
                           'call pmr_tau_open( rn )',
                           'call amr_tau_open_patch( sw_il(iw), rn )'],
        'wind_ramp': ['=== stage_wind ===',
                      'stage_ramp_live( ) .or.',
                      'call adjust_winds_4D( work )',
                      'call adjust_winds( )'],
        'iono_apply': ['=== iono_apply_window ===',
                       'subroutine iono_apply_window( r, iw )', 'Never',
                       'inside rhs: the acoustic and diffusion verify '
                       'identities'],
        # The stage-1 statistics fold and the step selection (the region
        # that was rhs_fluxes.f's before issue #353): the three world
        # reductions, the call of the one step-rate authority (the
        # advective/viscous rate combination, the IMEX core's
        # advective-only clause and the n_les=3 TKE rate live in
        # step_cfl_rate.f since issue #407) and the i_cfl=1 step (the
        # ion-drag cap it ends with is iono_dt_cap in
        # ionospheric_dynamics.f, which cites this block as its caller).
        'stage1_stats': ['=== stage_stats_dt ===',
                         'call prof_beg( pf_dtred )',
                         'call step_cfl_rate( max_g, cfl_adv, cfl_vis, '
                         'cfl_by_dt )',
                         'dt = cfl0/cfl_by_dt'],
    },
    # The box rules of grid_generation's Cartesian module that the grid stage
    # checkers mirror; the block names follow the module's section comments.
    'grid_cartesian.f': {
        'count_dispatch': ['call gcrt_dispatch( ax(k) )',
                           'call outline_n( p%a, p%lo, p%hi, p%d0, '
                           'p%d(1), p%trans(1),',
                           'call outline_s( p%a, p%n_zones, p%bndry, '
                           'p%d, p%k_d, p%i_sd,'],
        'count_or_stretch': ['if( ax(k)%f_sf .and. ax(k)%f_n ) then',
                             "'Error: You can only specify one of sf'//a//"],
        'dx0': ['xL_uniform = p%d0*float(p%n)',
                "call gkey_require( p%a//'_trans2' )",
                'xL_uniform-tol .gt. p%len',
                "'d'//p%a//'0 is too large'",
                'if( p%f_n ) p%d0 = p%len/float(p%n)',
                'else if( p%f_d0 .and. p%f_n ) then'],
        'five_zone': ['do k=2, min( 4, p%n_zones )',
                      'if( .not. p%f_d(k) ) then',
                      "print *, 'Error: you must specify d'//a//char_n//"],
        'multizone_count': ['ax(k)%f_n .and. .not.d0_layout( ax(k)%n_zones )',
                            "'ERROR: grid.inp: N'//a//' is stated on '//",
                            'ax(k)%f_d0 .and. .not.d0_layout( ax(k)%n_zones )',
                            "'core of three: omit d'//a//'0 and state the "
                            "spacings '//"],
        'sf_max': ["label(i)='sfx_max'   ; required(i)=F ; value(i)=1.02",
                   "label(i)='sfy_max'   ; required(i)=F ; value(i)=1.02",
                   "label(i)='sfz_max'   ; required(i)=F ; value(i)=1.02"],
        'stretch_trans': ['ax(k)%f_sf .and. .not.ax(k)%f_trans1',
                          "'error: you specified sf'//a//'_max but no '"],
        'stretch_type': ['ax(k)%f_trans1 .and. ax(k)%f_n',
                         "call gkey_require( 'i_type_'//ax(k)%a )"],
        'x_extent': ['ext_dif = abs( ext_in - ( p%hi - p%lo ) )',
                     "'  Supply exactly two of '//a//'0, '//"],
        'zone_count': ['ax(k)%trans(i) .eq. -9999.0',
                       'ax(k)%n_zones = i',
                       "' is stated without '//trim(gap)//' (the '//"],
        'zone_spacing': ['p%n_zones .eq. 1 .or. p%n_zones .eq. 3 .or.',
                         "'Error: you must specify d'//a//ext1a",
                         'p%f_d(i) .or. p%f_d(i+1)',
                         'if( .not.l_dir(i) ) then',
                         "'Error: you must specify i_sd'//a//ext1a"],
    },
    # The restart file extension formed from nt_restart and mult_restart.
    'init.f': {
        'restart_ext': ['call ckpt_ext( nt_restart, mult_restart, '
                        'restart_ext )'],
    },
    # The altitude window of the seeded noise.
    'initial_field.f': {
        'noise_window': ['width_inv = 1.0/z_noise_width'],
    },
    # The y-divisibility test of a pencil factorization on every zone.
    'set_pencil_dims.f': {
        'y_divide': ['divide = .true.', 'Ny_tmp = Ny/(2**(n-1))',
                     'int(Ny_tmp/n_py)*n_py .ne. Ny_tmp',
                     'if( .not. divide ) cycle'],
    },
    # The refusal of n_fit>1 on SRTM/NASADEM data without -f.
    'grid_topography.f': {
        'srtm_fit': ['abs(i_dat_type) .eq. 1 .and. n_fit .gt. 1 .and.',
                     '.not. force ) then', 'use -f to override.'],
    },
}


def normalized_tokens(tokens, n_ranges):
    """Token lists per cited range.  A flat list is shorthand for one range."""
    if tokens and isinstance(tokens[0], (list, tuple)):
        per = [list(t) for t in tokens]
    else:
        per = [list(tokens)]
    if len(per) == 1 and n_ranges > 1:
        per = per * n_ranges
    return per
