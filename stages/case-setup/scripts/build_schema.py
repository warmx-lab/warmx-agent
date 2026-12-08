#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_schema.py  --  (re)generate warmx_inp_schema.yaml from the WARM-X source.

The schema YAML is the committed single source of truth that the skill (and, in
Phase 2, the run-gate deck_check.py) consume.  This builder regenerates it so the
structural facts can never drift from the parser:

  * kind / array_size / default / base-required / fixed-on-restart
        -- parsed deterministically from set_labels.f          [C1, executed]
  * conditional required/demote/one-of logic and value constraints
        -- encoded from check_inputs.f with file:line citations [C1, read]
  * description / impact_class / tier / semantics provenance
        -- soft enrichment, read from _enrichment.json (drafted, then reviewed)
  * value labels of enumerated keys and the digit meaning of binary masks
        -- read from _enrichment.json, complete or refused (section 5)

Run from anywhere:  python3 build_schema.py [--check | --check-citations]
  (no args)  -> writes ../warmx_inp_schema.yaml
  --check    -> builds in memory and diffs against the committed file (exit 1 on drift);
                runs the rule tables' row-shape check and --check-citations first
  --check-citations
             -> re-reads the cited solver sources and verifies that every
                `<file>.f:<line>` citation in the skill tree still lands on
                the rule it stands for, per citation_rules.py (issues #221
                and #225), and that the lineless forms still resolve: a
                `<file>.f <name> block` names a live block, a `<file>.f
                <routine>()` names a routine the file declares, and a
                `<file>.f <param> range` names a live set_labels.f label.  It
                also enforces the citation POLICY of issues #233 and #309 --
                a numeric pin may appear ONLY under skill/, so the tracked
                tree outside it must carry none.  The citations are scrubbed
                out of the generated artifacts, so nothing else notices them
                going stale.  Needs no PyYAML.

Source is the only oracle; where docs disagree they are reported, not reconciled.
"""
import os, re, sys, json, io, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CASE_DIR = os.path.dirname(HERE)
# skill/ root -- the sweep root of the citation checker below -- and the
# checkout it sits in.
SKILL_DIR = os.path.dirname(os.path.dirname(CASE_DIR))
REPO_DIR = os.path.dirname(SKILL_DIR)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
_WARMX_SCRIPTS = os.path.join(SKILL_DIR, 'warmx', 'scripts')
if _WARMX_SCRIPTS not in sys.path:
    sys.path.insert(0, _WARMX_SCRIPTS)
import citation_rules                                   # noqa: E402
import src_tree                                         # noqa: E402

# WARM-X source tree: this checkout's own src/, with the WARMX_SRC override
# (src_tree.env_root()).  Derived rather than hard-coded so a clone anywhere
# resolves.  A source is found below it by its base name through the locator
# (src_tree.py), never by joining the root with a name.
SRC = src_tree.env_root()
# A tree the locator refuses (a base name held twice, no source at all):
# recorded at import and reported by main() before anything is built.
_SOURCE_ERROR = None


def _source_path(name):
    """The path of the solver source NAME under SRC.  Where the tree lacks it,
    or no source tree exists (a copy of skill/ alone), the join with the root
    is returned, so the readers fail on the absent file and check_citations()
    reports the tree unavailable, as before.  Where the locator refuses the
    tree (a base name held twice), the path returned names no file: a join
    with the root could name one of the two copies, and a reader would then
    parse it instead of failing."""
    global _SOURCE_ERROR
    if not os.path.isdir(SRC):
        return os.path.join(SRC, name)
    try:
        return src_tree.find(name, SRC) or os.path.join(SRC, name)
    except src_tree.SourceError as exc:
        _SOURCE_ERROR = exc
        return os.path.join(SRC, '<source tree refused>', name)


def _source_index():
    """{base name: path} of the solver tree at SRC, walked afresh at each call
    (SRC is read at call time, so a test may point it at a planted tree).  A
    base name held twice, or a root that holds no source, is a SourceError."""
    return src_tree.index(SRC, refresh=True)


SET_LABELS = _source_path('set_labels.f')
CHECK_INPUTS = _source_path('check_inputs.f')
OUTPUT_REGISTRY = _source_path('output_registry.f')
ENRICH = os.path.join(HERE, '_enrichment.json')
OUT = os.path.join(CASE_DIR, 'warmx_inp_schema.yaml')

try:
    import yaml
except ImportError:
    yaml = None

# ---------------------------------------------------------------------------
# Source-location scrubber. The skill's data artifacts must NOT carry WARM-X
# source coordinates (foo.f / foo.f:NNN / "line 143") -- they are version-brittle.
# The C1/C2 evidence tier is kept; only the locations are removed. The builder
# still parses set_labels.f / check_inputs.f live (by structure) to regenerate.
# ---------------------------------------------------------------------------
# a .f source token, optionally followed by a :line(s) suffix using -, or /
_DOT_F = re.compile(r'\([A-Za-z_][\w*]*\.f\b(?::\d+(?:[-,/]\d+)*)?\)'
                    r'|\b[A-Za-z_][\w*]*\.f\b(?::\d+(?:[-,/]\d+)*)?')
_EXT_LINE = re.compile(r'(\.[A-Za-z]{2,4})\b:\d+(?:[-,/]\d+)*')   # warmx.inp:21 -> warmx.inp
_LINE = re.compile(r'\blines?\s+\d+(?:\s*[-,]\s*\d+)*', re.I)
# a preposition left dangling once the routine name after it was removed
_PREP = re.compile(r'\b(?:in|by|at|from|via|see|per|of)\s*(?=[;,.)])', re.I)
_DROP_KEYS = {'src', 'evidence', 'source_line'}
# a lineless citation -- `<file>.f <routine>()`, `<file>.f <name> block(s)`,
# `<file>.f <param> range(s)` (issue #917).  As the whole of a parenthesis, or
# inside an evidence bracket ('[C1 ...]', '[C2 ...]'), it is a source location
# and goes whole, as a numeric pin does; in running prose only its file token
# goes (_DOT_F), so a routine read as a name keeps its name.
_NAMED_CITE = (r'\b[A-Za-z_][\w*]*\.f (?:[A-Za-z_]\w*\(\)'
               r'|[A-Za-z_][\w=<>!.-]* blocks?\b|[A-Za-z_]\w* ranges?\b)')
_PAREN_CITE = re.compile(r'\s*\(\s*' + _NAMED_CITE + r'\s*\)')
_EVIDENCE = re.compile(r'\[(C1|C2)\b([^]]*)\]')


def _strip_src(s):
    if not isinstance(s, str):
        return s
    s = _PAREN_CITE.sub('', s)
    s = _EVIDENCE.sub(lambda m: '[%s%s]' % (
        m.group(1), re.sub(_NAMED_CITE, '', m.group(2))), s)
    s = _DOT_F.sub('', s)
    s = _EXT_LINE.sub(r'\1', s)
    s = _LINE.sub('', s)
    s = re.sub(r'\s+/\d+(?:/\d+)*', '', s)              # stray /164/251 line suffix
    s = _PREP.sub('', s)                                # "header in;" -> "header;"
    # The scrubber removes the *.f tokens first, so a multi-component
    # citation ('[C1 check_inputs.f i_pencil_ion block; set_pencil_dims.f]')
    # is left with a dangling separator before the close.  Trim any run of
    # separators and space inside the bracket, not only a bare one:
    # '[C1 ]', '[C1 , ]' and '[C1 <text>; ]' all close as written.
    s = re.sub(r'\[(C1|C2)[\s;,]+', r'[\1 ', s)     # '[C1 ; issue #186]'
    s = re.sub(r'\[(C1|C2)([^]]*?)[\s;,]*\]', r'[\1\2]', s)
    s = re.sub(r'\(\s*[;,]*\s*\)', '', s)               # empty ()
    s = re.sub(r'\s{2,}', ' ', s)
    s = re.sub(r'\s+([;,.)])', r'\1', s)
    s = re.sub(r'([;,]){2,}', r'\1', s)                 # ",," / ";;"
    return s.strip()


def scrub(obj):
    """Recursively drop source-location keys and strip locations from strings."""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items() if k not in _DROP_KEYS}
    if isinstance(obj, list):
        return [scrub(x) for x in obj]
    return _strip_src(obj)

# ===========================================================================
# 1. Deterministic parse of set_labels.f  (the structural source of truth)
# ===========================================================================
def _join_entries(lines):
    """Yield (1-based line number, logical entry text) for set_labels.f.

    Issue #236 closes the issue #213 trap this parse documented as
    undetectable.  The discriminator the earlier attempt missed is not a
    fix/req/val token -- those legitimately vary per entry -- but the
    ``i = i + N`` ADVANCE: every entry must advance the table cursor
    exactly once, so a ``lab(i)=`` line carrying no advance is by
    construction unfinished and its fix/req/val tokens may still be
    coming.  Joining forward to the advance therefore parses both known
    shapes correctly: the benign one that continues only the advance
    (``ipot_tol``) is unchanged, because its tokens were already on the
    label line, and the defective one that continues ``val(i)=`` is now
    read instead of being silently recorded as default NONE.

    Non-entry lines pass through untouched so the block markers and the
    ``n_inputs`` terminator keep their own line semantics.
    """
    out = []
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]
        if re.search(r"lab\(i\)\s*=\s*'", ln) and \
           not re.search(r"i\s*=\s*i\s*\+\s*\d+", ln):
            joined = ln
            j = i + 1
            consumed = i          # last line folded into this entry
            # bounded lookahead: an entry is at most a label line plus a
            # couple of continuations, and stopping at the next label
            # keeps a genuinely advance-less entry from swallowing it.
            while j < n and j - i <= 3:
                if re.search(r"lab\(i\)\s*=\s*'", lines[j]):
                    break                      # next entry: do NOT consume it
                joined += ' ' + lines[j]
                consumed = j
                if re.search(r"i\s*=\s*i\s*\+\s*\d+", lines[j]):
                    break
                j += 1
            out.append((i + 1, joined))
            i = consumed + 1
            continue
        out.append((i + 1, ln))
        i += 1
    return out


def parse_set_labels(path=SET_LABELS):
    rows = []
    block = None
    for idx, ln in _join_entries(open(path).read().splitlines()):
        if 'List reals first' in ln and block is None:
            block = 'real'; continue
        if 'Integers below this line' in ln and block == 'real':
            block = 'integer'; continue
        if 'n_inputs = i-1' in ln:
            break
        m = re.search(r"lab\(i\)\s*=\s*'([^']+)'", ln)
        if not m or block is None:
            continue
        name_raw = m.group(1)
        adv = re.search(r"i\s*=\s*i\s*\+\s*(\d+)", ln)
        n = int(adv.group(1)) if adv else 1
        req = 'req(i)=F' not in ln          # required unless explicitly downgraded
        fix = 'fix(i)=F' not in ln
        # drv(i)=T: a derived header row (param_reader.f lab_drv), formed by
        # the program at every setup and carried by the checkpoint header; a
        # deck may not state it, so it is no deck key of the schema
        drv = 'drv(i)=T' in ln
        # (issue #213 / #236): this parse is ENTRY-based, not line-based
        # -- _join_entries above folds a lab(i)= line onto its
        # continuations up to the i=i+N advance, so an entry whose
        # fix/req/val tokens continue onto the next source line is read
        # correctly instead of being silently recorded as default NONE.
        # The earlier guard attempt failed because it looked for a
        # discriminating fix/req/val token and the file carries several
        # legitimate shapes ('vis' has no val(i)=, 'z0' no fix(i)=);
        # the advance is the invariant that actually discriminates.
        # Keeping label and tokens on ONE column-72-safe line is still
        # the house style -- this is a safety net, not a licence.
        vm = re.search(r"val\(i\)\s*=\s*([^\s;]+)", ln)
        val = vm.group(1) if vm else 'NONE'
        if val == 'huge':
            val = '1.0e+20'
        # The solver's label field is character(18) (set_labels.f,
        # globals.f, param_reader.f).  A longer label is silently
        # TRUNCATED on assignment, so a deck spelling the full name never
        # matches it: a stepping program refuses the deck line as a key that
        # names no parameter, with the build and every generated artifact
        # carrying the unusable long name.  It is only detectable here,
        # where the source literal is still intact (issue #213).
        if len(name_raw) > 18:
            raise SystemExit(
                "set_labels.f:%d: label '%s' is %d characters; the solver "
                "label field is character(18), so this name is truncated "
                "and no deck can set it.  Rename it to 18 characters or "
                "fewer." % (idx, name_raw, len(name_raw)))
        base = re.sub(r'\(\d+\)', '', name_raw)
        rows.append(dict(name=base, kind='integer' if block == 'integer' else 'real',
                         array_size=n, default=val, base_required=req,
                         fixed_on_restart=fix, derived=drv, source_line=idx))
    return rows

# ===========================================================================
# 1b. Deterministic parse of output_registry.f (the output-field identity
#     table: every field code any writer can emit, with name/units/kind/
#     availability/deviation semantics).  The of_def lines carry a rigid
#     one-call-per-line format by contract (see the module header).
# ===========================================================================
_OF_KIND = {'ST': 'state', 'PT': 'pointwise', 'GR': 'gradient'}
_OF_AVAIL = {'NEU': 'neutral', 'ION': 'ionosphere', 'LES': 'les',
             'MET': 'mesh_metadata'}
_OF_DEV = {'DV0': 'none', 'DV1': 'prime', 'DV2': 'prime_and_bar'}

def parse_output_registry(path=OUTPUT_REGISTRY):
    # The table uses the compact aliases (OF_ST/OF_PT/OF_GR, OF_NEU/...,
    # OF_DV0/1/2) so every of_def call fits fixed-form column 72.
    pat = re.compile(
        r"call\s+of_def\(\s*(\d+)\s*,\s*'([^']+)'\s*,\s*'([^']+)'\s*,"
        r"\s*OF_(ST|PT|GR)\s*,\s*(\d+)\s*,\s*OF_(NEU|ION|LES|MET)"
        r"\s*,\s*OF_(DV0|DV1|DV2)\s*\)",
        re.IGNORECASE)
    fields = []
    for idx, ln in enumerate(open(path).read().splitlines(), 1):
        m = pat.search(ln)
        if not m:
            continue
        fields.append(dict(
            code=int(m.group(1)), name=m.group(2).strip(),
            units=m.group(3).strip(),
            kind=_OF_KIND[m.group(4).upper()],
            u_index=int(m.group(5)),
            availability=_OF_AVAIL[m.group(6).upper()],
            deviation=_OF_DEV[m.group(7).upper()],
            source_line=idx))
    if not fields:
        raise SystemExit('parse_output_registry: no of_def lines found in %s' % path)
    return fields

def field_registry_json_text():
    fields = [dict(f) for f in parse_output_registry()]
    for f in fields:
        f.pop('source_line', None)
    doc = {
        '_generated': 'by stages/case-setup/scripts/build_schema.py from '
                      'output_registry.f -- do not hand-edit; regenerate '
                      'with build_schema.py',
        '_semantics': {
            'kind': 'state = copied from the state arrays; pointwise = derived '
                    'algebraically (recomputable in post from stored state); '
                    'gradient = needs the full in-solver stencil (unrecoverable '
                    'from a stored slice)',
            'deviation': "prime = label gains ' when a deviation mode is active; "
                         "prime_and_bar = additionally scaled by its background "
                         "when |i_scale| = 1",
        },
        'fields': fields,
    }
    return json.dumps(doc, indent=1)

# ===========================================================================
# 2. Conditional required-logic, encoded from check_inputs.f  [C1, cited]
#    (Auto-extraction in /tmp/derive.py covered the promote/demote set; the
#     gravity-wave consistency rules (check_inputs.f gravity_wave block) are
#     hand-encoded below, and the guards for the time-series groups are
#     hand-corrected.
#     Every citation below -- into check_inputs.f and into every other solver
#     file this builder cites -- is lineless and checked by
#     `build_schema.py --check-citations`, a named block against its
#     fragments in scripts/citation_rules.py; issues #221, #225 and #917.)
# ===========================================================================

# Gravity-wave trigger: the solver runs its GW input-consistency block
# (check_inputs.f gravity_wave block) at the wave source, i_wave_source 1.
# Kept as ONE constant so all GW group rules cite the same gate; the late
# lambda refusals below are scoped by the same predicate.
GW_IC_WHEN = 'i_wave_source == 1'

# The georeference keys a georeferenced grid.dat header SUPPLIES to the run
# (issue #314).  check_grid.f grid_hdr_adopt() is an early pass input() runs on
# the root rank right after the deck is parsed and BEFORE check_inputs: it
# compares every field the deck states, refusing a disagreement, and adopts
# every real-section field the deck OMITS into values()/found(), so a presence
# promotion below is satisfied by the mesh as well as by the deck.  The set is
# exactly the header's own real fields: omega_earth is not in the record and is
# never adopted, and R_earth exists on a GENERATION-2 record only (written by
# grid_generation for an elevation data set, i_grid 2 and i_topo 1).  The
# generation-1 header of every other mesh (the n_fit = 0 discriminator: a
# Cartesian or a Gaussian mesh) carries placeholder zeros and adopts nothing,
# so such a mesh never supplies these keys.
GRID_HEADER_ADOPTABLE = ['rot_coords', 'lon_ref', 'lat_ref', 'x_ref', 'y_ref',
                         'R_earth']

# What a catalog row says about a promoted key the mesh can supply.  No source
# citation: the schema scrubber strips *.f tokens, and the provenance for this
# escape is the GRID_HEADER_ADOPTABLE comment above.
GRID_HEADER_ESCAPE = (
    'or supplied by the mesh: a georeferenced grid.dat header -- generation 2 '
    'for R_earth -- is adopted into the parsed values before the checks run, '
    'so a deck whose mesh carries the georeference may omit the key; confirm '
    'the value in force in params.out')

REQUIRED_LOGIC = {
    # Unconditional: req=.true. in set_labels.
    'unconditional_required': [
        'z0', 'Pr', 'Nx', 'Ny', 'Nz', 'i_grid',
        'iubc_x1', 'iubc_x2', 'iubc_y1', 'iubc_y2', 'iubc_z1', 'iubc_z2',
        'itbc_x1', 'itbc_x2', 'itbc_y1', 'itbc_y2', 'itbc_z1', 'itbc_z2',
    ],
    # Optional in set_labels but PROMOTED to required under a condition.
    # required_if(label) => run halts (ierr=6) if the label is absent and the
    # condition holds.  All cited to check_inputs.f.
    'promote': [
        {'labels': ['dt0'], 'when': 'i_cfl == 0', 'src': 'check_inputs.f dt0 block'},
        {'labels': ['t_force'], 'when': 'i_damp_wind == 1', 'src': 'check_inputs.f t_force block'},
        # the wave source: the amplitude's zero default would form the background
        # at rest; a stated 0 is admitted (a deliberate null wave)
        {'labels': ['amplitude'], 'when': GW_IC_WHEN, 'src': 'check_inputs.f gravity_wave block'},
        {'labels': ['nt_restart'], 'when': 'i_restart >= 1', 'src': 'check_inputs.f nt_restart block'},
        {'labels': ['w_spongex1', 't_spongex1'], 'when': 'i_sponge x1-bit set', 'src': 'check_inputs.f i_sponge block'},
        {'labels': ['w_spongex2', 't_spongex2'], 'when': 'i_sponge x2-bit set', 'src': 'check_inputs.f i_sponge block'},
        {'labels': ['w_spongey1', 't_spongey1'], 'when': 'i_sponge y1-bit set', 'src': 'check_inputs.f i_sponge block'},
        {'labels': ['w_spongey2', 't_spongey2'], 'when': 'i_sponge y2-bit set', 'src': 'check_inputs.f i_sponge block'},
        {'labels': ['w_spongez1', 't_spongez1'], 'when': 'i_sponge z1-bit set', 'src': 'check_inputs.f i_sponge block'},
        {'labels': ['w_spongez2', 't_spongez2'], 'when': 'i_sponge z2-bit set', 'src': 'check_inputs.f i_sponge block'},
        # ion lateral sponge (lateral-BC campaign): each selected i_iono_sponge
        # bit requires its ion sponge width/timescale, and an open ion
        # direction requires the ion sponge on BOTH of its faces.
        {'labels': ['w_iono_spx1', 't_iono_spx1'], 'when': 'i_iono_sponge x1-bit set', 'src': 'check_inputs.f i_iono_sponge block'},
        {'labels': ['w_iono_spx2', 't_iono_spx2'], 'when': 'i_iono_sponge x2-bit set', 'src': 'check_inputs.f i_iono_sponge block'},
        {'labels': ['w_iono_spy1', 't_iono_spy1'], 'when': 'i_iono_sponge y1-bit set', 'src': 'check_inputs.f i_iono_sponge block'},
        {'labels': ['w_iono_spy2', 't_iono_spy2'], 'when': 'i_iono_sponge y2-bit set', 'src': 'check_inputs.f i_iono_sponge block'},
        {'labels': ['i_iono_sponge'], 'when': 'i_iono_bc_x == 1 (open x needs the ion sponge on both x faces: i_iono_sponge = 11??)', 'src': 'check_inputs.f i_iono_sponge block'},
        {'labels': ['i_iono_sponge'], 'when': 'i_iono_bc_y == 1 (open y needs the ion sponge on both y faces: i_iono_sponge = ??11)', 'src': 'check_inputs.f i_iono_sponge block'},
        # 2026-07 debt campaign: two-way hard-refuses the source default of
        # the floor lock, so gen_deck must treat it as required
        # (author_default 1).
        {'labels': ['i_iono_floor_lock'],
         'when': 'i_ionosphere == 2 (two-way refuses the source default)',
         'src': 'check_inputs.f i_iono_floor_lock block'},
        # issue #93 review note: the averaging-box bounds carry a dynamic
        # whole-domain default in input_processing (unset *_end -> Nx+1/
        # Ny+1/Nz+1), so they are NOT promoted for n_les==2 generally;
        # only i_dm_avg==12 promotes them (its box-filter half-widths
        # have no dynamic default).  i_dm_avg==13 is REFUSED
        # (unimplemented), so its historical promotion row is gone.
        {'labels': ['i_dm_avg'], 'when': 'n_les == 2', 'src': 'check_inputs.f i_dm_avg block'},
        # issue #408: the background eddy-diffusivity layer is case
        # description, so its peak and its two heights are required
        # whenever the profile is selected (their zero defaults are
        # never applied); w_kbg and pr_kbg keep their defaults.
        {'labels': ['kbg_max', 'z1_kbg', 'z2_kbg'], 'when': 'i_kbg == 1',
         'src': 'check_inputs.f i_kbg block'},
        {'labels': ['idm_beg', 'idm_end', 'jdm_beg', 'jdm_end', 'kdm_beg', 'kdm_end',
                    'n_dm_avg_x2', 'n_dm_avg_y2'],
         'when': 'n_les == 2 and i_dm_avg == 12', 'src': 'check_inputs.f i_dm_avg block'},
        # issue #318: an armed altitude window needs its width stated.  The
        # refusal lives at the END of check_inputs (below the generic
        # missing-required loops), so the solver tests found() and sets ierr
        # instead of promoting -- the offline effect is the same promotion.
        {'labels': ['z_noise_width'], 'when': 'z_noise_cent > 0',
         'src': 'check_inputs.f value_refusals block'},
        # or_supplied_by names the qualifier the offline validator honours:
        # every label of the row that is also in GRID_HEADER_ADOPTABLE may
        # reach check_inputs from the mesh instead of from the deck.
        # omega_earth is deliberately NOT adoptable, so it stays a hard
        # requirement here whatever the mesh carries.
        {'labels': ['R_earth', 'omega_earth', 'lat_ref', 'x_ref', 'y_ref'],
         'when': 'i_coriolis != 0', 'or_supplied_by': 'grid_header',
         'src': 'check_inputs.f i_coriolis block'},
        # M-E #95: the per-column zenith angle anchors the whole georeference,
        # so the defaults (lat_ref 40 / lon_ref 0) must become explicit choices.
        {'labels': ['lat_ref', 'lon_ref', 'x_ref', 'y_ref'],
         'when': 'i_iono_sza == 1 and i_ionosphere >= 1',
         'or_supplied_by': 'grid_header',
         'src': 'check_inputs.f i_iono_sza block'},
        # per-probe time series (n_ts = number of active probes)
        {'labels': ['i_dir_ts', 'pos_ts'], 'when': 'per active time-series probe', 'src': 'check_inputs.f i_dir_ts block'},
        {'labels': ['i_beg_ts', 'i_end_ts'], 'when': 'per probe with i_dir_ts != 1', 'src': 'check_inputs.f i_dir_ts block'},
        {'labels': ['j_beg_ts', 'j_end_ts'], 'when': 'per probe with i_dir_ts != 2', 'src': 'check_inputs.f i_dir_ts block'},
        {'labels': ['k_beg_ts', 'k_end_ts'], 'when': 'per probe with i_dir_ts != 3', 'src': 'check_inputs.f i_dir_ts block'},
    ],
    # Published so validate_deck stays schema-driven: the labels an
    # 'or_supplied_by': 'grid_header' row may have satisfied by the mesh.
    'grid_header_adoptable': GRID_HEADER_ADOPTABLE,
    'at_least_one_of': [
        {'group': ['n_steps', 't_finish'], 'src': 'check_inputs.f n_steps block',
         'note': 'at least one must be present (ierr=6 / STOP)'},
        # the wave source: a horizontal scale (ierr=9 halt); the validator
        # prints the solver's refusal as the group's message, the one
        # statement of the rule
        {'group': ['lambda_x', 'lambda_y'], 'when': GW_IC_WHEN, 'src': 'check_inputs.f gravity_wave block',
         'note': 'wave source: lambda_x or lambda_y required (ierr=9)',
         'message': 'ERROR: Either lambda_x or lambda_y is a required input for a GW problem'},
    ],
    'exactly_one_of': [
        # the wave source: the vertical scale is stated by omega or by
        # lambda_z, the other derived from the dispersion relation at the
        # reference height (ierr=9 halt); the validator prints the
        # solver's refusal as the group's message, the one statement of
        # the rule
        {'group': ['omega', 'lambda_z'], 'when': GW_IC_WHEN,
         'src': 'check_inputs.f gravity_wave block',
         'note': 'wave source: exactly one of omega and lambda_z; the other is derived (ierr=9)',
         'message': 'ERROR: the wave source (i_wave_source 1) states exactly one of omega '
                    'and lambda_z; the other is derived from the dispersion relation at '
                    'the reference height'},
    ],
    'mutually_exclusive': [
        {'group': ['n_skip_h', 't_skip_h'], 'src': 'check_inputs.f n_skip_h block'},
        {'group': ['n_skip_s', 't_skip_s'], 'src': 'check_inputs.f n_skip_s block'},
        {'group': ['n_skip_b', 't_skip_b'], 'src': 'check_inputs.f n_skip_b block'},
        {'group': ['n_skip_v', 't_skip_v'], 'src': 'check_inputs.f n_skip_v block'},
        {'group': ['n_skip_t', 't_skip_t'], 'src': 'check_inputs.f (issue #192)'},
        {'group': ['n_skip_slc', 't_skip_slc'], 'src': 'check_inputs.f slice block'},
        # issue #96: dip/decl derive b_unit_x/y/z at input processing -> not both forms
        {'group': ['b_dip', 'b_unit_x'], 'when': 'i_ionosphere >= 1', 'src': 'check_inputs.f b_unit block',
         'note': 'give the field EITHER as b_dip/b_decl (degrees, derived) OR as raw b_unit_x/y/z '
                 'components; any angle with any component is refused (checked under i_ionosphere>=1)'},
        {'group': ['b_dip', 'b_unit_y'], 'when': 'i_ionosphere >= 1', 'src': 'check_inputs.f b_unit block'},
        {'group': ['b_dip', 'b_unit_z'], 'when': 'i_ionosphere >= 1', 'src': 'check_inputs.f b_unit block'},
        {'group': ['b_decl', 'b_unit_x'], 'when': 'i_ionosphere >= 1', 'src': 'check_inputs.f b_unit block'},
        {'group': ['b_decl', 'b_unit_y'], 'when': 'i_ionosphere >= 1', 'src': 'check_inputs.f b_unit block'},
        {'group': ['b_decl', 'b_unit_z'], 'when': 'i_ionosphere >= 1', 'src': 'check_inputs.f b_unit block'},
    ],
}

# ===========================================================================
# 3. Per-label value constraints, encoded from check_inputs.f  [C1, cited]
#    keyed by base label; each entry is a list of constraint strings.
# ===========================================================================
# ===========================================================================
# Audience tiers.  Every label declares one in _enrichment.json; build()
# refuses a missing or unknown value, so the vocabulary here is the whole
# vocabulary.  The tier says WHO sets the key, not what it does: it drives the
# catalog ordering, the template's per-family sections and the validator's
# informational note, and nothing in the solver reads it.
# ===========================================================================
AUDIENCE_LEGEND = {
    'user': 'Expresses the case: geometry, physics selection, forcing, scenario, dates, run '
            'control, output selection, and the intent switches of the optional subsystems -- '
            'the keys a scientist or operator sets.',
    'expert': 'A numerical, solver, stability or cadence control with a defensible default '
              'that a normal user does not touch; tuned per class by experts and by the '
              'certified postures.',
    'internal': 'An implementation choice, a calibrated coefficient, a decomposition detail, a '
                'reproducibility or profiling instrument, or restart-assembly mechanics; '
                'present in a deck only as an explicit override, never elicited, and never '
                'authored by the generator unless the case spec names it.',
}
AUDIENCE_TIERS = frozenset(AUDIENCE_LEGEND)

CONSTRAINTS = {
    'i_spline': ['[C1 check_inputs.f i_spline range] must be 1 (linear) or 3 (natural cubic spline), the two '
                 'interpolation kinds every reader of a background file implements'],
    'i_decomp': ['[C1 check_inputs.f i_decomp block] must be 1 (slabs) or 2 (pencils); auto-reverts to 1 for Ny==1 and for the patch forest (i_amr >= 1), whose stated n_pencil_y at Ny>1 is its y block count under i_decomp 1 (issue #640), and for non-pencil binaries'],
    # The two presence switches of the grid-scale filters (issue #903) and the
    # one constant the cleanse inherits.  The advisories are the deck check's
    # WARNINGs at i_scrub 0, which state where the record measured the
    # stratified-column 2-delta-z mode growing without the scrub.
    'i_cleanse': ['[C1 check_inputs.f i_cleanse range] 0 (off) or 1 (armed, the default); states no strength: '
                  'the cleanse acts every step at the rate chi*C_a*|u_d|/dx_d per direction, C_a = 4/3, '
                  'in the linear time form (n = ceil(max x) sweeps of per-cell weight x/n, at most 64 per step)'],
    'i_scrub': ['[C1 check_inputs.f i_scrub range] 0 (off) or 1 (armed, the default); states no strength: '
                'the full-field 2-delta-z scrub acts every step on a deck whose z mesh has more than one point, '
                'at the rate C_s*(|w| + c)/dz, C_s = 32/35, in the linear time form, on every core, grid '
                'class, zoned deck and patch forest',
                '[C1 check_inputs.f i_scrub block] advisory at i_scrub 0 on a noise-seeded Cartesian-4D deck '
                '(i_grid 1, a lattice, Nz > 1, flct_u or flct_t /= 0): the seed excites the stratified-column '
                '2-delta-z amplifier (issue #104)'],
    'osc_max': ['[C1 check_inputs.f osc_max range] must lie in (0, 1], whatever i_cleanse states: the cleanse '
                'detector saturates at the 2-delta strength osc_max, chi = min(s/osc_max, 1), and the passes '
                'form 1/osc_max'],
    'po': ['[C1 check_inputs.f po range] must be > 0 (the reference pressure at z0, the deck\'s one anchor of the background column; its reciprocal is formed; not used on a lattice, whose reference pressure is the file\'s p at z0 at the reference point)'],
    'i_seam_budget': ['[C1 check_inputs.f i_seam_budget block] zoned-interface flux-budget instrument (issue #202, the seam columns of history.out; capture completed across every stepping path by issue #246).  Diagnostic only: the solution is byte-identical at every value.  0 (default) allocates nothing of its own registers and registers no columns -- it does NOT decide whether the shared z-face flux capture runs, because since issue #443 the single-valued hyperbolic flux carry owns that capture and arms it on every rank of a zoned deck that owns an interface face (the carry needs it on the stepping path), so this key makes the instrument a CONSUMER of it; 1 reports the per-component, per-interface seam flux disagreement (instantaneous and RK-weighted time integral, with its normalization) beside the issue #203 neutral-budget operator columns and domain integrals of the same table, which are booked unconditionally and so cost nothing extra; 2 additionally books the cleanse and the full-field 2-delta-z scrub as the extensive state change across each operator.  Refused with i_amr=1 (it reads the same capture the patch reflux owns; zoned decks and patch AMR are mutually exclusive anyway).  Advisory with no k_interface planes (the seam columns stay zero).  The seam columns are complete on every stepping path: the super-time-stepped diffusion pass -- the terminal RKC rung of the out-of-loop implicit diffusion solve, each sub-interval of a subdivided pass bracketed separately -- books its own z-face flux, and the implicit increment interface coupling is conservative by construction'],
    'i_iono_lya': ['[C1 check_inputs.f i_iono_lya range] must be 0 (off -- bit-identical to the historical solver) or 1 (on: the nighttime geocoronal/scattered arm and the daytime direct-flux arm together), selecting NO photoionization by the Lyman-alpha line (issue #240)',
                   '[C1 check_inputs.f i_iono_lya block] advisory when 1 with i_iono_euv_night = 0: the ported night-line machinery the night arm rides is off, so only the daytime arm produces',
                   '[C1 check_inputs.f i_iono_lya block] advisory when 1 with q_iono_night >= 1e4: the explicit night channel is of order 1e3-5e3 m^-3 s^-1 at 80-115 km with the built-in NO model, so the max-form floor still dominates at night'],
    'f_iono_qcr': ['[C1 check_inputs.f f_iono_qcr range] must be >= 0; 0 (default) = off and bit-identical, 1 = the Heaps (1978) nominal galactic cosmic-ray rate at the deck geomagnetic latitude and solar activity (issue #240)'],
    'i_iono_metal': ['[C1 check_inputs.f i_iono_metal range] must be 0 (default, the historical seven-species set, bit-identical by construction) or 1 (the M+ metal-ion extension, issue #253: the Fe+-class 56 amu species at slot 7 with the electrons moved to slot 8, nisp = 8)',
                     '[C1 check_inputs.f i_iono_metal block] =1 is refused under i_amr >= 1: the forest-resident ion plasma carries the seven-species set',
                     '[C1 check_inputs.f i_iono_metal block] advisory: q_iono_met/xn_iono_met have no effect while i_iono_metal = 0'],
    'q_iono_met': ['[C1 check_inputs.f q_iono_met range] must be >= 0 (peak meteoric ionization rate of the Gaussian ablation layer, m^-3 s^-1); consumed only at i_iono_metal = 1 (issue #253)'],
    'h_iono_met': ['[C1 check_inputs.f h_iono_met range] must be > 0 (Gaussian standard-deviation width of the meteoric ablation and neutral-metal layers, m); consumed only at i_iono_metal = 1 (issue #253)'],
    'xn_iono_met': ['[C1 check_inputs.f xn_iono_met range] must be >= 0 (peak neutral-metal layer density feeding the NO+/O2+ + M -> M+ charge-transfer channel, m^-3); consumed only at i_iono_metal = 1 (issue #253)'],
    'i_iono_wprof': ['[C1 check_inputs.f i_iono_wprof range] must be 0 (default, writes nothing and is bit-identical) or 1 (per-altitude feedback-budget profile sidecar iono_wprof.out at the history cadence; issue #242)',
                     '[C1 check_inputs.f i_iono_wprof block] =1 requires i_ipot_det_sum=1: the z-resolved (W, Q, S, D) profile exists only on the deterministic feedback fold',
                     '[C1 check_inputs.f i_iono_wprof block] advisory: it books nothing at i_ionosphere <= 1, where no two-way feedback is computed, and the sidecar is not written'],
    'n_les': ['[C1 check_inputs.f n_les block] n_les==1 = the Smagorinsky-Lilly closure (issue #380), whose three magnitudes c_smag/ri_smag/pr_smag are range-checked when it is selected; n_les==2 = dynamic model and promotes i_dm_avg to required (the averaging-box bounds keep their dynamic whole-domain defaults from input_processing; only i_dm_avg=12 promotes them); n_les==3 = the prognostic turbulent-kinetic-energy closure (issue #407): the subgrid energy e rides as the last state component rho*e, C_k is derived from c_smag (its magnitude authority), the Miles-Howard gate of ri_smag acts on its seed (seed_tke*H*e_L at the last RK stage) and pr_smag is its Pr_t, so the same three magnitudes are range-checked as at n_les=1, beside its four shape keys ce0_tke/ce1_tke/cl_tke/seed_tke; it requires n_skip_model=1 and is refused on the full-grid flux path (i_full=1), with the forced bottom iubc_z1=11, with periodic z (iubc_z1 or iubc_z2 = 5) and under i_amr=1. {0,1,2,3} is the accepted set: any other value is refused at the deck check, since it would raise the model flag in update_vis, skip the molecular block and call no closure, leaving vt/kt unwritten'],
    'i_dm_avg': ['[C1 check_inputs.f i_dm_avg blocks] implemented modes {0,1,2,3,12}; 13 (local volume) is refused as unimplemented and any other value is range-refused (issue #93)'],
    'c_smag': ['[C1 check_inputs.f c_smag range] must be > 0 when n_les=1 or 3: at n_les=1 the Smagorinsky constant of nu_t = (c_smag*Delta)^2*sqrt(max(|S|^2 - N^2/pr_smag, 0))*H(Ri_g/ri_smag), a strictly positive factor whose default 0.2 IS the certified magnitude (issue #380); at n_les=3 the magnitude authority of the prognostic closure, whose C_k = (c_smag^4 (ce0_tke + ce1_tke))^(1/3) is derived from it so that the closure\'s l = Delta equilibrium reproduces the n_les=1 magnitude (issue #407)'],
    'ri_smag': ['[C1 check_inputs.f ri_smag range] must be > 0 when n_les=1 or 3 (refused as the Miles-Howard threshold at which the gate closes): the gradient Richardson number Ri_g = N^2/((du/dz)^2 + (dv/dz)^2) of the TOTAL flow at which the gate H(Ri_g/ri_smag) of the n_les=1 closure closes -- a cosine ramp from 1 at N^2 <= 0 to 0 at Ri_g = ri_smag -- so the closure engages only where the total flow meets the generation criterion of a stratified shear flow, N^2 < 0 or Ri_g < ri_smag; the default is the Miles-Howard threshold 0.25 (issue #405).  The gate decides WHERE the closure engages and pr_smag decides HOW MUCH; the turbulence of marginal background layers (Ri_g between 1/4 and Pr_t) belongs to the background eddy-diffusivity profile (i_kbg, issue #408).  At n_les=3 the same gate multiplies the prognostic closure\'s SEED (seed_tke*H(Ri_g/ri_smag)*e_L at the last RK stage), never its production, whose length scale carries its own generation threshold Ri_S* = 0.240 at pr_smag 1 (issue #407)'],
    'pr_smag': ['[C1 check_inputs.f pr_smag range] must be > 0 when n_les=1 or 3: the turbulent Prandtl number of the Lilly magnitude sqrt(max(|S|^2 - N^2/pr_smag, 0)), whose own zero at Ri = Pr_t is the maintenance condition of existing turbulence, and of the eddy conductivity kt = rho*nu_t*cp/pr_smag (issues #380, #405); no role in the gate; at n_les=3 the Pr_t of the prognostic closure -- the buoyancy term -nu_t*N^2/pr_smag of the e budget, its local equilibrium e_L and its eddy conductivity -- which places the closure\'s own generation threshold Ri_S* at 0.240 at pr_smag 1 (issue #407)'],
    'ce0_tke': ['[C1 check_inputs.f ce0_tke range] must be > 0 when n_les=3: the constant part of Deardorff\'s dissipation coefficient C_e = ce0_tke + ce1_tke*l/Delta of the prognostic turbulent-kinetic-energy closure (issue #407), which with cl_tke sets the closure\'s own generation threshold Ri_S* = C_k c_l/(C_k c_l/Pr_t + ce0_tke/c_l) = 0.240 at pr_smag 1; the sum ce0_tke + ce1_tke enters the derived C_k = (c_smag^4 (ce0_tke + ce1_tke))^(1/3); the default 0.19 IS the certified constant'],
    'ce1_tke': ['[C1 check_inputs.f ce1_tke range] must be >= 0 when n_les=3: the l/Delta part of C_e = ce0_tke + ce1_tke*l/Delta (issue #407), the dependence that places the generation threshold Ri_S* inside the Miles-Howard 1/4 (a constant C_e puts it at 0.06 to 0.08); the default 0.51 IS the certified constant'],
    'cl_tke': ['[C1 check_inputs.f cl_tke range] must be > 0 when n_les=3: the stable length-scale constant of l = min(Delta, cl_tke*sqrt(e)/N) (issue #407), a divisor of the stable-branch dissipation rate C_e*N/cl_tke; the default 0.76 IS the certified constant'],
    'seed_tke': ['[C1 check_inputs.f seed_tke range] must be >= 0 when n_les=3: the fraction of the local equilibrium e_L to which a gate-open cell is raised at the last RK stage of every step, e >= seed_tke*H(Ri_g/ri_smag)*e_L, debited from the energy row (issue #407); the default 0.01 IS the certified value',
                 '[C1 check_inputs.f n_les block] advisory when 0 at n_les=3: the closure nucleates no turbulence and carries only what the initial state or a restart gave it'],
    'i_diff_meanU': ['[C1 check_inputs.f i_diff_mean block] 0 the total wind diffuses, 1 the deviation from the background wind, 2 the deviation from the instantaneous planar mean -- formed by the one-dimensional-background flux path alone and refused on the full-background classes (i_grid=2, a lattice background.neutral or i_full=1), whose flux assemblies form no planar mean; on those classes i_backg_flux=1 selects the deviation stress at mode 0 as well, on the face-normal and the edge (tangential) strain alike -- ONE rule (set_class_flags) for every flux path (issue #417); values outside {0, 1, 2} are refused'],
    'i_diff_meanT': ['[C1 check_inputs.f i_diff_mean block] 0 the total temperature diffuses, 1 the deviation from the background temperature, 2 the deviation from the instantaneous planar mean -- formed by the one-dimensional-background flux path alone and refused on the full-background classes (i_grid=2, a lattice background.neutral or i_full=1); on those classes i_backg_flux=1 selects the deviation heat flux at mode 0 as well, on the face-normal and the edge temperature gradients alike -- ONE rule (set_class_flags) for every flux path (issue #417); values outside {0, 1, 2} are refused'],
    'i_ovmix': ['[C1 check_inputs.f i_ovmix block] 0 = no convective mixing of resolved overturning layers (the default, byte-identical), 1 = the layer-depth mixing length of overturning_mixing.f (issue #418): K = (c_ovmix*h)^2*sqrt(-N^2) on every statically unstable cell, h the depth of its contiguous unstable run along the column, added as rho*K to vt and rho*K*cp/pr_ovmix to kt on every n_les value, acting on the total field (issue #419: the assembly supplies the deviation part under the deviation convention, the background part is a stage source whose column sum is exactly zero); any other value is refused',
               '[C1 check_inputs.f i_ovmix block] =1 requires the deviation convention of the flux assembly (i_diff_meanU/T=1, or i_backg_flux=1 on a full-background deck), refuses i_diff_meanU/T=2, is admitted on the patch forest at every level (i_amr=1: the layer depth is the run scan of the own z lines of the forest, and on a refined forest the background part of the closure\'s flux at a coarse-fine z face is carried single-valued with the fine side the authority; a refined forest under level subcycling i_amr_subcycle=1 is refused, the layer depth and the carry being on one clock; a dynamic refined forest (amr_regrid_int > 0) at a coefficient cadence above 1 (n_skip_mol > 1, or n_skip_model > 1 with n_les /= 0) is refused, the closure\'s family being formed by overturning_forest.f ov_forest_rebuild() on that cadence alone, so a leaf born at a regrid would carry a stale family until the next rebuild (issue #572); on a zoned deck the run is cut at every zone interface on both engines, refined leaves included, the two interface rows carrying no closure, the history column n_unst_if counting the cells with N^2 < 0 in those rows (a NOTE says so), with 2**(n + amr_max_level) dividing amr_bx on either core) and requires non-periodic z (the chain runs from the bottom boundary; iubc_z1/z2=5 refused)'],
    'c_ovmix': ['[C1 check_inputs.f i_ovmix block] must be > 0 when i_ovmix=1: the mixing-length fraction of the unstable-layer depth; the default 0.3 is the value at which the NZ2D W3 window completes with the total-field action (issue #419), not taken from a reference; a result where the closure engages carries its closure sensitivity (issue #992)'],
    'pr_ovmix': ['[C1 check_inputs.f i_ovmix block] must be > 0 when i_ovmix=1: the turbulent Prandtl number of the thermal part; default 1.0'],
    'i_kbg': ['[C1 check_inputs.f i_kbg block] 0 = no background eddy-diffusivity profile (the default, byte-identical), 1 = the tanh layer profile (issue #408): rho*K_bg(z) added to vt and rho*K_bg(z)*cp/pr_kbg to kt beside the molecular part on every n_les value, acting on the deviation from the prescribed background, charged in the viscous time-step rule, the RKC spectral radius and the implicit diffusion operator through the coefficient arrays; admitted on both grid classes, zoned decks and the full-background forest classes (i_grid=2 or a lattice background.neutral); any other value is refused',
              '[C1 check_inputs.f i_kbg block] =1 requires the deck to state kbg_max, z1_kbg and z2_kbg: the layer is a property of the case, not a default',
              '[C1 check_inputs.f i_kbg block] =1 requires the deviation convention of the flux assembly -- i_diff_meanU=1 and i_diff_meanT=1, or i_backg_flux=1 on a full-background deck (i_grid=2, a lattice background.neutral or i_full=1) -- and refuses i_diff_meanU/T=2 (the instantaneous planar mean is not a deck-reproducible background)',
              '[C1 check_inputs.f i_kbg block] =1 is refused on the pure Cartesian forest (i_amr=1, i_grid=1, no lattice background.neutral), where no deviation convention is patch-aware'],
    'kbg_max': ['[C1 check_inputs.f kbg_max range] required and > 0 when i_kbg=1: the value of the profile at the layer midpoint [m^2/s] (issue #408); the NZ2D W3 arms of that issue measure 50'],
    'z1_kbg': ['[C1 check_inputs.f i_kbg block] required when i_kbg=1: the lower height of the layer [m] (its lower half-value height when the layer is several edge widths thick); z2_kbg must exceed it (issue #408)'],
    'z2_kbg': ['[C1 check_inputs.f i_kbg block] required when i_kbg=1: the upper height of the layer [m]; must exceed z1_kbg (issue #408)'],
    'w_kbg': ['[C1 check_inputs.f w_kbg range] must be > 0 when i_kbg=1: the tanh edge width of the layer [m] (issue #408)'],
    'pr_kbg': ['[C1 check_inputs.f pr_kbg range] must be > 0 when i_kbg=1: the turbulent Prandtl number dividing the profile eddy conductivity kt += rho*K_bg*cp/pr_kbg (issue #408)'],
    'i_damp_wind': ['[C1 check_inputs.f i_damp_wind range] 0 states no wind ramp and 1 the tanh ramp over 4 t_force with its near-ground mask; any other value is refused',
                    '[C1 check_inputs.f value_refusals block] the pair zc_damp_wind, zw_damp_wind is read at i_damp_wind 1 alone: stated whole or not at all there, never stated at 0'],
    'zc_damp_wind': ['[C1 check_inputs.f value_refusals block] the pair zc_damp_wind, zw_damp_wind is read at i_damp_wind 1 alone: stated whole or not at all there, never stated at 0'],
    'zw_damp_wind': ['[C1 check_inputs.f value_refusals block] the pair zc_damp_wind, zw_damp_wind is read at i_damp_wind 1 alone: stated whole or not at all there, never stated at 0'],
    'i_backg_flux': ['[C1 check_inputs.f i_backg_flux block] must be 1 at a fresh start (i_restart=0) on a lattice background.neutral'],
    'nt_scale': ['[C1 check_inputs.f nt_scale range] must be 1, 100, 1000 or 1000000: the checkpoint '
                 'dump extension grammar is built from this value (1 -> a plain 6-digit field '
                 'of nt; 100/1000/1000000 -> a 5-digit field of floor(nt/nt_scale) plus a '
                 'c/k/m suffix letter, addressed on the next leg as e.g. nt_restart 12k). Any '
                 'other value leaves the suffix byte blank, and the resulting bare 5-digit name '
                 'cannot be rebuilt by the restart reader, so the run could never be restarted '
                 '(issue #215)',
                 '[C1 check_inputs.f nt_scale block] two advisory classes (warnings, not refusals): at '
                 'nt_scale=1 the 6-digit field overflows past step 999999 and every later '
                 'checkpoint collapses to one name; at nt_scale>1 a dump cadence that is not a '
                 'multiple of nt_scale puts two dumps in one decade, where the later silently '
                 'overwrites the earlier -- and the i_write_vel_end terminal write, which '
                 'fires at whatever step the leg ends on, collides the same way unless '
                 'n_steps is a whole multiple of n_skip_v and no t_finish horizon can end '
                 'the leg early'],
    'iubc_x1': ['[C1 check_inputs.f iubc_x1 range] valid {0,1,2,4,5,6,8,9}; invalid <0,3,7,>=10',
                '[C1 check_inputs.f iubc_x1 block] periodic(5)/inflow(4) must match iubc_x2',
                '[C1 check_inputs.f iubc_x1 block] flag 5 and 4 must match itbc_x1'],
    'iubc_x2': ['[C1 check_inputs.f iubc_x2 range] valid {0,1,2,4,5,6,8,9}; invalid <0,3,7,>=10'],
    'iubc_y1': ['[C1 check_inputs.f] valid {0,1,2,4,5,6,8,9}; invalid <0,3,7,>=10',
                '[C1 check_inputs.f] flag 5/4 must match iubc_y2 and itbc_y1; flag 4 (y inflow/outflow) requires Ny>1'],
    'iubc_y2': ['[C1 check_inputs.f] valid {0,1,2,4,5,6,8,9}; invalid <0,3,7,>=10'],
    'iubc_z1': ['[C1 check_inputs.f iubc_z1 range] valid {0,1,3,5,6,7,8,9,11,23}; invalid {<0,2,4,10,12..22,>=24}',
                '[C1 check_inputs.f iubc_z1==11 block] 11 => prescribed surface forcing from '
                'boundary.surface (the canonical surface-forcing interface, issue #41; w/dz/p channels, '
                'issue #47): hosted on the Cartesian rhs1 path and the terrain/full-background rhs3 path '
                '(either form of background.neutral; the full-grid i_full=1 path has no provider), '
                'single-zone and zoned (k_interface) decks alike (issues #45/#131); no AMR (issue #46), '
                'z1 sponge digit 0, '
                'itbc_z1 in {0,1,6}; needs boundary.surface in the run dir (generate with warmx_surface.py)'],
    'iubc_z2': ['[C1 check_inputs.f iubc_z2 range] valid {0,1,3,4,5,6,7,8,9,23}; invalid {<0,2,10..22,>=24}'],
    'itbc_x1': ['[C1 check_inputs.f itbc_x1 block] valid {0,1,2,4,5,6,8,9}; invalid <0,3,7,>=10; flag 5/4 must match itbc_x2 and iubc_x1'],
    'itbc_x2': ['[C1 check_inputs.f itbc_x2 range] valid {0,1,2,4,5,6,8,9}; invalid <0,3,7,>=10'],
    'itbc_y1': ['[C1 check_inputs.f] valid {0,1,2,4,5,6,8,9}; invalid <0,3,7,>=10; flag 4 (y inflow/outflow) requires Ny>1'],
    'itbc_y2': ['[C1 check_inputs.f] valid {0,1,2,4,5,6,8,9}; invalid <0,3,7,>=10'],
    'itbc_z1': ['[C1 check_inputs.f itbc_z1 range] valid {0,1,2,3,4,5,6,7,8,9,23}; invalid {<0,10..22,>=24} -- '
                'the temperature column of the boundary-condition flag table (11 is a velocity-only code, '
                'and 23 is the one alias accepted above 9)'],
    'itbc_z2': ['[C1 check_inputs.f itbc_z2 range] valid {0,1,2,3,4,5,6,7,8,9,23}; invalid {<0,10..22,>=24} -- '
                'the temperature column of the boundary-condition flag table'],
    'i_sponge': ['[C1 check_inputs.f i_sponge block] 6-digit binary mask x1 x2 y1 y2 z1 z2; each set bit requires its w_sponge*/t_sponge*'],
    'k_interface': ['[C1 check_inputs.f k_interface block] each index in 0..Nz; every zone '
                    'must be at least two z planes thick -- k_interface1 >= 2, successive interfaces at '
                    'least 2 apart, and each interface <= Nz-2 (issue #179: a one-plane zone would put both '
                    'interface exchanges on one interior plane); with the cleanse (i_cleanse 1) or the scrub '
                    '(i_scrub 1 at Nz > 1) armed on the zone engine (i_amr 0), the defaults, every zone must be '
                    'at least three z planes thick -- k_interface1 >= 3, successive interfaces at least 3 '
                    'apart, and each interface <= Nz-3 (the filters\' five-point z stencil takes three donor '
                    'planes from the zone beside an interface; the zone\'s planes are k_interface1 at the '
                    'bottom, the difference of successive interfaces between them, Nz minus the last at the '
                    'top); zoned decks refuse periodic z boundary '
                    'codes (iubc_z1/z2 = 5) on EVERY core (issue #179: the interface predicates collide '
                    'with the periodic wrap seam); Nx must be '
                    'divisible by 2^i at interface i, and Ny likewise UNLESS Ny=1 (strictly-2D decks halve x '
                    'only; y stays one cell in every zone); needs at least one rank per zone. With '
                    'i_ionosphere>=1: input Nx/2^n_interfaces >= 3; 3-D (Ny>1) zoned (issue #65) supports '
                    'tilted fields (any ZONED tilted deck routes its y-z conduction to the mixed-resolution '
                    'cascade iono_cond_yzt -- band-in-top-zone is its single-segment case; only genuinely '
                    'single-zone tilted decks stay on iono_cond_yz); requires i_iono_bc_y=0, top-zone '
                    'Ny/2^n_interfaces >= 3 (and >= 2*n_pencil_y when y-decomposed), and every band zone '
                    '>= 3 y rows (in-band 3-D is live: the quaternary conduction tree, the native '
                    'composite interface closure of the potential solve, and the tensor interface '
                    'transfer engage together); no i_ipot_precon=2 '
                    '(i_restart=2 is supported since issue #73: added zones '
                    'cold-start their ion state, continuing zones restore their own block '
                    'records). Band placement: each '
                    'interface must clear min(k_iono_beg,kscan) by >= 4 levels below (masked, '
                    'band-in-top-zone) or >= 4 above (in-band coupled, Ny=1; issue #66) -- runtime '
                    'altitude guard at iono_init, needs zc. '
                    'the IMEX core (i_dycore=1) supports zoned decks on both grid classes (issues #8/#80), and '
                    'the production two-way envelope is i_dycore=1 with theta_imp=1.0; '
                    'terrain (i_grid=2) zoned decks must place every interface STRICTLY ABOVE the fade '
                    'top -- k_interface(1) >= k_fade+1, enforced at grid setup where k_fade exists (an '
                    'interface exactly at the fade-top row is refused for all cores since issue #80). '
                    'The zoned ion state is one ion section of the checkpoint container vel.<ext> + '
                    'header.<ext> (issues #286/#287), with one block record per zone. '
                    '[C1 check_inputs.f i_amr block] Under the patch forest (i_amr=1, issue #347) a zoned '
                    'deck runs as a forest whose interfaces are (2,1) refinement steps of the '
                    'root lattice ((2,2,1) at Ny>1, y halved with x as on the zone engine; issue #640): '
                    'each k_interface a multiple of amr_bz, Nx a multiple of amr_bx*2**n '
                    'for n interfaces, at Ny>1 the coarsest zone\'s y count Ny/2**n a multiple of '
                    'n_pencil_y with at least two planes per y block and three at one block, '
                    'static or with dynamic regrids (amr_regrid_int>0 refines '
                    'and releases the (2,2) families above the deck and the (2,1) families of a '
                    'coarsened zone, never below a leaf\'s zone depth), on the explicit core or in the '
                    'forest\'s IMEX arrangement (i_dycore=1: the per-stage '
                    'solve by default, the whole-step Lie split at a stated i_imp_lie=1), with '
                    '2**(n + amr_max_level) dividing amr_bx under i_dycore=1, i_ionosphere>=1 or '
                    'i_ovmix=1 (the implicit solve, the leaf ion conduction and the overturning '
                    'closure\'s layer scan share the tree lines, rooted at the coarsest zone) and '
                    'i_imp_det_sum=2 the single-zone mode; '
                    'the ionosphere is admitted at any amr_max_level with the plasma on the leaves '
                    '(the zone engine\'s band placement enforced at iono_init): every in-band '
                    'interface is a (2,1) z '
                    'face of the ion transport, ghosts, flux handoff and leaf conduction and a refined '
                    'leaf carries the plasma at its own resolution; a refined forest on a lattice takes '
                    'its frames from its own zone\'s column (amr_driver.f amr_frm_refresh() stops on '
                    'a leaf no column serves).  Level subcycling (i_amr_subcycle=1) keeps its time '
                    'levels above the deck alone: every zone and every zone step advance on the deck '
                    'clock (a zone step is not a clock step), and amr_regrid_int and amr_cf_ramp '
                    'count coarse steps.  The ion vote amr_ind=4 runs on the leaves: a '
                    'leaf of a (2,1) family votes on its family\'s parent lattice, '
                    'sqrt((xP/4)**2 + zP**2) on the width-weighted pair, and the family is held on '
                    'the parent statement sqrt(xP**2 + zP**2) (a NOTE says so).  The overturning '
                    'closure i_ovmix=1 runs at every amr_max_level with the zone engine\'s '
                    'interface statement (the unstable run cut at every interface, the two rows '
                    'beside it carrying no closure, refined leaves included; the history column '
                    'n_unst_if counts the cells with N^2 < 0 in those rows, a NOTE says so), '
                    '2**(n + amr_max_level) dividing amr_bx on either core, a refined forest '
                    'under level subcycling refused by the i_ovmix rule.  The field-aligned '
                    'promotion '
                    'amr_bprom>0 reads the lattice increment on the extents of the source\'s '
                    'ancestor at its zone\'s host depth (a NOTE says so).  Refused with '
                    'zones, with its own message: a terrain '
                    '(i_grid=2) forest off a lattice background.neutral'],
    # A field code repeated in a product list would write two cell arrays
    # of the same name into one .vtu, which the VTK XML reader cannot load.
    'slc_field': ['[C1 check_inputs.f slice block] every code in the slice product '
                  'list must be listed once: a repeated code would put two cell '
                  'arrays of the same name in one .vtu',
                  # The solver's electrodynamic outputs (issue #751).
                  '[C1 check_inputs.f slice block] the codes 21-29 and 44-53 need '
                  'i_ionosphere>=1; 44-53 (the solver\'s field E, the drift (E x b)/B '
                  'and the applied exchange) are written at i_amr=0 only; 50-53 (the '
                  'applied exchange) need the two-way coupling i_ionosphere=2; on a '
                  'terrain deck (i_grid=2) 44-49 are refused at z1_fade=0, the fade over '
                  'the whole column; the rule is the mesh rule the solver checks at the '
                  'start of the leg, the fade top (the first node at or above z1_fade) '
                  'at or below the bottom face of the lowest row of the potential solve '
                  '(the potential is solved on the nominal column)'],
    'sub_field': ['[C1 check_inputs.f sub_field block] every code in the region product '
                  'list must be listed once, the slc_field rule',
                  '[C1 check_inputs.f sub_field block] the slc_field rules of the codes '
                  '44-53, on an armed region cadence'],
    # The box-request family (issue #292): up to SUB_MAX = 8 coordinate-form
    # requests per deck (slice_request), request n given by
    # x_beg_sub<n>/x_end_sub<n>, y_..., z_... with the per-request strides
    # i/j/k_skip_sub<n>.  Every rule lives in ONE check_inputs.f block; each
    # key cites the branch that governs it, and the contiguous-numbering and
    # cadence-pairing refusals are cited on n_skip_s / t_skip_s below.  The
    # cadence is ARMED as soon as either key is set (n_skip_s < 1000000000 or
    # t_skip_s < 1e9) -- region_output's own l_box_armed predicate, which does
    # not consult n_steps, so a leg shorter than the step cadence keeps the
    # request and writes on a later leg.
    'x_beg_sub': ['[C1 check_inputs.f subvolume block] the x pair of a box request is complete '
                  'or absent: give both x_beg_sub<n> and x_end_sub<n>, or neither for the '
                  'whole x axis'],
    'x_end_sub': ['[C1 check_inputs.f subvolume block] the x pair of a box request is complete '
                  'or absent; the bound is snapped to the nearest cell centre at init '
                  '(reg_resolve)'],
    'y_beg_sub': ['[C1 check_inputs.f subvolume block] the y pair of a box request is complete '
                  'or absent: give both y_beg_sub<n> and y_end_sub<n>, or neither for the '
                  'whole y axis'],
    'y_end_sub': ['[C1 check_inputs.f subvolume block] the y pair of a box request is complete '
                  'or absent; the bound is snapped to the nearest cell centre at init '
                  '(reg_resolve)'],
    'z_beg_sub': ['[C1 check_inputs.f subvolume block] the z pair of a box request is complete '
                  'or absent: give both z_beg_sub<n> and z_end_sub<n>, or neither for the '
                  'whole z axis'],
    'z_end_sub': ['[C1 check_inputs.f subvolume block] the z pair of a box request is complete '
                  'or absent; the bound is snapped to the nearest cell centre at init '
                  '(reg_resolve)'],
    'i_skip_sub': ['[C1 check_inputs.f subvolume block] per-request cell stride along x, >= 1 '
                   '(1, the default, writes every cell of the box)'],
    'j_skip_sub': ['[C1 check_inputs.f subvolume block] per-request cell stride along y, >= 1'],
    'k_skip_sub': ['[C1 check_inputs.f subvolume block] per-request cell stride along z, >= 1'],
    'i_beg_ts': ['[C1 check_inputs.f issues #192/#197] interior 2..Nx+1 '
                 "(the owning zone's own interior on zoned decks), "
                 '<= i_end_ts (reversed '
                 'pairs refused); probes are capped at 64 cells'],
    'i_end_ts': ['[C1 check_inputs.f issues #192/#197] interior 2..Nx+1 (the owning zone\'s own interior on zoned decks), >= i_beg_ts'],
    'j_beg_ts': ['[C1 check_inputs.f issues #192/#197] interior 2..Ny+1 (the owning zone\'s own interior on zoned decks), <= j_end_ts'],
    'j_end_ts': ['[C1 check_inputs.f issues #192/#197] interior 2..Ny+1 (the owning zone\'s own interior on zoned decks), >= j_beg_ts'],
    'k_beg_ts': ['[C1 check_inputs.f issues #192/#197] interior 2..Nz+1, <= k_end_ts; k stays global on zoned decks (z is never coarsened) and the probe k range must lie inside one zone'],
    'k_end_ts': ['[C1 check_inputs.f issues #192/#197] interior 2..Nz+1, >= k_beg_ts; k stays global on zoned decks (z is never coarsened) and the probe k range must lie inside one zone'],
    'n_skip_s': ['[C1 check_inputs.f subvolume block] the box requests are numbered contiguously '
                 'from 1: request n exists as soon as any of its six coordinate keys is '
                 'given, and a gap in the numbering is refused',
                 '[C1 check_inputs.f subvolume block] an armed box cadence needs at least one '
                 'request (x/y/z_beg_sub<n> .. _end_sub<n>); the cadence counts as armed '
                 'as soon as either n_skip_s or t_skip_s is set, whatever n_steps this '
                 'leg runs',
                 '[C1 check_inputs.f issues #192/#197/#292] step cadence of the registry-hosted box stream, written by region_output: each request renders as the product sub<NN>_n<step7>.vtu per frame (NN = 01..08) with the sub<NN>.vtu.series and sub<NN>.pvd ledgers. Every zone or patch the box intersects contributes its own cells at native resolution, inside the same file (issue #197), and the patch engine renders the same products off the live forest under i_amr=1 (amr_box_write).'],
    't_skip_s': ['[C1 check_inputs.f subvolume block] a box request needs an armed cadence: with '
                 'neither n_skip_s nor t_skip_s set the boxes would never be written, '
                 'which is refused rather than left silently inert',
                 '[C1 check_inputs.f issues #192/#197/#292] time-interval form of the box cadence; same request rules as n_skip_s; mutually exclusive with n_skip_s.'],
    'n_skip_t': ['[C1 check_inputs.f issues #192/#197] step cadence of the registry-hosted station stream (region_output.f): one root-appended text file time_ser<n>.out per probe (header block + one row per frame at e18.10). Probes are capped at 64 cells; on zoned (k_interface) decks each probe is confined to ONE zone -- its global k range picks the owning zone and the cross-axis i/j ranges are that zone\'s own interior indices (issue #197); refused under i_amr=1; mutually exclusive with t_skip_t.'],
    't_skip_t': ['[C1 check_inputs.f issues #192/#197] time-interval form of the station cadence; same zoned confinement and i_amr=1 rule as n_skip_t; mutually exclusive with n_skip_t.'],
    'i_slc_vol': ['[C1 check_inputs.f i_slc_vol range] must be 0 (no volume product) '
                  'or 1',
                  '[C1 check_inputs.f i_slc_vol block] i_slc_vol=1 is refused above 8 '
                  'million cells (Nx*Ny*Nz): the hexahedral mosaic carries a '
                  'large static topology per cell, so a production 3-D deck '
                  'regenerates whole-domain products offline from the '
                  'checkpoint container with vel2slice instead',
                  '[C1 check_inputs.f i_slc_vol block] i_slc_vol=1 rides the slice '
                  'cadence, so a deck that requests no slice plane must still '
                  'set n_skip_slc or t_skip_slc'],
    'i_iono_ckpt_band': ['[C1 check_inputs.f i_iono_ckpt_band range] must be 0 (the ion '
                         'checkpoint section spans the full zone depth) or 1 '
                         '(the band window)'],
    'i_restart': ['[C1 checkpoint_driver.f ckpt_col_check()] RUNTIME refusal (not '
                  'deck-checkable: the frame is read at the restart): on a deck of the stated '
                  'background column (atmos_master.f am_col_on(): every deck with a column '
                  'background.neutral, on every mesh; issue '
                  '#504) a frame whose header carries no column-authority row #bak col 1 -- '
                  'one written against another background -- is refused with a located '
                  'message ahead of the header comparison, a frame carrying the row is '
                  'refused likewise on a deck of a lattice background.neutral, and so is a '
                  'malformed row; vel2slice applies the same check'],
    'lambda_z': ['[C1 check_inputs.f gravity_wave block] wave source (i_wave_source 1): exactly one of omega and lambda_z is stated; the other is derived from the dispersion relation at the reference height',
                 '[C1 set_gw_params.f set_gw_params()] a stated wavelength enters by its magnitude: the direction of the wave is set by i_gw_xy_dir and i_gw_z_dir alone (and into the wind where lambda_z is stated at i_gw_xy_dir 0)'],
    'omega': ['[C1 check_inputs.f gravity_wave block] wave source (i_wave_source 1): exactly one of omega and lambda_z is stated; the other is derived from the dispersion relation at the reference height; omega=0 is a valid choice (steady packet, lambda_z derived)',
              '[C1 set_gw_params.f set_gw_params()] the intrinsic frequency omega - (U k_w + V l_w) at the reference height may have either sign; i_gw_z_dir sets the direction of the vertical group velocity for either sign (m_w = -sign(omega_i)|m| upward), and gw_params.out prints omega_i with its sign',
              '[C1 set_gw_params.f set_gw_params()] RUNTIME refusal (not deck-checkable: it reads the stated wind): where omega is stated and the intrinsic frequency omega - (U k_w + V l_w) is 0 at the reference height (or too small for m^2 to be represented), that height is a critical level of the stated wave and the setup stops with a located message',
              '[C1 neutral_ic_formers.f nic_gw_scan()] RUNTIME refusal (not deck-checkable: it reads the stated wind): a packet whose vertical window (the whole column where no z window is stated) reaches a critical level, a height where omega_i is 0 or has the sign opposite to its sign at the reference height, is refused with a located message: the WKB packet has no vertical wavenumber there and beyond it the vertical group velocity would reverse'],
    'lambda_x': ['[C1 check_inputs.f gravity_wave block] wave source (i_wave_source 1): one of lambda_x, lambda_y must be set',
                 '[C1 set_gw_params.f set_gw_params()] a stated wavelength enters by its magnitude: the direction of the wave is set by i_gw_xy_dir and i_gw_z_dir alone (and into the wind where lambda_z is stated at i_gw_xy_dir 0)'],
    'lambda_y': ['[C1 set_gw_params.f set_gw_params()] a stated wavelength enters by its magnitude: the direction of the wave is set by i_gw_xy_dir and i_gw_z_dir alone (and into the wind where lambda_z is stated at i_gw_xy_dir 0)'],
    'packet_width_x': ['[C1 check_inputs.f value_refusals block] at the wave source (i_wave_source 1) a nonzero width along x with Nx=1 draws a NOTE: the window multiplies the whole wave by its value at that cell'],
    'packet_width_y': ['[C1 check_inputs.f value_refusals block] at the wave source (i_wave_source 1) a nonzero width along y with Ny=1 draws a NOTE: the window multiplies the whole wave by its value at that cell'],
    'packet_width_z': ['[C1 check_inputs.f value_refusals block] at the wave source (i_wave_source 1) a nonzero width along z with Nz=1 draws a NOTE: the window multiplies the whole wave by its value at that cell, and packet_cent_z is the reference height of the dispersion relation and of the envelope'],
    'packet_cent_x': ['[C1 check_inputs.f value_refusals block] at the wave source (i_wave_source 1) a stated centre whose packet_width_x is 0 draws a NOTE: no x window is formed and the wave does not depend on it'],
    'packet_cent_y': ['[C1 check_inputs.f value_refusals block] at the wave source (i_wave_source 1) a stated centre whose packet_width_y is 0 draws a NOTE: no y window is formed and the wave does not depend on it'],
    'packet_cent_z': ['[C1 check_inputs.f value_refusals block] at the wave source (i_wave_source 1) a stated centre whose packet_width_z is 0 draws a NOTE: no z window is formed and the wave does not depend on it (z0 is the reference height)'],
    'amplitude': ['[C1 check_inputs.f gravity_wave block] wave source (i_wave_source 1): required; a stated 0 is admitted (a deliberate null wave)'],
    'i_gw_xy_dir': ['[C1 check_inputs.f i_gw_xy_dir range] 0, 1, 2 or 4; any other value is refused'],
    'i_gw_z_dir': ['[C1 check_inputs.f i_gw_z_dir range] 1 (upward) or -1 (downward); any other value is refused',
                   '[C1 set_gw_params.f set_gw_params()] the direction of the vertical group velocity (the energy) for either sign of the intrinsic frequency omega_i at the reference height: m_w = -sign(omega_i)|m| at 1, the opposite at -1; it holds at every height of the packet, whose setup refuses a window that reaches a critical level (omega)'],
    'i_wave_source': ['[C1 check_inputs.f i_wave_source range] 0 forms no explicit wave '
                      'source and 1 the gravity-wave source windowed by its packet widths '
                      '(a zero width leaves its direction unwindowed); any other value is '
                      'refused; a fresh start on a lattice background.neutral refuses 1',
                      '[C1 check_inputs.f i_amr block] under i_amr=1 at a refined fresh static '
                      'start (i_restart=0, i_amr_spinup=1, amr_max_level>=1) the refined leaves '
                      'start from the initial condition at their own cells (issue #481) where the '
                      'one predicate neutral_ic_formers.f nic_native_why() serves the deck -- '
                      'the wave source (i_wave_source 1) on the Cartesian mesh (i_grid=1) '
                      'without initial noise; every other refined fresh '
                      'static start keeps the prolonged base-mesh start, as before the native '
                      'start, and the deck check prints one NOTE naming why (the grid: '
                      'i_grid=2; the noise: flct_u or '
                      'flct_t /= 0); a deck at rest (i_wave_source 0 with no noise) prints '
                      'none'],
    'flct_u': ['[C1 check_inputs.f i_amr block] the one NOTE of the native start under '
               'i_amr=1 at a refined fresh static start (i_restart=0, i_amr_spinup=1, '
               'amr_max_level>=1), naming the initial noise: a base-mesh random field whose '
               'prolongation is its only definition on a finer mesh, so the refined leaves '
               'keep the prolonged base-mesh start'],
    'flct_t': ['[C1 check_inputs.f i_amr block] the one NOTE of the native start under '
               'i_amr=1 at a refined fresh static start (i_restart=0, i_amr_spinup=1, '
               'amr_max_level>=1), naming the initial noise: a base-mesh random field whose '
               'prolongation is its only definition on a finer mesh, so the refined leaves '
               'keep the prolonged base-mesh start'],
    'i_e_stats': ['[C1 check_inputs.f i_e_stats block] only works for i_grid==1 (else reset to 0 with a warning)',
                  '[C1 check_inputs.f i_amr block] refused under i_amr=1: rhs1 reduces the statistics '
                  'at each first-stage call and the forest calls rhs1 once per local patch, a '
                  'rank-dependent count (issue #462)'],
    'i_grid': ['[C1 check_inputs.f i_grid whitelist] 1 (Cartesian) and 2 (terrain-following); any other '
               'value is refused at deck check',
               '[C1 check_inputs.f i_full block] i_full=1 '
               'rides on either class (issue #219): metrics1 fills the 1-D arrays first, '
               'then metrics0 builds the general face metrics, and the hydrostatic restore operator '
               'and balance diagnostic cover the metrics0/rhs0 flux path over the k_bal_top band -- '
               'but the grid class alone does not make an i_full=1 deck legal: zoned (k_interface) '
               'decks are refused there (on a lattice the full-grid restore recomputes the density '
               'from a LATERAL metric divergence, so besides the z ghost rows it would need the '
               'interface plane lateral ghost columns re-derived against the neighbour zone metrics, '
               'which the issue #226 rhs3 interface ghost fill does not cover, and no zoned '
               'full-grid class is certified) and i_amr=1 refuses '
               'i_full=1 (the forest mirrors rhs1/rhs3 only); see the i_full entry'],
    'i_full': ['[C1 check_inputs.f i_full block] supported on both grid classes since issue #219: '
               'i_full=1 routes the mesh through the general metrics0/rhs0 full-grid path, and '
               'on a lattice restore_hydrostat_r0 / bak_balance_resid cover that flux path over the '
               'k_bal_top band (the issue #218 refusal of the i_grid=1 pairing is lifted); a column '
               'background.neutral is the stated atmosphere at each cell height. Zoned (k_interface) '
               'decks are refused -- on a lattice the full-grid restore recomputes the density from a '
               'LATERAL metric divergence, so besides the z ghost rows it would need the interface '
               'plane lateral ghost columns re-derived against the neighbour zone metrics, which the '
               'issue #226 rhs3 interface ghost fill does not cover, and no zoned full-grid class is '
               'certified -- and i_amr=1 refuses i_full=1 (the forest mirrors rhs1/rhs3 only)'],
    'n_iono_ref_adv': ['[C1 check_inputs.f iono block; ionospheric_dynamics.f iono_step] cadence '
                       'of the WHOLE companion reference pass (photoionization and the transport '
                       'substeps, each with its thermal block), the reference every two-way deck '
                       'books its exchange against and every deck that arms the ion lateral sponge '
                       'relaxes toward: 1 (default) runs the pass every ion macro step; '
                       'N > 1 runs it every Nth ion macro step (fires at mod(nt, N*n_skip_iono)=0) '
                       'over the interval accumulated since the last pass; 0 is refused at '
                       'i_ionosphere=2 and with i_iono_sponge /= 0 (it would hold the reference at '
                       'its seed).  Between passes the two-way deviation booking and the sponge '
                       'read the last-advanced reference state, so a '
                       'reduced cadence shifts the booked drag/heating and through them the live '
                       'solution (check_inputs warns on two-way and sponge decks).  Cost note: a pass takes at least '
                       'one transport substep and about its interval over the CFL-limited '
                       'substep beyond that, so the substep count over a fixed interval falls '
                       'with a longer pass interval until the interval exceeds that substep -- '
                       'the saving is the per-pass photolysis, the overhead and those substeps '
                       '(see ionosphere.rst); the accumulated interval is persisted in the '
                       'ion restart header, so a mid-interval restart continues exactly.  The '
                       'conduction has no cadence of its own: it is solved with the energy source '
                       'in the thermal block of every substep (issue #601)'],
    'i_ipot_extrap': ['[C1 check_inputs.f ipot block; ion_potential.f ipot_solve + '
                      'ipot_arm_extrap] must be 0 or 1: 1 = second-order warm-start extrapolation '
                      'of the driver potential solve initial guess, phi + r*(phi - phi_prev) '
                      'with r the solve-interval ratio from the previous two driver solves '
                      '(module history, not persisted across restart: the first two solves of a '
                      'leg run the historical guess).  A guess only -- every convergence '
                      'certification is computed against the fresh operator and RHS, so the '
                      'converged solution class and all exit metrics are untouched; verify '
                      'harnesses never arm the driver latch and keep their rung tables unchanged.  '
                      'Default 0 keeps the plain warm start, bit-identical'],
    'i_pencil_ion': ['[C1 check_inputs.f i_pencil_ion block; set_pencil_dims.f] must be 0 or 1. '
                     '1 selects the exact two-block ion-band z-pencil partition (issues '
                     '#150/#276/#281), which minimizes max(cells) + w_pencil_ion*max(band cells) '
                     'over contiguous z partitions with mandatory cuts at zone interfaces and at '
                     'the band bottom; it requires i_ionosphere >= 1 (zoned and unzoned decks '
                     'alike), and under i_amr >= 1 it cuts the base slab of the patch forest, '
                     'which hosts the ion module, while the leaves keep their own partition (the '
                     'layout meter is disarmed under i_amr, so an unstated w_pencil_ion takes the '
                     'fallback 10.0 there and a stated one pins the layout; a root NOTE says so; '
                     'issue #347).  The three controls w_pencil_ion, f_pencil_ncap and '
                     'n_pencil_zmin are consulted only at 1; f_pencil_ncap and n_pencil_zmin '
                     'default to the certified posture (2.5 / 2) and w_pencil_ion is resolved at '
                     'run time from the calibration record of the restart header, falling back to '
                     '10.0 on a first leg, so an armed deck normally carries this key alone; a '
                     'NOTE is printed at 1 on an unzoned Ny=1 slab deck (i_amr 0), where the '
                     'partition measured +1.9 % whole step (noise class) on one small one-way '
                     'vehicle, not at production size.  0 (default) runs the historical neutral-cell layout, '
                     'bit-identically'],
    'w_pencil_ion': ['[C1 check_inputs.f i_pencil_ion block; set_pencil_dims.f; '
                     'layout_calib.f lcal_resolve()] a STATED weight must lie in '
                     '[0, 100], and at i_pencil_ion = 1 must be >= 0.001 (the objective carries '
                     'the weight in units of 1/1000); setting a POSITIVE weight at '
                     'i_pencil_ion = 0 is REFUSED by the solver (the weight is an override of the '
                     'intent key, not the switch, and a deck carrying it alone would run the '
                     'historical layout while reading as if the partition were selected), while '
                     'an explicit 0.0 states the inert posture and draws only a NOTE; the offline '
                     'readers of an archived run directory print that NOTE instead of refusing, '
                     'since they do not partition on the deck\'s behalf; a stated weight is '
                     'warned above 20 and a resolved weight draws the same advisory at the '
                     'resolution site, naming its source.  Weight of the band-cell maximum '
                     'in the layout objective the exact partition minimizes.  The value in force '
                     'is resolved in three ways (issue #332): a STATED weight pins it, and '
                     'with it the layout -- the posture for a bit-reproducibility study, a '
                     'restart-versus-straight comparison or a reproduction from a checkpoint; '
                     'otherwise it is CALIBRATED from the two '
                     'per-cell rates the previous leg measured and recorded in the checkpoint '
                     'header, clamped at the resolution site into [0.5, 100] -- a floor above '
                     'the >= 0.001 bound a stated weight is held to -- with a root NOTE when the '
                     'clamp binds, replacing the previous layout at an unchanged rank count '
                     'whenever the layout objective gains more than 2 percent, whatever the '
                     'deck\'s determinism posture (the re-layout is bitwise-inert under the '
                     'deterministic-summation keys and at roundoff level otherwise, and the echo '
                     'states which of the two the deck is), and taken directly at a rank-count '
                     'change or on the first leg to select the exact partition after a leg that '
                     'did not, neither having a previous layout to compare against; and '
                     'with no usable record it is the FALLBACK 10.0, the class '
                     'value issue #276 measured on the coupled zoned 3-D vehicles (band-cell to '
                     'neutral-cell cost ratio 9.4-11.0).  No single global weight reproduces the '
                     'measured-best layout on every class (issue #306), so the key is an override '
                     'and a pin rather than a normal deck record'],
    'f_pencil_ncap': ['[C1 check_inputs.f i_pencil_ion block; set_pencil_dims.f] must lie in '
                      '[1, 8]; warned above 2.5 (per-rank memory).  Hard bound: no pencil may '
                      'exceed this multiple of the balanced per-rank cell count (issue #276 '
                      'tightened the historical per-segment mean-load semantics to a per-pencil '
                      'maximum).  Consulted only at i_pencil_ion = 1, where the default 2.5 is '
                      'the certified posture; a NOTE records it as inert at i_pencil_ion = 0'],
    'n_pencil_zmin': ['[C1 check_inputs.f i_pencil_ion block; set_pencil_dims.f] must lie in '
                      '[1, 8]; warned at 1 while the exact partition is selected (single-level z '
                      'pencils are untested at production scale).  Minimum z levels per pencil of '
                      'the exact partition (a zone shorter than the minimum keeps its single '
                      'short pencil).  Consulted only at i_pencil_ion = 1, where the default 2 is '
                      'the certified posture; a NOTE records it as inert at i_pencil_ion = 0'],
    # The one Krylov potential solve (issue #386).
    'ipot_tol': ['[C1 check_inputs.f ipot block; ion_potential.f ipot_krylov] must lie in '
                 '(0, 1e-2]: the exit tolerance of the ONE potential solve, applied to the '
                 'perpendicular-scaled backward error eta_perp = |r|_V/(|s|_V + |W_perp phi|_V) '
                 'evaluated on the TRUE residual of the full operator A_sym + H, W_perp the '
                 'face-conductance row magnitude with the parallel conductance removed (issue '
                 '#526; eta <= eta_perp, so the issue #386 certificate holds).  A NOTE below '
                 '1e-9 (the measured floor of the b_x = 0 class: the solve ends on its '
                 'stagnation exit with the best iterate).  Default 1.0e-7, two decades above '
                 'the worst measured floor'],
    'ipot_itmax': ['[C1 check_inputs.f ipot block; ion_potential.f ipot_krylov] must be >= 10: '
                   'the iteration cap of the whole solve (Arnoldi steps, restart cycles '
                   'included).  A solve that reaches it returns its best iterate with ierr 1 '
                   'and writes the ipot_cap.out record; default 2000'],
    'n_ipot_krylov': ['[C1 check_inputs.f n_ipot_krylov range; ion_potential.f ipot_krylov] '
                      'must lie in [4, 200]: the restart length of the flexible GMRES -- the '
                      'Arnoldi basis and the preconditioned directions held between restarts, '
                      '2*(n+1) fields of the active interior per rank.  A solve that needs many '
                      'cycles is a preconditioner deficiency the run-end census and i_pcg_diag '
                      'report, not a length to raise blindly; default 40'],
    'i_iono_sza': ['[C1 check_inputs.f iono block; ionospheric_dynamics.f iono_photo_macro] '
                   'per-column solar zenith angle (issue #95): 1 evaluates chi per column from '
                   'each column cell center mapped to geographic (lat, lon) through the deck '
                   'georeference (lat_ref/lon_ref anchored at (x_ref, y_ref), rot_coords, deck '
                   'R_earth; the terrain mesh plate-carree convention), so a regional domain '
                   'carries the horizontal photoionization gradient and a terminator sweeps the '
                   'domain; applies to the live, companion-reference, and cold-start photo '
                   'passes alike, and under i_amr=1 to the slab host\'s photo pass and to the '
                   'leaves of the forest-resident plasma alike (issue #347); promotes '
                   'lat_ref/lon_ref/x_ref/y_ref to required; iono_init refuses a domain corner '
                   'mapping to |lat| > 89 deg; 0 keeps the single-site lat_ref/lon_ref angle '
                   '(bit-identical)'],
    'i_iono_seed_anchor': ['[C1 check_inputs.f iono block; ionospheric_dynamics.f iono_seed_anchor; '
                           'issue #186] anchored cold seed at the restored/cold zone seam of the '
                           'mixed ion restart classes (the issue #73 add-zones and missing-pair '
                           'verdicts): 0 plain Chapman seed (default, bit-identical); 1 per-species '
                           'density anchor (seam-row ghost/cold factor clamped to [0.1, 10], '
                           'tapered to 1 over z_seed_anchor, quasineutrality resummed); 2 '
                           'additionally anchors the species '
                           'temperatures (clamp [1/3, 3]).  Needs live in-band zone coupling for '
                           'the interface ghost fill (one fill per anchored field; a root note '
                           'prints at init when armed without it); inert with a NOTE on neutral '
                           'decks, fresh starts and single-zone decks; restarts with every zone '
                           'restored, and fully-cold restarts, stay byte-identical at any mode'],
    'z_seed_anchor': ['[C1 check_inputs.f iono block; issue #186] taper depth [m] of the anchored '
                      'cold seed; must be >= 0; 0 (default) derives the depth from the Chapman '
                      'scale height the cold seed itself computed; the applied taper is always '
                      'capped so it closes inside the cold zone'],
    'i_iono_anchor_grad': ['[C1 check_inputs.f iono block; ionospheric_dynamics.f iono_seed_anchor; '
                           'issue #191] gradient-preserving variant of the anchored-seed seam '
                           'factor: 1 multiplies each per-species density factor by the cold '
                           'seed\'s own adjacent-row ratio, so the anchored seam row continues '
                           'the restored profile\'s local decay instead of duplicating the '
                           'beyond-interface ghost value (the plain factor\'s exp(dz/H) residual); '
                           'the post-anchor seam-meter ratio then reads the local one-cell decay '
                           'factor rather than ~1 and the continuation-referenced residual line '
                           'is the acceptance metric.  Densities only (temperatures keep the '
                           'plain factor); the product rides the standard [0.1, 10] clamp; '
                           'inert with a NOTE unless i_iono_seed_anchor >= 1; 0 plain factor '
                           '(default, bit-identical)'],
    # IMEX dynamical core (check_inputs.f IMEX block) [C1].
    'i_dycore': ['[C1] 0 explicit core (bit-identical to prior versions), 1 IMEX core; i_dycore=1 requires '
                 'nrk_max=3 and no full-grid runs (i_full=0); the IMEX core is the '
                 'matrix-free theta-implicit PCG treatment of the COMPLETE '
                 'diffusion operator.  The RKC kernel is INTERNAL machinery of that solve -- the '
                 'terminal rung of its OUT-OF-LOOP solve (a '
                 'run demoted by a failed stage ladder) and, on the patch forest, '
                 'the whole-forest fallback of the one level-coupled implicit diffusion solve '
                 '(issues #357/#358, its only role there) -- and is not selected from the '
                 'deck; rkc_s_max is the stage budget of one of its passes.  A '
                 'stage whose solver ladder is exhausted demotes the step to that out-of-loop '
                 'Lie-split arrangement (issue #325), and the run RETURNS to the per-stage '
                 'arrangement once the out-of-loop solve has converged through the solver ladder '
                 '(primary or single-direction retry rung, without the RKC fallback) on n '
                 'consecutive steps -- n = 2 at a run\'s first demotion, doubling at every later '
                 'one, capped at 256, one fallback restarting the countdown (issue #331).  The '
                 'doubling applies only to a re-demotion within 256 steps of the last return: '
                 'after that many steps in the per-stage arrangement the distance restarts at 2, '
                 'so an isolated later episode recovers as fast as the first.  The countdown, '
                 'the distance and the step index of the last return ride the checkpoint header '
                 'as i_kry_lie, i_kry_need and i_kry_ret, so a restart continues it.  '
                 'The IMEX core supports ANY '
                 'background -- all four grid x background quadrants (plain-Cartesian, '
                 'Cartesian-4D on a lattice background.neutral, terrain-plain, terrain-4D) -- and '
                 'zoned decks on BOTH classes -- plain-Cartesian (i_grid=1 on a column file) AND '
                 'terrain/full-background (i_grid=2 and/or a lattice) -- on '
                 'non-periodic z, via the implicit symmetric '
                 'interface coupling (issues #8/#80); '
                 'zoned terrain interfaces sit strictly above the fade top (see k_interface), and '
                 'below-fade bulk terrain adjointness keeps its Ny=1-only certification; it '
                 'enforces theta_imp>=0.8 and admits, on EVERY grid class alike, the lateral '
                 'velocity codes iubc_x1/x2/y1/y2 in {0, 5, 8} and the lateral temperature codes '
                 'itbc_x1/x2/y1/y2 in {0, 1, 5, 8} -- the increment-image classes certified by '
                 'the krylov_verify rungs (issue #326: the periodic wrap, the mirror with the '
                 'wall-normal override at a mask-nulled wall, and the frozen zero of a '
                 'characteristic face, the temperature code acting through the frozen ghost '
                 'state the mixed edge averages read).  The rule NARROWS the plain-Cartesian '
                 'single-zone class, which had admitted every lateral code uncertified: such a '
                 'deck takes the explicit core, or a krylov_verify run under the verify-only '
                 'override kry_lat_verify'],
    'i_imp_lie': ['[C1 check_inputs.f IMEX block] requires i_dycore=1; 1 = the whole-step Lie split as the '
                  'standing arrangement of the implicit diffusion solve (issue #352): every RK stage '
                  'advances the diffusion-free equations and the complete diffusion is applied once per step by '
                  'the out-of-loop solve over dt -- the arrangement a demoted step runs (issue #325) and the '
                  'patch forest\'s arrangement under level subcycling; 0 (default) keeps the per-stage '
                  'theta-implicit solve inside every stage, on the slab and on the patch forest at the global '
                  'dt (the forest stage driver amr_krylov.f amr_krylov_stage, with the base\'s step demotion; '
                  'issue #347).  Under i_amr=1 with '
                  'i_amr_subcycle=1 an unstated key is resolved to 1 by check_inputs (an Info line; the '
                  'resolved value is written into values() and params.out) and a stated 0 is refused, since '
                  'the stages of different levels never align.  A level-0-tiled forest deck and the same deck '
                  'at i_amr=0 run the same arithmetic in either arrangement (the slab twin at '
                  'i_imp_det_sum=2), the byte-identity pair of the step library'],
    'i_imp_det_sum': ['[C1] requires i_dycore=1; 1 = deterministic ordered PCG inner '
                      '(2 = the same sums folded patch-outer over the amr_bx x amr_bz level-0 tiling, the '
                      'association of the patch forest, so a level-0 tiling of a forest deck and its base '
                      'twin are byte-identical in either i_imp_lie arrangement; needs amr_bx | Nx, amr_bz | Nz, one zone; '
                      'resolved to 1 under i_amr=1); '
                      'products (per-(j,k) row partials folded in global (component,k,j) order; issue #79, '
                      'the i_ipot_det_sum pattern): the solve iterates bitwise layout-invariantly across '
                      '(n_pencil_y, n_pencil_z), at the cost of one allgatherv per inner product and a '
                      'rounding grouping that is NOT bit-comparable to the default reduce at any layout; '
                      'default 0 is the rank-grouped fast path, bit-identical to the historical solver'],
    'theta_imp': ['[C1] 0.5 neutral trapezoidal, >0.5 adds weak damping of the implicitly treated modes; '
                  'the IMEX core enforces theta_imp>=0.8 and the default 1.0 (backward Euler) is the '
                  'certified magnitude of the production envelope -- measured unstable at 0.54, stable '
                  'from 0.70',
                  '[C1 check_inputs.f iono block] advisory at i_ionosphere=2 with theta_imp < 1: two-way '
                  'coupling lies outside the certified two-way envelope (theta_imp=1.0), '
                  'and no coupled run at theta_imp < 1 is on record (issue #204); a warning, not a '
                  'refusal'],
    'dt_acc': ['[C1] 0 selects the automatic cap 0.25/N (buoyancy frequency)'],
    'rkc_s_max': ['[C1] stage budget of ONE PASS of the internal RKC kernel: the terminal rung of the '
                  'out-of-loop implicit diffusion solve and, on the patch forest, the whole-forest '
                  'fallback of the level-coupled implicit diffusion solve (issues #357/#358).  '
                  'The bound is checked on every '
                  'deck (the check reads only this key).  The per-step need grows as sqrt(diffusive '
                  'stiffness) and a fallback prints its total stage count and spectral radius on the '
                  'history cadence; an interval needing MORE stages than the budget is SUBDIVIDED into '
                  'the smallest number of equal sub-intervals whose count fits, integrated in sequence, '
                  'and a NOTE reports the split (issue #327) -- the total grows only as sqrt of that '
                  'count.  The count is never silently clamped (an under-stabilized step terminates on '
                  'T<0 within tens of steps) and the run stops only where the count is undefined or the '
                  'split would exceed its ceiling: a non-finite spectral radius, a non-positive interval, a '
                  'count outside the default-integer range, or more than 16 sub-intervals (a stiffness '
                  'more than 16x the budget, which bounds one pass at 4x the unsplit count).  Raise the '
                  'budget to avoid the split (cost/pass grows linearly with s), '
                  'or reduce dt_acc, coarsen aloft with zones, or cap sponge '
                  'diffusivity (vis_cap_nu) to lower the stiffness'],
    'vis_cap_nu': ['[C1] 0 disables; clamps max((4/3)vt, gam*kt/cp)/rho for cells within w_spongez2 of the '
                   'domain top so the sacrificial absorbing layer no longer sets the run\'s diffusive '
                   'stiffness; -1 derives the ceiling from the deck\'s own background (set_vis_cap, issues '
                   '#308/#315/#321), and what it derives is the KINEMATIC MEASURE the clamp bounds, '
                   'max(4/3, gam/Pr) * nu with nu = mu/rho, not nu itself.  Where in the sponge the measure '
                   'is read is vis_cap_zfrac: the ANCHORING LEVEL that fraction of the z2 sponge width above '
                   'the base of the band, z_top - w_spongez2, interpolated log-linearly in z between the two '
                   'interior rows that bracket it so the resolved cap does not depend on where a row of the '
                   'stretched ladder falls.  vis_cap_zfrac 0 -- and only 0 -- reads the base row itself, the '
                   'reference that leaves that row exactly untouched (the rule issue #114 certified); the '
                   'default 0.5 reads the sponge midpoint and resolves to 1.339e8 m^2/s on the IonoQuiet-class '
                   'background and 1.387e8 on the reflect-gate vehicle, within 3 % and 7 % of the 1.3e8 the '
                   'shipped decks carry (that magnitude was calibrated on a 600 km testbed background, so it '
                   'sits well above the BASE-row measure ~6.8e7 m^2/s with nu ~4.13e7 measured on the shipped '
                   '500 km MSIS class -- the comparison issue #315 made before the anchor existed).  The '
                   'solver announces the base-row measure, the factor, nu and the anchored measure whenever '
                   'the cap is armed, so an explicit value can be read against them; requires the z2 sponge'],
    'tol_pcg': ['[C1] relative-residual convergence target of each implicit diffusion PCG solve (momentum and '
                'energy); must be > 0; the default 1.0e-8 reproduces the formerly hardwired solver exactly'],
    'it_pcg_max': ['[C1] per-solve PCG iteration cap of the implicit Krylov diffusion; '
                   'must be >= 1; a solve that reaches the cap exhausts that ladder rung -- out of loop '
                   'the step falls back to the RKC pass, in loop a stage whose whole ladder '
                   'fails demotes the step to the out-of-loop Lie-split arrangement (issue #325), which '
                   'the run leaves again once that out-of-loop solve has converged through the ladder on '
                   'the required number of consecutive steps (issue #331); the default '
                   '300 reproduces the formerly hardwired solver exactly'],
    'it_pcg_retry': ['[C1] iteration budget of the single-direction SPD retry rung of the implicit diffusion '
                     'solver ladder (issue #1); must be >= 0; when the primary PCG fails (its '
                     'multiplicative x,y,z line-product preconditioner is nonsymmetric and turns '
                     'effectively indefinite past a*rho ~ 1e3-1e4 with multi-directional RHS structure -- '
                     'the terrain-class stall band), the stage retries on a fresh PCG using a '
                     'SINGLE-direction line preconditioner (the direction of largest per-direction '
                     'diffusion radius; self-adjoint positive definite in the solve metric, so convergence '
                     'is monotone -- measured to a*rho=1e5: 53-221 iterations on the stiffest-direction arm, <=365 across all single-direction arms) under this budget, '
                     'the ladder being exhausted only if the retry also fails -- out of loop the step '
                     'falls back to the RKC pass, in loop it is demoted to that same '
                     'out-of-loop Lie-split arrangement (issue #325), which the run leaves again once '
                     'the out-of-loop solve has converged through this ladder on the required number of '
                     'consecutive steps (issue #331); once a '
                     'retry succeeds later stage '
                     'solves start directly on the single-direction preconditioner (sticky, per run); '
                     '0 disables the retry rung (a failed primary exhausts the ladder at once, the '
                     'pre-ladder behavior); the default '
                     '1000 sizes the measured stall-band counts (<=365 at a*rho=1e5) with margin'],
    'i_pcg_warm': ['[C1] requires i_dycore=1; refused with i_amr>=1; warm start of the '
                   'Krylov diffusion PCG (issue #159): 0 (default) every solve starts from x=0, '
                   'bit-identical to the historical solver; 1 rescaled warm start (the previous same-slot '
                   'converged increment scaled by the stage factor); 2 second-order dt-ratio time '
                   'extrapolation of the two previous increments (the i_ipot_extrap form).  The PCG exit '
                   'is a backward-error test against |b| that never references the guess, so the accepted '
                   'solution class is invariant; the payoff is iterations, material only on stiff classes '
                   '(a*rho ~ 1e3-1e4 where the issue #1 ladder retries).  History is per (RK stage, solve '
                   'family), flushed on every fallback and at every cadence checkpoint write (so feature-on '
                   'restart continuation re-converges from the same cold state as a restarted leg); '
                   'memory 4 x stages x depth interior fields per rank'],
    # --- patch-AMR envelope summary + solver WARNINGs / runtime refusals that ---
    # --- are prose-only (hard-stop rules are machine-enforced in CROSS_FIELD) ---
    'i_amr': ['[C1 check_inputs.f i_amr block] v1 envelope (machine-enforced in cross_field_constraints): '
              'zones (k_interface) on the forest, static or with dynamic regrids, explicit or '
              'IMEX (issue #347: each interface a multiple of amr_bz, Nx a multiple of '
              'amr_bx*2**n, at Ny>1 a (2,2,1) step with the coarsest zone\'s y count Ny/2**n a '
              'multiple of n_pencil_y with at least two planes per y block and three at one '
              'block (issue #640), under i_dycore=1 or i_ionosphere>=1 2**(n + amr_max_level) '
              'dividing amr_bx; the ionosphere at any amr_max_level, the plasma on the leaves; '
              'a refined forest on a lattice background.neutral on its '
              'per-zone frames column; level subcycling with its time levels above the deck '
              'alone; the ion vote amr_ind=4 on the leaves, a (2,1) family read on its '
              'parent lattice; i_ovmix at every level with the zone engine\'s interface '
              'statement (refused under level subcycling on a refined forest); amr_bprom on the extents of the source\'s zone-host-depth '
              'ancestor; a '
              'terrain (i_grid=2) forest off a lattice background.neutral refused with '
              'zones), '
              'Ny=1 or >=3 with periodic y (iubc_y=5) and the y direction decomposed by '
              'n_pencil_y y blocks (issue #640: each block one replicated x-z tree on the host '
              'slab\'s y pencil of its index, the count the deck\'s n_pencil_y under i_decomp 1, never chosen by the '
              'pencil selection; 1 at Ny=1, at Ny>1 dividing Ny with at least two planes per block), '
              'non-periodic z (iubc_z1/z2 /= 5: the forest is built with a non-periodic z topology), '
              'core = explicit (i_dycore=0) or the forest\'s one IMEX arrangement '
              '(i_dycore=1 -- ONE level-coupled implicit diffusion '
              'solve over every leaf, run once per coarse step, with the coarse-fine faces closed '
              'inside the operator and a whole-forest RKC pass as its only fallback, issues '
              '#357/#358); the coarse-fine faces are closed with no key by the per-stage carry: on '
              'the explicit core the whole stage-tendency face flux, hyperbolic and viscous; on an '
              'IMEX forest the hyperbolic face alone, the diffusive coarse-fine face being '
              'single-valued inside the implicit solve, whose every statement of it reads one '
              'closure of the face); the wind ramp (i_damp_wind 1) requires a full-background deck (i_grid=2 or '
              'a lattice background.neutral) and is evaluated per patch as the anchored pure function of the stage time by the rule of the base routine of the wind class (issue #353), '
              'characteristic lateral faces included (the shared stage refreshes their exterior ghosts per window); ionosphere: one-way (i_ionosphere=1) and '
              'two-way (=2, admitted only on the forest IMEX arrangement), the ion plasma on the leaves '
              '(the forest-resident plasma, issue #458; refined forests since issue #461), hosted '
              'at Ny>1 on a periodic ion y on every y block of the forest (issue #640, a field with by*bz /= 0 sheared in y as on '
              'the zone engine), refused with an open ion y at Ny>1 (issue #537), n_skip_iono>1 (issue #644), i_iono_bc_x=1 (issue #645) '
              'or i_iono_sponge/=0 (issue #646) and with a horizontal field (bz=0 with bx /= 0, or by /= 0 at Ny>1; issue #606); '
              'no turbulence closure (n_les=1, 2 or 3), '
              'noise, statistics, '
              'the station (timeseries) writer (issue #198), '
              'i_diff_meanT/U=2, i_restart=2, x faces other than periodic and characteristic '
              '(iubc_x1/x2 and itbc_x1/x2 in {5, 8}), or the full-grid class (i_full=1, issue #219)',
              '[C1 amr_driver.f amr_load_forest()] a time-varying lattice (Ntwind>1, '
              'the frames class) is admitted, the slab and every leaf carrying the linear frame '
              'pair (a zoned forest\'s leaves from their own zone\'s column; under '
              'i_amr_subcycle=1 the slab\'s pair moves on the time-level-0 clock and every '
              'leaf\'s pair is refreshed at its own level\'s crossing of a frame time).  RUNTIME refusal '
              '(not deck-checkable, file-derived and therefore world-uniform): a multi-frame '
              'background column (the #records of a column background.neutral, n_bframes>1) is admitted on a forest without zones: the stage '
              'library advances the master column per substage and re-bases every window from it '
              '(issue #353; the frame\'s diffusivity section is not yet layout-invariant on this '
              'class, issue #361), and it is refused at load on a zoned deck '
              '(background_frames.f bak_frames_read())'],
    'i_amr_spinup': ['[C1 check_inputs.f i_amr block] at a fresh start (i_restart=0) with '
                     'amr_max_level>=1 the static spin-up is followed by the native start of '
                     'the refined leaves (the initial condition evaluated at their own cells, '
                     'issue #481) wherever the one predicate neutral_ic_formers.f '
                     'nic_native_why() serves the deck (the wave source, i_wave_source 1, '
                     'on i_grid=1, no initial noise); every other refined '
                     'fresh static start keeps the prolonged base-mesh start, with one NOTE '
                     'naming why: the grid (i_grid=2) or the noise (flct_u or flct_t /= '
                     '0); a deck at rest prints none; the NOTE is stated on the deck\'s keys, '
                     'since the deck check cannot see whether the window refines a leaf',
                     '[C1 check_inputs.f i_amr block] 2 (the initial hierarchy of a fresh '
                     'dynamic start, issue #506) requires amr_regrid_int > 0 and '
                     'amr_max_level >= 1; at a fresh start (i_restart=0) on a class the same '
                     'predicate nic_native_why() does not serve one NOTE states that the '
                     'leaves the rounds create keep the prolongation, naming why; on a restart '
                     '(i_restart >= 1) a NOTE states that the value forms no hierarchy there '
                     '(the frame\'s patch forest continues, or a frame without it starts at '
                     'level 0 as at 0)'],
    'amr_regrid_int': ['[C1 check_inputs.f i_amr block] solver WARNING (not fatal): amr_regrid_int > '
                       'amr_nbuf*amr_bx lets a fast feature escape the buffer ring between regrids '
                       '(cadence bound: nregrid <= nbuf*bx/CFL)'],
    'i_amr_subcycle': ['[C1 check_inputs.f i_amr block] solver WARNING (not fatal) with the explicit core '
                       '(i_dycore=0): the per-level viscous CFL doubles each time level above the '
                       'deck (CFL_vis,l = 2**l * CFL_vis,0; every zone of a zoned deck is time level '
                       '0); the coarse step is folded over every leaf with each level\'s rates '
                       'scaled by 2**-l, so a viscous-bound fine level tightens the coarse step (the '
                       'fold reads the viscous rate from the coefficients every leaf holds at the '
                       'coarse step\'s start, amr_subcycle.f sc_coef_start(), the deck\'s '
                       'coefficient cadence honoured) -- keep the finest level '
                       'below the viscous crossover (the z_amr_hi window is the control), or use the '
                       'IMEX core (i_dycore=1), whose step rule drops the viscous '
                       'limit.  Subcycling COMPOSES with the implicit diffusion solve: the one '
                       'level-coupled solve over every leaf runs once per coarse step in the '
                       'level-0 tail after the '
                       'descents, no level runs a diffusion pass of its own inside its substeps, '
                       'and a non-converged solve falls back to the RKC pass over the whole '
                       'forest',
                       '[C1 check_inputs.f i_amr block] a NOTE on a zoned deck (k_interface, '
                       'issue #347): the time levels lie above the deck alone (amr_depth.f '
                       'dep_tl()), so every zone and every zone step advance on the deck clock '
                       '(a zone step is not a clock step: a coarsened zone keeps the deck dt), the '
                       'two-clock faces are (2,2) faces above the deck, and the regrid cadence '
                       'amr_regrid_int and the ghost-slope ramp amr_cf_ramp count coarse steps'],
    'z_amr_hi': ['[C1 check_inputs.f i_amr block] the band-overlap advisory '
                 '(z_amr_hi > z_iono_bot on a refined forest under the ionosphere) is a '
                 'NOTE: the ion plasma lives on the leaves, the potential is solved at base '
                 'resolution and the ion heat conduction on the leaves; it does not print '
                 'under the static leaf map (i_amr_static_map=1), which does not read the '
                 'window'],
    'i_amr_static_map': ['[C1 check_inputs.f i_amr block] the static leaf-map instrument '
                         '(issue #482): must be 0 (default, the refinement windows) or 1 (the '
                         'static spin-up reads its leaf set from amr_static_map.dat); 1 requires '
                         'i_amr=1 with amr_regrid_int=0, i_amr_spinup=1 and amr_max_level>=1',
                         '[C1 check_inputs.f i_amr block] 1 is refused when amr_static_map.dat is '
                         'absent from the run directory (checked on the root at the deck check; '
                         'a file fact the offline validator does not read)',
                         '[C1 check_inputs.f i_amr block] a NOTE when z_amr_lo, z_amr_hi, '
                         'x_amr_lo or x_amr_hi is stated beside it (the windows are not read '
                         'under the key), and a NOTE on a restart: a frame that carries the patch '
                         'forest continues on its own forest and the map is not read, a frame '
                         'without it is carved and spun up from the map',
                         '[C1 amr_adapt.f amr_map_read()] RUNTIME refusal (not deck-checkable): the '
                         'root reads the file at the first spin-up round and stops every rank, '
                         'naming the line, on a line that is not three non-negative integers, a '
                         'header that does not name the deck\'s level-0 brick (Nx/amr_bx, '
                         'Nz/amr_bz) or whose lmax exceeds amr_max_level, an entry outside its '
                         'level\'s lattice or its level outside 1..lmax, and two entries of which '
                         'one repeats or contains the other',
                         '[C1 amr_adapt.f amr_map_check()] RUNTIME refusal: the spin-up the map '
                         'asks for is run on a replicated copy of the forest before the rounds '
                         'adapt it, and a spin-up beyond amr_patch_cap stops every rank after one '
                         'located ERROR line naming the round, the leaf counts and the cap '
                         '(amr_stop.f amr_adapt_stop(), issue #467); the root '
                         'prints the leaf count, the count of spun-up leaves the map does not list '
                         '(0 for a map static_map.py wrote) and the topology CRC'],
    # issue #96: dip/declination B-field specification + b_mag plausibility
    'b_dip': ['[C1 check_inputs.f b_dip range] must be in [-90, 90] deg when given (i_ionosphere>=1); '
              '> 0 points DOWN (northern hemisphere), < 0 UP (southern)',
              '[C1 check_inputs.f b_unit block] mutually exclusive with raw b_unit_x/y/z components; '
              'set_dep_params derives b_unit_x=cos(dip)sin(decl), b_unit_y=cos(dip)cos(decl), '
              'b_unit_z=-sin(dip)'],
    'b_decl': ['[C1 check_inputs.f b_decl range] must be in [-180, 180] deg when given (i_ionosphere>=1); '
               'positive EAST of geographic north',
               '[C1 check_inputs.f b_unit block] mutually exclusive with raw b_unit_x/y/z components'],
    'b_mag': ['[C1 check_inputs.f b_mag>0] must be > 0 (tesla)',
              '[C1 check_inputs.f b_mag block] solver WARNING (not fatal): b_mag < 3.5e-5 T at '
              '|lat_ref| >= 35 deg looks equatorial-magnitude on a mid/high-latitude deck '
              '(conductivities scale with b_mag; the ALO 2.3e-5 default is ~2.4x low for NZ); '
              'b_mag > 7e-5 T exceeds the maximum Earth surface field'],
    'omega_earth': ['[C1 check_inputs.f i_coriolis block] must be nonzero when i_coriolis=1 and given '
                    '(0.0 silently disables the rotation the deck asked for; Earth: 7.2921e-5 rad/s)'],
    'i_coriolis': ['[C1 check_inputs.f i_coriolis range] must be 0 or 1: init.f arms the rotation '
                   'for ANY nonzero value but the issue #98 deviation-form counter-terms are gated '
                   '== 1, so other values would apply the force without the counter-term'],
    'z1_fade': ['[C1 check_inputs.f z1_fade block] must be > 0 on terrain + zonal-refinement decks '
                '(i_grid=2 with k_interface set): the 0.0 default fades over the whole column, '
                'making the interfaces-above-fade rule unsatisfiable (grid_metrics would abort late)'],
}

# Per-label units (only where physically meaningful and source-tied) [C1/C2].
UNITS = {
    'z0': 'm', 'z1_fade': 'm',
    'zc_damp_wind': 'm', 'zw_damp_wind': 'm',
    'lambda_x': 'm', 'lambda_y': 'm', 'lambda_z': 'm',
    'packet_cent_x': 'm', 'packet_cent_y': 'm', 'packet_cent_z': 'm',
    'packet_width_x': 'm', 'packet_width_y': 'm', 'packet_width_z': 'm',
    'w_iono_spx1': 'm', 'w_iono_spx2': 'm', 'w_iono_spy1': 'm', 'w_iono_spy2': 'm',
    't_iono_spx1': 's', 't_iono_spx2': 's', 't_iono_spy1': 's', 't_iono_spy2': 's',
    'w_spongex1': 'm', 'w_spongex2': 'm', 'w_spongey1': 'm', 'w_spongey2': 'm',
    'w_spongez1': 'm', 'w_spongez2': 'm',
    'To': 'K', 'rho_o': 'kg/m^3', 'po': 'Pa',
    'R_gas': 'J/(kg K)', 'R_earth': 'm', 'R_grav': 'm', 'vis': 'kg/(m s)', 'omega': 'rad/s',
    't_force': 's', 't_finish': 's', 't_adjust_wind': 's',
    'dt_acc': 's', 'vis_cap_nu': 'm^2/s',
    'kbg_max': 'm^2/s', 'z1_kbg': 'm', 'z2_kbg': 'm', 'w_kbg': 'm',
}

# Parameters compared as exact strings (not numerically): a binary mask whose
# leading zeros are significant. Consumed by the validator/deck-check.
STRING_EXACT = {'i_sponge', 'i_iono_sponge'}

# Machine-readable value checks (enum / min / max / forbidden), encoded from the
# solver's input validator. The validator enforces these directly -- no rule is
# re-hardcoded downstream. Only constraints the solver actually rejects are
# listed.  The two intent selectors i_wave_source and i_damp_wind carry NO
# row here: their accepted sets {0, 1} are AUTO-DERIVED from the enum_or_range
# strings and are backed by the solver's own domain refusals
# (check_inputs.f value_refusals block).  Their interdependencies live in
# required_logic.
VALUE_CHECKS = {
    'i_spline': {'enum': [1, 3]},
    'i_decomp': {'enum': [1, 2]},
    # 0 = the fixed step dt0, 1 = the adaptive step at cfl0.  Issue #313
    # withdrew the undocumented heritage value 2 ('adaptive, then capped at
    # dt0'), whose three dispatch sites are now the plain i_cfl == 1 arm, and
    # the solver refuses anything outside 0..1.
    # [C1 check_inputs.f i_cfl range]
    'i_cfl': {'enum': [0, 1]},
    'i_grid': {'enum': [1, 2]},           # [C1 check_inputs.f i_grid whitelist]
    'nrk_max': {'enum': [1, 2, 3]},
    # 0 = molecular only, 1 = the Smagorinsky-Lilly closure (issue #380),
    # 2 = the Germano dynamic model, 3 = the prognostic turbulent-kinetic-
    # energy closure (issue #407).  The three magnitudes below are read
    # at n_les=1 and n_les=3 (at 3: the magnitude authority from which
    # C_k is derived, the gate of the seed and Pr_t) and each enters the
    # eddy viscosity as a strictly positive factor, so the solver refuses
    # a non-positive value there rather than silently disabling the
    # closure or dividing by zero.  Any other n_les value is refused at
    # the deck check: it would raise the model flag in update_vis, skip
    # the molecular block and call no closure, leaving vt/kt unwritten.
    # [C1 check_inputs.f n_les range]
    'n_les': {'enum': [0, 1, 2, 3]},
    'c_smag': {'min_exclusive': 0.0},   # [C1 check_inputs.f c_smag range]
    'c_ovmix': {'min_exclusive': 0.0},  # [C1 check_inputs.f c_ovmix range]
    'pr_ovmix': {'min_exclusive': 0.0}, # [C1 check_inputs.f pr_ovmix range]
    'ri_smag': {'min_exclusive': 0.0},  # [C1 check_inputs.f ri_smag range]
    'pr_smag': {'min_exclusive': 0.0},  # [C1 check_inputs.f pr_smag range]
    # The shape constants and the seed of the n_les=3 closure (issue
    # #407), read only there: ce0_tke and cl_tke are strictly positive
    # (cl_tke divides the stable-branch dissipation rate), ce1_tke = 0 is
    # the admitted constant-C_e form and seed_tke = 0 the admitted
    # no-nucleation state (warned).
    'ce0_tke': {'min_exclusive': 0.0},  # [C1 check_inputs.f ce0_tke range]
    'ce1_tke': {'min': 0.0},            # [C1 check_inputs.f ce1_tke range]
    'cl_tke': {'min_exclusive': 0.0},   # [C1 check_inputs.f cl_tke range]
    'seed_tke': {'min': 0.0},           # [C1 check_inputs.f seed_tke range]
    # The background eddy-diffusivity profile (issue #408): i_kbg selects
    # it, its peak, edge width and Prandtl divisor are strictly positive
    # factors read only at i_kbg=1 (the ordering z2_kbg > z1_kbg is the
    # cross-field rule below).
    # [C1 check_inputs.f i_kbg block]
    'i_kbg': {'enum': [0, 1]},
    'kbg_max': {'min_exclusive': 0.0},  # [C1 check_inputs.f kbg_max range]
    'w_kbg': {'min_exclusive': 0.0},    # [C1 check_inputs.f w_kbg range]
    'pr_kbg': {'min_exclusive': 0.0},   # [C1 check_inputs.f pr_kbg range]
    # The reference pressure at z0, the deck's one anchor of the background
    # column: its reciprocal is formed, so a zero is refused beside a
    # negative.  [C1 check_inputs.f po range]
    'po': {'min_exclusive': 0},
    'iubc_x1': {'enum': [0, 1, 2, 4, 5, 6, 8, 9]},
    'iubc_x2': {'enum': [0, 1, 2, 4, 5, 6, 8, 9]},
    'iubc_y1': {'enum': [0, 1, 2, 4, 5, 6, 8, 9]},
    'iubc_y2': {'enum': [0, 1, 2, 4, 5, 6, 8, 9]},
    'iubc_z1': {'enum': [0, 1, 3, 5, 6, 7, 8, 9, 11, 23]},
    'iubc_z2': {'enum': [0, 1, 3, 4, 5, 6, 7, 8, 9, 23]},
    # The temperature column of the boundary-condition flag table: 0..9
    # plus the alias 23, with 11 velocity-only.  The deck check refuses
    # everything else on both z temperature faces, in the same
    # select-case shape as the two velocity twins above (the pinned
    # citation is on the constraint row for each key).
    'itbc_z1': {'enum': [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 23]},
    'itbc_z2': {'enum': [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 23]},
    'itbc_x1': {'enum': [0, 1, 2, 4, 5, 6, 8, 9]},
    'itbc_x2': {'enum': [0, 1, 2, 4, 5, 6, 8, 9]},
    'itbc_y1': {'enum': [0, 1, 2, 4, 5, 6, 8, 9]},
    'itbc_y2': {'enum': [0, 1, 2, 4, 5, 6, 8, 9]},
    # Packet envelope widths (issue #318): the solver refuses a NEGATIVE width
    # unconditionally; a ZERO width leaves its direction unwindowed (the
    # former forms the reciprocal of a nonzero width alone), so it is legal.
    # [C1 check_inputs.f packet_width_x range]
    'packet_width_x': {'min': 0},
    'packet_width_y': {'min': 0},
    'packet_width_z': {'min': 0},
    # The width / length params used as reciprocals (1.0/x) in the IC,
    # and background routines were an OFFLINE-ONLY group here: the
    # solver dereferenced each without a range check of its own, so this table
    # was the only place a stated zero was caught before the run.  Issue #319
    # closed that class in the solver and the group has emptied -- each such
    # key carries a check_inputs refusal now, SCOPED TO THE INTENT that forms
    # the reciprocal, and is mirrored as a CROSS_FIELD row below rather than
    # as an unconditional bound here (osc_max, whose refusal issue #903 made
    # unconditional, is a value check of its own below); an unconditional
    # bound would report a deck the run accepts as INVALID.  (Reciprocal
    # sites: neutral_ic_formers.f nic_gw_setup(), globals.f f_damp(),
    # initial_field.f noise_window block.)
    # Seeded-noise altitude window (issue #318).  ONE convention for all three
    # consumers: z_noise_cent > 0 arms the window, 0 is no window, a negative
    # centre is refused, and the width -- which the window divides by -- must
    # be positive and must be stated beside a positive centre (the promote row
    # in REQUIRED_LOGIC).  Both bounds are now solver refusals, not offline
    # tightenings.
    'z_noise_cent': {'min': 0.0},          # [C1 check_inputs.f z_noise_cent range]
    'z_noise_width': {'min_exclusive': 0},  # [C1 check_inputs.f z_noise_width range]
    # The Prandtl number divides the thermal conductivity (update_vis forms
    # kt = vis*cp/Pr) and the derived sponge cap; a non-positive value is
    # refused by the solver.
    'Pr': {'min_exclusive': 0},            # [C1 check_inputs.f Pr range]
    # IMEX dynamical core (check_inputs.f IMEX block) [C1].
    # Both step controls are magnitudes the step is formed from (dt = dt0,
    # or dt = cfl0/cfl_by_dt), so a non-positive value would advance the run
    # with a non-positive step; both are bounded unconditionally, whichever
    # i_cfl selects (developer rule R5).  Their set_labels defaults are
    # positive, so an omitted key never trips the bound.
    'dt0': {'min_exclusive': 0},           # [C1 check_inputs.f dt0 range]
    'cfl0': {'min_exclusive': 0},          # [C1 check_inputs.f cfl0 range]
    # The IMEX core (i_dycore 1) is the matrix-free theta-implicit Krylov
    # (PCG) treatment of the complete diffusion operator.  The RKC kernel is
    # INTERNAL machinery of that solve -- the terminal rung of its
    # out-of-loop solve and, through amr_rkc.f, the whole-forest fallback of
    # the forest's level-coupled implicit diffusion solve (issues
    # #357/#358) -- and is not selected from the deck; rkc_s_max is the
    # stage budget of one of its passes, an interval too stiff for it being
    # subdivided (issue #327).
    'i_dycore': {'enum': [0, 1]},
    'i_imp_lie': {'enum': [0, 1]},
    'i_imp_det_sum': {'enum': [0, 1, 2]},
    'theta_imp': {'min': 0.5, 'max': 1.0},
    'dt_acc': {'min': 0},
    # Developer rule R5: the RKC stage budget reads one key and nothing
    # else, so the solver runs it unconditionally -- outside the i_dycore
    # block -- and an explicit-core deck carrying an out-of-range value is
    # told so rather than running with it.
    'rkc_s_max': {'min': 2},                   # [C1 check_inputs.f rkc_s_max range]
    'vis_cap_nu': {'min': -1.0},           # [C1 check_inputs.f vis_cap_nu range: -1 derive / 0 off / > 0 m^2/s; intermediate negatives refused by the cross-field rule below (issue #308)]
    # issue #321: the anchoring level of the DERIVED cap, as the fraction of
    # the z2 sponge width above the base of the band (z_top - w_spongez2) at
    # which set_vis_cap reads the background's kinematic measure.  0 names the
    # base row itself (the rule issue #114 certified, reproduced bit for bit),
    # the default 0.5 the sponge midpoint, 1 the top interior row; outside
    # [0, 1] there is no level to read and the solver refuses.  A deck that
    # STATES the fraction without selecting the derive is refused too -- the
    # FORBIDDEN_WHEN row.
    # [C1 check_inputs.f vis_cap_zfrac range]
    'vis_cap_zfrac': {'min': 0, 'max': 1},
    # The grid-scale filters of issue #903: two presence switches and the
    # detector's saturation strength, refused outside (0, 1] whatever the
    # switches state (developer rule R5).
    'i_cleanse': {'enum': [0, 1]},             # [C1 check_inputs.f i_cleanse range]
    'i_scrub': {'enum': [0, 1]},               # [C1 check_inputs.f i_scrub range]
    'osc_max': {'min_exclusive': 0, 'max': 1.0},   # [C1 check_inputs.f osc_max range]
    'tol_pcg': {'min_exclusive': 0},           # [C1 check_inputs.f tol_pcg range]
    'it_pcg_max': {'min': 1},                  # [C1 check_inputs.f it_pcg_max range]
    'it_pcg_retry': {'min': 0},                # [C1 check_inputs.f it_pcg_retry range]
    'i_pcg_warm': {'enum': [0, 1, 2]},         # [C1 check_inputs.f i_pcg_warm range]
    # forest implicit-diffusion block preconditioner stage (issue #367;
    # i_amr=1 only).  i_pcg_blk is the intent switch, pcg_blk_it the
    # calibrated engagement magnitude (the measured primary iteration
    # count above which the stage engages for the rest of the run) and
    # i_pcg_diag the instrument; check_inputs also refuses each of the
    # three outside patch AMR.
    'i_pcg_blk': {'enum': [0, 1]},             # [C1 check_inputs.f i_pcg_blk range]
    'pcg_blk_it': {'min': 1},                  # [C1 check_inputs.f pcg_blk_it range]
    'i_pcg_diag': {'enum': [0, 1, 2]},         # [C1 check_inputs.f i_pcg_diag range]
    # the one Krylov potential solve (issue #386)
    'n_ipot_krylov': {'min': 4, 'max': 200},   # [C1 check_inputs.f n_ipot_krylov range]
    'w_sza_wrap': {'min': -1.0},               # [C1 check_inputs.f w_sza_wrap range: -1 auto / 0 off / > 0 m per flank; intermediate negatives refused by the solver (issue #228)]
    'q_iono_night': {'min': 0.0},              # [C1 check_inputs.f q_iono_night range: >= 0; 0 = nighttime ionization floor off (issue #239)]
    # explicit bottom-side ionization channels (issue #240); all three default
    # to the historical, bit-identical posture (mode 0 / scale 0).
    'i_iono_lya': {'enum': [0, 1]},            # [C1 check_inputs.f i_iono_lya range]
    'f_iono_qcr': {'min': 0.0},                # [C1 check_inputs.f f_iono_qcr range]
    # metal-ion species extension (issue #253); default off is the
    # historical seven-species solver, bit-identical by construction.
    'i_iono_metal': {'enum': [0, 1]},          # [C1 check_inputs.f i_iono_metal range]
    'q_iono_met': {'min': 0.0},                # [C1 check_inputs.f q_iono_met range]
    'xn_iono_met': {'min': 0.0},               # [C1 check_inputs.f xn_iono_met range]
    'h_iono_met': {'min_exclusive': 0.0},      # [C1 check_inputs.f h_iono_met range]
    # per-altitude feedback-budget profile sidecar (issue #242)
    'i_iono_wprof': {'enum': [0, 1]},          # [C1 check_inputs.f i_iono_wprof range]
    'i_restart': {'enum': [0, 1, 2]},          # [C1 check_inputs.f range; issue #73]
    # Checkpoint dump extension grammar (issue #215): the writer builds the
    # extension through a select case with NO default arm, so only these four
    # values produce a name the restart reader can rebuild (6 digits, or 5
    # digits plus a c/k/m suffix). Any other value leaves the suffix byte
    # blank and the run could never be restarted -- a solver refusal, not an
    # advisory. [C1 check_inputs.f nt_scale range]
    'nt_scale': {'enum': [1, 100, 1000, 1000000]},
    # ion-band decomposition (issues #150/#276/#281)
    # [C1 check_inputs.f i_pencil_ion block]
    'i_pencil_ion': {'enum': [0, 1]},
    'w_pencil_ion': {'min': 0.0, 'max': 100.0},
    'f_pencil_ncap': {'min': 1.0, 'max': 8.0},
    'n_pencil_zmin': {'min': 1, 'max': 8},
    'i_ipot_err_stop': {'min': 0},             # [C1 check_inputs.f i_ipot_err_stop range]
    'i_ipot_e0_file': {'enum': [0, 1]},    # [C1 check_inputs.f i_ipot_e0_file block]
    'i_ipot_topbc': {'enum': [0, 1, 2, 3]},   # [C1 check_inputs.f i_ipot_topbc range, issue #182]
    'i_ipot_fac_file': {'enum': [0, 1]},   # [C1 check_inputs.f i_ipot_fac_file range]
    'i_ipot_fac_bal': {'enum': [0, 1, 2]},   # [C1 check_inputs.f i_ipot_fac_bal range]
    'ipot_fac_tol': {'min_exclusive': 0, 'max': 1.0},   # [C1 check_inputs.f ipot_fac_tol range]
    'i_iono_floor_lock': {'enum': [0, 1]},
    'i_iono_sza': {'enum': [0, 1]},        # [C1 check_inputs.f i_iono_sza range]
    'n_iono_ref_adv': {'min': 0, 'max': 1000000},   # [C1 check_inputs.f n_iono_ref_adv range]
    'i_ipot_extrap': {'enum': [0, 1]},              # [C1 check_inputs.f i_ipot_extrap range]
    'i_iono_seed_anchor': {'enum': [0, 1, 2]},  # [C1 check_inputs.f range, issue #186]
    'z_seed_anchor': {'min': 0.0},         # [C1 check_inputs.f range, issue #186]
    'i_iono_anchor_grad': {'enum': [0, 1]},  # [C1 check_inputs.f range, issue #191]
    # promoted iono constants (2026-07 debt campaign), all > 0
    'v_lock_cap': {'min_exclusive': 0},
    'iono_toramp_z': {'min_exclusive': 0},
    'ipot_sigp_min': {'min_exclusive': 0},
    'ipot_sigh_min': {'min_exclusive': 0},
    'ipot_sig0_min': {'min_exclusive': 0},
    # patch-AMR refinement-indicator selector: 4 = the amr_ind=3 form
    # OR'd with the Phase-P ion-interest trigger (curly enum_or_range
    # form does not auto-parse, so enforce the set here). [C1 check_inputs.f]
    'amr_ind': {'enum': [1, 2, 3, 4]},
    # patch-AMR Phase-P ion-aware refinement threshold (default 0 = ion
    # term inert; check_inputs refuses < 0 and requires amr_ind=4 when > 0).
    'amr_ion_ahi': {'min': 0.0},       # [C1 check_inputs.f amr_ion_ahi range]
    # patch-AMR mechanism-#2 remedies (both default 0 = off, bitwise;
    # check_inputs also refuses a nonzero value at i_amr=0).
    'amr_rt_tol': {'min': 0.0},        # [C1 check_inputs.f amr_rt_tol range]
    'amr_cf_ramp': {'min': 0},         # [C1 check_inputs.f amr_cf_ramp range]
    # patch-AMR indicator policy (issue #360; both default 0 = off,
    # bitwise; check_inputs also refuses a nonzero value at i_amr=0, and
    # amr_bprom additionally requires the ion module).
    'amr_ema_tau': {'min': 0.0},       # [C1 check_inputs.f amr_ema_tau range]
    'amr_bprom': {'min': 0},           # [C1 check_inputs.f amr_bprom range]
    # patch-AMR P2e Berger-Oliger level subcycling (default 0 = one
    # global dt, bit-identical; check_inputs also refuses =1 at i_amr=0).
    'i_amr_subcycle': {'enum': [0, 1]},  # [C1 check_inputs.f i_amr_subcycle range]
    # patch-AMR master switch + reflux + filter p/T sync: hard enums, all
    # checked OUTSIDE the i_amr==1 block in the solver so a misuse can
    # never run silently. [C1 check_inputs.f i_amr block]
    'i_amr': {'enum': [0, 1]},           # [C1 check_inputs.f i_amr range]
    # forest conservation instrument (issue #257): diagnostic only, the
    # solution is byte-identical at either value.
    'i_amr_budget': {'enum': [0, 1]},    # [C1 check_inputs.f i_amr_budget range]
    # the ion conservation instrument of the forest-resident plasma
    # (issue #460): diagnostic only, the solution is byte-identical at
    # either value.
    'i_iono_budget': {'enum': [0, 1]},   # [C1 check_inputs.f i_iono_budget range]
    # the controls of the leaf ion vote and the partition of the
    # forest-resident plasma (issue #462), range-checked
    # unconditionally: the level cap of ion-driven refinement (default
    # 8, the identity), the amplitude gate of the vote in m^-3 (default
    # 0, the identity) and the ion-leaf weight of the two-currency
    # partition (0 installs the count partition).
    'amr_ion_lmax': {'min': 0, 'max': 8},        # [C1 check_inputs.f amr_ion_lmax range]
    'amr_ion_nmin': {'min': 0.0},                # [C1 check_inputs.f amr_ion_nmin range]
    'w_amr_ion': {'min': 0.0, 'max': 100.0},     # [C1 check_inputs.f w_amr_ion range]
    # the release hold of the leaf ion vote (issue #464): 1 (default)
    # arms it, 0 is the certificate's disarmed control posture.
    'i_amr_ion_hold': {'enum': [0, 1]},          # [C1 check_inputs.f i_amr_ion_hold range]
    # the static leaf-map instrument of the patch forest (issue #482): 1
    # reads the leaf set of the static spin-up from amr_static_map.dat.
    'i_amr_static_map': {'enum': [0, 1]},        # [C1 check_inputs.f i_amr_static_map range]
    'i_hdr_stamp': {'enum': [0, 1, 2]},  # [C1 check_inputs.f i_hdr_stamp range]
    'i_iono_ckpt_diag': {'enum': [0, 1]},  # [C1 check_inputs.f i_iono_ckpt_diag range]
    # issue #287: z window of the ion section of the checkpoint container
    'i_iono_ckpt_band': {'enum': [0, 1]},  # [C1 check_inputs.f i_iono_ckpt_band range]
    'i_sub_scale': {'enum': [-2, -1, 0, 1]},  # [C1 check_inputs.f issue #192 block]
    'i_skip_sub': {'min': 1},  # [C1 check_inputs.f issue #292 block]
    'j_skip_sub': {'min': 1},  # [C1 check_inputs.f issue #292 block]
    'k_skip_sub': {'min': 1},  # [C1 check_inputs.f issue #292 block]
    # Slice-diagnostic stream [C1 check_inputs.f slice block]
    'i_slc_scale': {'enum': [-2, -1, 0, 1]},
    'i_slc_vol': {'enum': [0, 1]},       # [C1 check_inputs.f i_slc_vol range]
    'i_slc_dev': {'enum': [0, 1]},
    'slc_field': {'enum': [0] + list(range(1, 20)) + list(range(21, 30)) + list(range(36, 41))
                  + list(range(44, 54))},
    # issue #129: per-phase wall-time profiling switch
    'i_prof': {'enum': [0, 1]},          # [C1 check_inputs.f i_prof range]
    # issue #96: dip/declination B-field angles (degrees), checked when given
    'b_dip': {'min': -90.0, 'max': 90.0},    # [C1 check_inputs.f b_dip range]
    'b_decl': {'min': -180.0, 'max': 180.0}, # [C1 check_inputs.f b_decl range]
    # issue #98 review: only 0/1 meaningful -- init.f arms fs0/fs1 for ANY
    # nonzero value but the counter-terms are gated .eq. 1
    'i_coriolis': {'enum': [0, 1]},          # [C1 check_inputs.f i_coriolis range]
}

# Params whose SOURCE default (from set_labels.f) is UNSAFE to leave to the solver in
# an authored deck. We never touch the source-derived `default` (verify_schema must keep
# matching set_labels.f); instead we (i) tighten value_checks so a present unsafe value
# is rejected, and (ii) record a SEPARATE `author_default` that gen_deck emits when the
# param is required-but-absent. Paired with a promote in REQUIRED_LOGIC so the param is
# treated as required under the condition that makes its default unsafe.
AUTHOR_DEFAULTS = {
    # 2026-07 debt campaign: the source default is the two-way configuration
    # known to fail (unbounded E-region growth at t~13 ks); check_inputs
    # rejects it at i_ionosphere=2, so gen_deck authors the production value.
    'i_iono_floor_lock': {'author_default': 1,
                          'reason': 'source default 0 is refused at i_ionosphere=2 and '
                                    'warned at =1 (E-region floor instability)'},
}

# Wide / negative-range selectors whose enum we do NOT auto-derive from the
# (doc-sourced, possibly incomplete) enum_or_range -- their legal-value set is
# uncertain and their interdependencies live in required_logic. Avoids false
# rejects.  The selectors i_wave_source and i_damp_wind are not in this set:
# each enum_or_range is the exact set of the solver's branches (0|1), backed by
# the solver's own domain refusal, so the AUTO-DERIVED enum is the accepted set.
# n_steps: the solver imposes NO range (n_steps=0 zero-step probes are legitimate
# continuation/sync gates). amr_regrid_int: the solver checks >= 0 only inside the
# i_amr==1 block (0 = static refinement only) -- mirrored in CROSS_FIELD, so no
# global value check may be auto-derived for either.
NO_AUTO_ENUM = {'n_steps', 'amr_regrid_int'}

# Cross-field VALUE constraints the solver enforces (beyond required/enum). Each is
# {when: guard expr, assert: predicate that MUST hold, message}. Evaluated against
# the deck's effective (deck-or-default) values. All [C1].
#
# A row may also carry 'present' and/or 'absent': lists of keys the DECK must
# state, or must not state, for the row to be judged at all.  They mirror the
# solver's found() idiom -- 'present' for a refusal the solver reaches only on
# a stated key (and for any assertion naming an ARRAY ELEMENT, which the
# effective-value map deliberately does not default), 'absent' for a branch the
# solver selects with .not. found().
# The zone count of a deck as the solver forms it (the contiguous nonzero
# k_interface entries from slot 1; an unstated element binds 0, which IS the
# k_interface default, so no 'present' guard is needed), the effective patch
# height, and the static-set patch count of a zoned patch forest -- zone L (0 =
# the finest) tiled by (Nx/(amr_bx*2**L)) x (rows of zone L/amr_bz) patches,
# the level-0 count without zones (issue #347).  Expressions for the rows
# below; the validator evaluates them with no builtins.
_NIF = '(' + ' + '.join(
    '(' + ' * '.join('(k_interface%d > 0)' % _j for _j in range(1, _m + 1)) + ')'
    for _m in range(1, 10)) + ')'
_AMRBZ = '(amr_bz if amr_bz != 0 else amr_bx)'
_KIF = lambda _l: ('0' if _l == 0 else 'k_interface%d' % _l)
_NSET = '(' + ' + '.join(
    '((%s >= %d) * (Nx // (amr_bx * 2**%d)) * ((((k_interface%d) if %s > %d '
    'else Nz) - %s) // %s))' % (_NIF, _l, _l, _l + 1, _NIF, _l, _KIF(_l), _AMRBZ)
    for _l in range(0, 10)) + ')'
_KEYR = '2**((42 - %s - 2*amr_max_level) // 2)' % _NIF
_AMR_BLK = ('i_amr == 1 and amr_bx >= 8 and amr_bx % 2 == 0 '
            'and (amr_bz if amr_bz != 0 else amr_bx) >= 8 '
            'and (amr_bz if amr_bz != 0 else amr_bx) % 2 == 0')

CROSS_FIELD = [
    # The gravity law of background.neutral (its #gravity line, read by
    # neutral_file.f nf_probe() before the deck check): the default law,
    # stated by no #gravity line, is GM/(R_grav+z)**2 and reads R_grav.
    # [C1 check_inputs.f R_grav block]
    {'when': "bg_law == 'default'", 'assert': 'R_grav > 1000000',
     'message': 'ERROR: the default gravity law of background.neutral (no #gravity line) '
                'derives gravity from R_grav: supply the physical radius in metres (the '
                'default 6375427.98527 puts g(0) at standard gravity).'},
    # The zero law (#gravity g0=0) is a gravity-free column: the ion seed
    # divides by g.
    # [C1 check_inputs.f zero_law block]
    {'when': "bg_law == 'zero'", 'assert': 'i_ionosphere < 1',
     'message': 'ERROR: background.neutral states the zero gravity law (#gravity g0=0) and '
                'i_ionosphere >= 1: the ion seed divides by g; state a gravity law in the '
                'file or set i_ionosphere 0.'},
    # Boundary-potential file on composite decks (issues #72/#256): the host
    # mode the old refusal keyed on is removed -- the potential solve is the
    # native composite discretization -- and what remains is a solver-side
    # backstop at ipot_alloc (in-band-ness is unknown at deck check) plus the
    # zoned-deck refusal of the top-BC drive bundle below, whose k_interface
    # half is likewise solver-enforced.  No deck-checkable rule survives here.
    # [C1 check_inputs.f]
    # volume-mean reporting band (issue #13) [C1 check_inputs.f z_tmean block]
    {'when': 'z_tmean1 != 0 or z_tmean2 != 0', 'assert': 'z_tmean2 > z_tmean1',
     'message': 'the volume-mean band needs z_tmean2 > z_tmean1 (use 0/0 for the '
                'whole-domain default)'},
    # Zoned-seam budget instrument vs patch AMR (issue #202): the
    # instrument READS the same rfx_on flux capture the AMR reflux path
    # owns (since issue #443 zone_hflux.f arms it on a zoned deck), so
    # the solver refuses the pair outright
    # [C1 check_inputs.f i_seam_budget block]
    {'when': 'i_seam_budget >= 1', 'assert': 'i_amr != 1',
     'message': 'i_seam_budget >= 1 is not supported with i_amr=1: it reads '
                'the same flux capture (rfx_on) the patch forest owns (use '
                'i_amr_budget, the forest conservation instrument, on an '
                'AMR deck)'},
    # The horizontal plane with its ghost layer: the solver counts the
    # (Nx+2)*(Ny+2) points of the padded horizontal plane in default
    # integers, so a deck whose count exceeds the largest default integer
    # (2**31 - 1) is refused.
    # [C1 check_inputs.f horizontal_plane_count block]
    {'when': 'Nx >= 1 and Ny >= 1',
     'assert': '(Nx + 2) * (Ny + 2) <= 2147483647',
     'message': '(Nx+2)*(Ny+2) points of the horizontal plane with its '
                'ghost layer above 2147483647, the largest default '
                'integer, in which the solver counts horizontal points; '
                'lower Nx or Ny'},
    # Whole-domain volume product (issue #288): a hexahedral mosaic carries
    # a large static topology per cell, so the online product is refused
    # above a fixed cell-count bar -- larger volumes are regenerated offline
    # from the checkpoint container with vel2slice.
    # [C1 check_inputs.f i_slc_vol block]
    {'when': 'i_slc_vol == 1', 'assert': 'Nx * Ny * Nz <= 8000000',
     'message': 'i_slc_vol=1 is refused above 8 million cells (Nx*Ny*Nz): '
                'regenerate whole-domain products offline from the '
                'checkpoint container with vel2slice'},
    # Sponge diffusivity cap (issue #78): the clamp region IS the z2 sponge
    # layer, so that sponge must exist -- both the z2 mask digit and a
    # positive width.  i_sponge is a positional mask carried as a string, so
    # the digit is addressed through the derived i_sponge_z2 name rather than
    # arithmetic on the mask (see _sponge_digit in validate_deck.py).
    # [C1 check_inputs.f vis_cap_nu block]
    {'when': 'vis_cap_nu != 0',
     'assert': 'i_sponge_z2 == 1 and w_spongez2 > 0',
     'message': 'vis_cap_nu /= 0 requires the upper (z2) sponge: the z2 digit '
                'of i_sponge must be 1 and w_spongez2 > 0 (the cap region is '
                'the z2 sponge layer)'},
    # issue #308: -1 derives the cap from the background (set_vis_cap); any
    # other negative value is refused.  Issue #321 moved the level the derive
    # reads from the sponge BASE ROW to the anchoring level vis_cap_zfrac
    # selects inside the z2 sponge (the base row is what zfrac 0 reads), so
    # the message names the fraction rather than the base.
    # [C1 check_inputs.f vis_cap_nu block]
    {'when': 'vis_cap_nu < 0', 'assert': 'vis_cap_nu == -1',
     'message': 'vis_cap_nu must be -1 (derive the sponge diffusivity cap from '
                'the background at the anchoring level vis_cap_zfrac selects '
                'inside the z2 sponge), 0 (no cap) or > 0 (an explicit '
                'kinematic ceiling in m^2/s)'},
    # issue #228: w_sza_wrap -1 is the AUTO request; any other negative value
    # is refused by the solver's range check.  The solver's refusal sits
    # INSIDE the i_ionosphere >= 1 section, so the mirror carries the same
    # guard: on a neutral deck the key is inert and the solver accepts it,
    # and an offline reader stricter than the solver would report a deck the
    # run accepts as INVALID.
    # [C1 check_inputs.f w_sza_wrap block]
    {'when': 'w_sza_wrap < 0 and i_ionosphere >= 1',
     'assert': 'w_sza_wrap == -1',
     'message': 'w_sza_wrap must be -1 (auto), 0 (taper off) or > 0 (metres '
                'per flank)'},
    # A fresh start on a lattice background.neutral (the array engine's 4-D
    # background): the background flux is removed, and the start forms no
    # wave source.  [C1 check_inputs.f i_backg_flux block]
    {'when': "bg_form == 'lattice' and i_restart == 0", 'assert': 'i_backg_flux == 1',
     'message': 'ERROR: i_backg_flux must be 1 (the background flux removed) on a lattice '
                'background.neutral (spatially variable winds).'},
    # [C1 check_inputs.f i_backg_flux block]
    {'when': "bg_form == 'lattice' and i_restart == 0", 'assert': 'i_wave_source != 1',
     'message': 'ERROR: a fresh start on a lattice background.neutral forms no wave source: '
                'set i_wave_source 0'},
    # --- IMEX dynamical core: combination constraints (check_inputs.f IMEX block) [C1] ---
    # i_dycore=1 requires the RK3 low-storage scheme and no full grid.
    {'when': 'i_dycore == 1', 'assert': 'nrk_max == 3',
     'message': 'the IMEX core (i_dycore=1) requires nrk_max=3'},
    {'when': 'i_dycore == 1', 'assert': 'i_full == 0',
     'message': 'the IMEX core does not support full-grid runs (i_full must be 0)'},
    # i_imp_lie (issue #352): the whole-step Lie split as the standing
    # arrangement of the Krylov diffusion solve; under i_amr=1
    # the default 0 runs the per-stage solve at the global dt (issue #347),
    # and under i_amr_subcycle=1 the solver resolves an unstated key to 1
    # (prose entry) and refuses a stated 0.
    {'when': 'i_imp_lie != 0', 'assert': 'i_dycore == 1',
     'message': 'i_imp_lie requires the IMEX core (i_dycore=1)'},
    # The i_amr=1 rule -- under i_amr_subcycle=1 a STATED i_imp_lie=0 is
    # refused and an unstated key resolves to 1 -- is keyed on
    # statedness, which the cross-field
    # evaluator (effective values) cannot express; it stays prose-only in
    # CONSTRAINTS['i_imp_lie'] by design (validate_deck accepts the deck the
    # solver then refuses with a named message).
    {'when': 'i_imp_det_sum >= 1', 'assert': 'i_dycore == 1',
     'message': 'i_imp_det_sum requires the IMEX core (i_dycore=1)'},
    # The block-ordered fold of mode 2 cuts every interior row at the patch
    # boundaries of the amr_bx x amr_bz level-0 tiling (amr_bz = 0 means
    # amr_bx), so the tiling must be exact; a zoned deck has no one tiling
    # and is refused, on the zone engine and on a zoned forest alike (the
    # refusal is read before the forest's resolution).  Under i_amr=1 an
    # unzoned deck's value is resolved to 1 (the forest has one ordered
    # fold).
    {'when': 'i_imp_det_sum == 2',
     'assert': 'amr_bx >= 1 and Nx % amr_bx == 0 and Nz % (amr_bz if amr_bz != 0 else amr_bx) == 0',
     'message': 'i_imp_det_sum=2 folds the inner products over the level-0 patch tiling: amr_bx must divide Nx and amr_bz (amr_bx when 0) must divide Nz'},
    {'when': 'i_imp_det_sum == 2', 'assert': 'k_interface1 == 0',
     'message': 'i_imp_det_sum=2 is a single-zone mode: the zones of a zoned deck carry '
                'different x extents, so one patch tiling of the interior does not exist'},
    {'when': 'i_pcg_warm != 0', 'assert': 'i_dycore == 1',
     'message': 'i_pcg_warm warm-starts the Krylov diffusion PCG and requires the IMEX core (i_dycore=1)'},
    {'when': 'i_pcg_warm != 0', 'assert': 'i_amr == 0',
     'message': 'i_pcg_warm is not composed with the patch forest (amr_krylov.f solves the diffusion over the leaf set, and the forest may regrid between steps, so a cross-step increment history is not defined per patch); set i_pcg_warm=0 under i_amr>=1'},
    # The implicit diffusion solve: off-centering margin.
    {'when': 'i_dycore == 1', 'assert': 'theta_imp >= 0.8',
     'message': 'the IMEX core (i_dycore=1) requires theta_imp >= 0.8 (1.0 recommended)'},
    # Lateral BC classes admitted by the implicit Krylov diffusion solve: ONE
    # rule for every grid class -- plain-Cartesian, terrain/full-background,
    # zoned and forest alike (issue #326, which replaced the three
    # periodic-only refusals).  The stage solve applies the lateral boundary
    # operators to the HOMOGENEOUS INCREMENT, so a code is admitted when its
    # increment image is the exact image of the code itself, which is what
    # keeps the increment operator self-adjoint; the image classes are the
    # periodic wrap (5), the mirror with the wall-normal sign override at a
    # mask-nulled wall (0) and the frozen zero of a characteristic face (8).
    # The lateral CONDUCTION face is masked by the velocity code, not by itbc,
    # so a temperature code enters the operator only through the frozen ghost
    # state (rho_inv and kt at the ghost column) the momentum operator's mixed
    # edge averages read; 0, 1, 5 and 8 are the codes the harness vehicles
    # exercised.  Temperature 4 is NOT in the set: the pairing rules force
    # iubc=4 beside it and 4 is outside the velocity set, so no deck reaches it.
    # The rule also NARROWS the plain-Cartesian single-zone class, which had
    # admitted every lateral code uncertified.
    # [C1 check_inputs.f krylov_lateral block]
    {'when': 'i_dycore == 1',
     'assert': 'iubc_x1 in (0, 5, 8) and iubc_x2 in (0, 5, 8) and '
               'iubc_y1 in (0, 5, 8) and iubc_y2 in (0, 5, 8) and '
               'itbc_x1 in (0, 1, 5, 8) and itbc_x2 in (0, 1, 5, 8) and '
               'itbc_y1 in (0, 1, 5, 8) and itbc_y2 in (0, 1, 5, 8)',
     'message': 'the implicit Krylov diffusion solve (i_dycore=1) admits the lateral '
                'velocity codes iubc_x1/x2/y1/y2 in {0, 5, 8} and the lateral temperature codes '
                'itbc_x1/x2/y1/y2 in {0, 1, 5, 8}.  These are the increment-image classes '
                'certified by the krylov_verify rungs: the periodic wrap (5), the mirror with the '
                'wall-normal override at a mask-nulled wall (0) and the frozen zero of a '
                'characteristic face (8), with the temperature code acting through the frozen '
                'ghost state (codes 0, 1, 5 and 8 exercised).  The extrapolation code 6 and the '
                'remaining codes are not certified for the exact self-adjointness of the increment '
                'operator; such a deck takes the explicit core'},
    # Two-way ionosphere requires the implicit Krylov diffusion core: the
    # feedback is a driver-level source added to a stage the diffusion
    # treatment must carry implicitly, and that is the treatment the two-way
    # envelope was certified on (production envelope theta_imp=1.0).
    {'when': 'i_ionosphere == 2', 'assert': 'i_dycore == 1',
     'message': 'two-way coupling (i_ionosphere=2) requires the implicit Krylov diffusion core '
                '(i_dycore=1); production envelope theta_imp=1.0'},
    # 2026-07 debt campaign: two-way refuses the known-to-fail defaults outright.
    {'when': 'i_ionosphere == 2', 'assert': 'i_iono_floor_lock == 1',
     'message': 'two-way coupling (i_ionosphere=2) refuses i_iono_floor_lock=0: the untreated '
                'E-region floor loop terminates daytime runs at t~13 ks (GitHub issue #125)'},
    # The companion reference is the only booking of the two-way exchange
    # (issue #1044): a zero cadence would hold it at its seed, the frozen
    # reference, so the deck check refuses it at two-way coupling.
    # [C1 check_inputs.f iono block]
    {'when': 'i_ionosphere == 2', 'assert': 'n_iono_ref_adv >= 1',
     'message': 'n_iono_ref_adv = 0 with two-way coupling (i_ionosphere=2): the exchange is '
                'booked against the companion reference, which a zero cadence would hold at '
                'its seed; set a positive cadence (1, the default, advances it every ion '
                'macro step)'},
    # The ion lateral sponge relaxes toward the companion reference on every
    # deck that arms it, one-way included (issue #1046): a zero cadence
    # would hold the sponge's target at its seed.
    # [C1 check_inputs.f iono block]
    {'when': 'i_ionosphere >= 1 and i_iono_sponge != 0',
     'assert': 'n_iono_ref_adv >= 1',
     'message': 'n_iono_ref_adv = 0 with the ion lateral sponge armed (i_iono_sponge /= 0): '
                'the sponge relaxes toward the companion reference, which a zero cadence '
                'would hold at its seed; set a positive cadence (1, the default, advances it '
                'every ion macro step)'},
    # The solar position is formed at the absolute instant from the date
    # (ionospheric_dynamics.f iono_sun_position()), so a date that is not a
    # Gregorian date would be read as another day: the solver refuses a
    # year outside 1800 to 2100 (the years for which the NOAA Solar
    # Calculator's calculation details state its series very good), a month
    # outside 1 to 12 and a day outside its month under the Gregorian leap
    # rule, inside its ionosphere section (the key is inert on a neutral deck).
    # [C1 check_inputs.f iono_date range]
    {'when': 'i_ionosphere >= 1',
     'assert': '1800 <= iono_date // 10000 <= 2100',
     'message': 'iono_date (yyyymmdd) must have a year from 1800 to 2100, the years for '
                'which the NOAA Solar Calculator states its solar position series very '
                'good'},
    # [C1 check_inputs.f iono_date range]
    {'when': 'i_ionosphere >= 1',
     'assert': '1 <= iono_date // 100 % 100 <= 12',
     'message': 'iono_date (yyyymmdd) must have a month from 1 to 12'},
    # [C1 check_inputs.f iono_date range]
    {'when': 'i_ionosphere >= 1 and 1 <= iono_date // 100 % 100 <= 12',
     'assert': '1 <= iono_date % 100 <= (31 if iono_date // 100 % 100 in '
               '(1, 3, 5, 7, 8, 10, 12) else 30 if iono_date // 100 % 100 != 2 '
               'else 29 if (iono_date // 10000 % 4 == 0 and iono_date // 10000 % 100 '
               '!= 0) or iono_date // 10000 % 400 == 0 else 28)',
     'message': 'iono_date (yyyymmdd) must name a day of its month on the Gregorian '
                'calendar (29 February only in a leap year)'},
    # ion-band decomposition cost model (issues #150/#276)
    # [C1 check_inputs.f iono block].  Zoned and unzoned decks are both
    # admitted since issue #276 (the historical zoned-deck refusal is
    # removed: the exact partitioner has the band lever the segment
    # greedy lacked on an unzoned chain).
    {'when': 'i_pencil_ion == 1', 'assert': 'i_ionosphere >= 1',
     'message': 'i_pencil_ion=1 prices ion band cells in the z-pencil partitioner and '
                'requires an ionosphere deck (i_ionosphere >= 1): a neutral deck has no '
                'band'},
    # The armed weight floor.  The objective carries the band-cell weight in
    # units of 1/1000, so a value below the milli resolution would select the
    # partition with a zero band term -- the layout the intent key exists to
    # avoid.  An absent w_pencil_ion is the resolution request (the header's
    # calibration record, else the fallback 10.0), so only an explicit
    # sub-milli weight trips this; a resolved weight is clamped at the
    # resolution site into the narrower [0.5, 100], whose floor is above this
    # stated bound because a measured band-to-cell ratio that small is a
    # measurement artifact rather than a layout the run wants.
    # [C1 check_inputs.f i_pencil_ion block]
    {'when': 'i_pencil_ion == 1', 'assert': 'w_pencil_ion >= 0.001',
     'message': 'w_pencil_ion must be >= 0.001 at i_pencil_ion=1: the layout objective '
                'carries the band-cell weight in units of 1/1000, so a smaller value '
                'selects the partition with a zero band term -- remove the key to take '
                'the resolved weight (the calibration record of the restart header, or '
                'the fallback 10.0), or set i_pencil_ion 0'},
    # per-altitude feedback-budget profile (issue #242): the z-resolved
    # (W, Q, S, D) profile the sidecar reports is assembled only by the
    # deterministic per-global-k fold, so the instrument requires it.
    # [C1 check_inputs.f i_iono_wprof block]
    {'when': 'i_iono_wprof == 1', 'assert': 'i_ipot_det_sum == 1',
     'message': 'i_iono_wprof=1 requires i_ipot_det_sum=1: the per-altitude (W, Q, S, D) '
                'budget profile written to iono_wprof.out exists only on the deterministic '
                'feedback fold; the plain allreduce path never forms it'},
    # metal-ion species extension (issue #253): the forest-resident ion
    # plasma is written for the seven-species set, so the pairing is refused
    # rather than silently mis-sized. [C1 check_inputs.f i_iono_metal block]
    {'when': 'i_iono_metal == 1', 'assert': 'i_amr == 0',
     'message': 'i_iono_metal=1 is not supported under i_amr >= 1: the patch-AMR ion '
                'hosting (amr_iono) carries the seven-species set (issue #253 scope)'},
    # [C1 check_inputs.f declination block] issue #524 withdrew the explicit
    # x-z conduction corrector under the ionosphere and issue #494 removed
    # its key.  A fully oblique field at Ny > 2 carries no rule: the y-z
    # conduction plane runs on the lattice planes of (0, b_y, b_z).
    # [C1 check_inputs.f issue #601 lattice block] the lattice of a tilted
    # field: on a periodic ion x with computational bx*bz /= 0 (the one
    # predicate ion_lattice.f il_pred(), issue #601) the ion plasma and the
    # potential solve live on the sheared lattice xi = x - (bx/bz)(z -
    # z_ref), whose columns are the field lines.  The admission refuses an
    # open ion x with bx /= 0 (the open sheared face needs cut cells, issue
    # #537) and the file-driven boundary data, per-face data of the
    # Cartesian faces, on the lattice of either shear (a periodic ion y at
    # Ny > 1 with by*bz /= 0 adds eta = y - (by/bz)(z - z_ref); an open ion
    # y is not sheared, issue #537).  A horizontal field (bz = 0 with
    # bx /= 0) has no lattice and is admitted off it -- its field line is
    # the native x row, along which the x pass conducts -- except on the
    # forest (i_amr=1), whose leaves have no x pass (issue #606); on the
    # forest at Ny > 1 a horizontal field with by /= 0 (its field lines
    # the y rows) is refused likewise, while a field with by*bz /= 0 is
    # sheared in y as on the zone engine.
    # The rules read the deck's b_unit_x/b_unit_z at rot_coords = 0; a
    # rotated deck's computational components and a b_dip/b_decl deck's
    # derived ones are solver-enforced.  The solver forms the class after
    # input_processing.f b_field_comp() sets each normalized component
    # with |b_c| <= 16 eps |b| to exactly 0, so a deck b_unit_x within
    # 16 eps |b| of zero, which the rule below refuses, the solver admits
    # at an open ion x (the rule is the stricter of the two), and a deck
    # b_unit_z within 16 eps |b| of zero with b_unit_x /= 0, or with
    # b_unit_y /= 0 at Ny > 1, which the i_amr rule admits, the solver
    # refuses as a horizontal field on the forest (the solver is the
    # stricter there).
    {'when': 'i_ionosphere >= 1 and i_iono_bc_x == 1 and rot_coords == 0',
     'assert': 'b_unit_x == 0',
     'message': 'an open ion x (i_iono_bc_x 1) with computational bx /= 0 is refused under '
                'the ionosphere: the ion plasma of a field tilted in x lives on the sheared '
                'lattice of the field lines, whose open x face needs cut cells that are not '
                'built (issue #537); use a periodic ion x (i_iono_bc_x 0) or bx = 0'},
    {'when': 'i_ionosphere >= 1 and i_amr == 1 and rot_coords == 0 '
             'and b_unit_z == 0',
     'assert': 'b_unit_x == 0 and (b_unit_y == 0 or Ny == 1)',
     'message': 'i_amr=1 with the ionosphere refuses a horizontal field (b_unit_z = 0 with '
                'computational bx /= 0, or by /= 0 at Ny>1): its field lines are the x or y '
                'rows, along which the leaves of the forest-resident plasma have no '
                'conduction pass (the leaf row tree lines, issue #606)'},
    {'when': 'i_ionosphere >= 1 and i_iono_bc_x == 0 and rot_coords == 0 '
             'and b_unit_x * b_unit_z != 0',
     'assert': 'i_ipot_bc_file != 1 and i_ipot_topbc < 2 and '
               'i_ipot_fac_file != 1',
     'message': 'the file-driven boundary potentials or currents (i_ipot_bc_file 1, '
                'i_ipot_topbc 2/3, i_ipot_fac_file 1) are not served on the sheared '
                'lattice of a tilted field (computational bx*bz /= 0 with a periodic ion '
                'x, issue #525): the per-face data are not interpolated onto the '
                'lattice rows'},
    {'when': 'i_ionosphere >= 1 and i_iono_bc_y == 0 and Ny > 1 and rot_coords == 0 '
             'and b_unit_y * b_unit_z != 0',
     'assert': 'i_ipot_bc_file != 1 and i_ipot_topbc < 2 and '
               'i_ipot_fac_file != 1',
     'message': 'the file-driven boundary potentials or currents (i_ipot_bc_file 1, '
                'i_ipot_topbc 2/3, i_ipot_fac_file 1) are not served on the sheared '
                'lattice of a tilted field (computational by*bz /= 0 with a periodic ion '
                'y at Ny > 1, issue #525): the per-face data are not interpolated onto '
                'the lattice rows'},
    # [C1 check_inputs.f iono neutral-x closure block] issue #203: the neutral
    # lateral x closure under the ionosphere.  Periodic (5) everywhere; open
    # characteristic (8) on the unzoned plain-Cartesian class only.  The
    # k_interface part of the class predicate is solver-enforced (array
    # elements are invisible to cross_field_constraints).
    {'when': 'i_ionosphere >= 1',
     'assert': '(iubc_x1 == 5 and iubc_x2 == 5) or (iubc_x1 == 8 and iubc_x2 == 8)',
     'message': 'i_ionosphere admits periodic neutral x BCs (iubc_x1/x2 = 5) on every '
                'class and open characteristic faces (iubc_x1/x2 = 8) on the unzoned '
                'plain-Cartesian class; no other x closure is supported. The ion lateral '
                'closure is selected separately by i_iono_bc_x'},
    {'when': 'i_ionosphere >= 1 and iubc_x1 == 8',
     'assert': 'itbc_x1 == 8 and itbc_x2 == 8',
     'message': 'open neutral x laterals (iubc_x1/x2 = 8) require the matching '
                'characteristic temperature faces (itbc_x1/x2 = 8)'},
    {'when': 'i_ionosphere >= 1 and iubc_x1 == 8', 'assert': 'i_iono_bc_x == 1',
     'message': 'open neutral x laterals (iubc_x1/x2 = 8) require the open ion x transport '
                'closure (i_iono_bc_x = 1): a periodic ion band behind open neutral faces '
                'would advect plasma across a wrap seam the neutrals no longer have'},
    {'when': 'i_ionosphere >= 1 and iubc_x1 == 8',
     'assert': "i_grid == 1 and bg_form != 'lattice' and i_full == 0 and Ny == 1 and i_amr == 0",
     'message': 'open neutral x laterals (iubc_x1/x2 = 8) with i_ionosphere >= 1 are '
                'certified for the unzoned plain-Cartesian class only: i_grid=1, '
                'a column background.neutral, i_full=0, no k_interface (solver-enforced), Ny=1, no AMR. '
                'The zoned in-band transfer and the composite interface closure assemble on '
                'the periodic x wrap; the terrain, Cartesian-4D, full-grid, 3-D and AMR '
                'members have no vehicle yet.  Use iubc_x1/x2 = 5 with the '
                'interior mean-state closure (tau_mean_fac) on those classes'},
    # [C1 check_inputs.f tau_mean_fac block] issue #203: the interior mean-state
    # closure consumes the derived xL/cs(z) timescale, which only the tau_open
    # initialization allocates.
    {'when': 'tau_mean_fac != 0',
     'assert': 'i_ionosphere >= 1 or i_tau_open_neutral == 1',
     'message': 'tau_mean_fac /= 0 needs the derived xL/cs(z) timescale profile: set '
                'i_ionosphere >= 1, or i_tau_open_neutral = 1 on a neutral deck'},
    # M-E #95: the AMR slab host's photo pass has no per-column decode gate yet.
    # issue #17: the background-E amplitude-map channel is refused under AMR
    # (the forest-hosted ion coupling does not exercise it).  The solver's
    # refusal lives inside the i_ionosphere>=1 block -- on a neutral deck the
    # flag is inert (warning only) -- so the rule carries the same guard.
    # [C1 check_inputs.f i_ipot_e0_file block]
    {'when': 'i_ipot_e0_file == 1 and i_ionosphere >= 1', 'assert': 'i_amr == 0',
     'message': 'i_ipot_e0_file=1 is refused under i_amr >= 1: the forest-hosted ion '
                'coupling does not exercise the background-E map channel'},
    # issue #182: the top-BC drive bundle.  The zoned (k_interface) refusal is
    # solver-enforced only: array elements are invisible to
    # cross_field_constraints.  [C1 check_inputs.f top-BC drive bundle block]
    {'when': 'i_ipot_topbc == 3 and i_ionosphere >= 1',
     'assert': 'i_ipot_fac_file == 1',
     'message': 'i_ipot_topbc=3 (prescribed top FAC) requires i_ipot_fac_file=1 with a '
                'top face declared in fac.iono'},
    {'when': '(i_ipot_topbc >= 2 or i_ipot_fac_file == 1) and i_ionosphere >= 1',
     'assert': 'i_amr == 0',
     'message': 'the top-BC drive bundle (i_ipot_topbc >= 2 or i_ipot_fac_file = 1) is '
                'refused under i_amr >= 1'},
    # y-direction inflow/outflow needs a resolved y direction.
    {'when': 'iubc_y1 == 4 or iubc_y2 == 4', 'assert': 'Ny > 1',
     'message': 'iubc_y=4 (inflow/outflow) requires Ny > 1'},
    # --- surface forcing (check_inputs.f iubc_z1==11 block) [C1, issue #41;
    #     hosting: issues #45/#131; channels: issue #47] ---
    {'when': 'iubc_z1 == 11', 'assert': 'i_full != 1',
     'message': 'iubc_z1=11 (surface forcing) has no provider on the full-grid '
                '(i_full=1) flux path'},
    {'when': 'iubc_z1 == 11', 'assert': 'i_amr == 0',
     'message': 'iubc_z1=11 is not hosted on the AMR forest (issue #46)'},
    {'when': 'iubc_z1 == 11', 'assert': '(i_sponge // 10) % 10 == 0',
     'message': 'iubc_z1=11 with a bottom sponge (z1 digit of i_sponge) would relax the forced '
                'rows back toward the background -- disable the z1 sponge'},
    # issue #78: update_vis re-derives the cap band from the closed-form z2 sponge
    # row test, which the full-grid class does not use (set_sponge takes the
    # mid-line arc-length path there).
    # [C1 check_inputs.f vis_cap_nu block]
    {'when': 'vis_cap_nu != 0', 'assert': 'i_full != 1',
     'message': 'vis_cap_nu /= 0 is not supported on the full-grid class '
                '(i_full=1): the cap band derives its rows from the closed-form z2 sponge '
                'path, which that class does not use (issue #78)'},
    # issue #219: i_full=1 is supported on both grid classes
    # (restore_hydrostat_r0 and bak_balance_resid cover the metrics0/rhs0
    # flux path over the k_bal_top band).  The i_grid
    # whitelist itself is a VALUE_CHECKS enum.  The remaining solver-side
    # refusal -- i_full=1 on a zoned deck (on a lattice the full-grid
    # restore recomputes the density from a LATERAL metric divergence, so
    # it would need the interface plane lateral ghost columns re-derived
    # against the neighbour zone metrics, which the issue #226 rhs3
    # interface ghost fill does not cover, and no zoned full-grid class
    # is certified) -- keys on the k_interface ARRAY, which the cross-field DSL cannot
    # test (see the k_interface entry); it is enforced at solver deck
    # check and hand-mirrored in validate_deck.py
    # (check_full_grid_zoned).  [C1 check_inputs.f i_full block]
    # AMR: the forest mirrors the rhs1/rhs3 kernels only and provisions no
    # per-patch rhs0 metrics or workspace.  [C1 check_inputs.f i_amr block,
    # issue #219]
    {'when': 'i_amr == 1', 'assert': 'i_full == 0',
     'message': 'i_amr=1 does not support the full-grid class (i_full=1): the '
                'forest mirrors the rhs1/rhs3 kernels only and provisions no '
                'per-patch rhs0 metrics or workspace (issue #219)'},
    {'when': 'iubc_z1 == 11', 'assert': 'itbc_z1 == 0 or itbc_z1 == 1 or itbc_z1 == 6',
     'message': 'iubc_z1=11 supports itbc_z1 = 0, 1, or 6 only'},
    # --- patch-AMR Phase-P ion-aware refinement (check_inputs.f i_amr block) [C1] ---
    # amr_ind=4 reads the electron density, so it needs an active ionosphere;
    # a positive ion-interest threshold is only read in the amr_ind=4 branch.
    {'when': 'i_amr == 1 and amr_ind == 4', 'assert': 'i_ionosphere >= 1',
     'message': 'amr_ind=4 (ion-aware refinement) requires the ion module '
                '(i_ionosphere >= 1): the ion-interest field is derived from the electron density'},
    {'when': 'i_amr == 1 and amr_ion_ahi > 0', 'assert': 'amr_ind == 4',
     'message': 'amr_ion_ahi > 0 requires amr_ind=4 (the ion-interest refine trigger '
                'is read only in the amr_ind=4 tagging branch)'},
    # --- patch-AMR runtime envelope (check_inputs.f i_amr block, Phase-K widened) [C1] ---
    # Meaningless-without-AMR pairings: the solver checks these OUTSIDE the
    # i_amr==1 block so an i_amr=0 misuse can never run silently.
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr_budget == 1', 'assert': 'i_amr == 1',
     'message': 'i_amr_budget=1 requires i_amr=1 (the instrument measures the '
                'coarse-fine face-flux mismatch of the patch forest; on a non-AMR '
                'deck use i_seam_budget)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr_subcycle == 1', 'assert': 'i_amr == 1',
     'message': 'i_amr_subcycle=1 requires i_amr=1 (level subcycling is meaningless '
                'without patch AMR)'},
    # The ion conservation instrument (issue #460) books the integrals of
    # the leaves' ion plasma, so it needs the forest under the ionosphere.
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_iono_budget == 1', 'assert': 'i_amr == 1 and i_ionosphere >= 1',
     'message': 'i_iono_budget=1 requires i_amr=1 with i_ionosphere>=1 (the instrument '
                'books the ion integrals of the leaves of the patch forest)'},
    # The static leaf-map instrument (issue #482) sets the leaves of the
    # static spin-up, so it needs a refined forest spun up statically and
    # never regridded.  The presence of amr_static_map.dat, which the solver
    # also refuses when absent, is a file fact the offline validator does not
    # read (CONSTRAINTS prose).
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr_static_map == 1',
     'assert': 'i_amr == 1 and amr_regrid_int == 0 and i_amr_spinup == 1 and '
               'amr_max_level >= 1',
     'message': 'i_amr_static_map=1 requires i_amr=1 with amr_regrid_int=0, '
                'i_amr_spinup=1 and amr_max_level>=1 (the map sets the leaves of the '
                'static spin-up of a refined patch forest)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'amr_rt_tol > 0', 'assert': 'i_amr == 1',
     'message': 'amr_rt_tol > 0 requires i_amr=1 (the release veto is meaningless '
                'without patch AMR)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'amr_cf_ramp > 0', 'assert': 'i_amr == 1',
     'message': 'amr_cf_ramp > 0 requires i_amr=1 (the C-F ghost slope ramp is '
                'meaningless without patch AMR)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'amr_ema_tau > 0', 'assert': 'i_amr == 1',
     'message': 'amr_ema_tau > 0 requires i_amr=1 (the indicator memory is '
                'meaningless without patch AMR)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'amr_bprom > 0', 'assert': 'i_amr == 1',
     'message': 'amr_bprom > 0 requires i_amr=1 (the field-aligned tag promotion '
                'is meaningless without patch AMR)'},
    # The block stage of the forest implicit-diffusion preconditioner
    # (issue #367) is forest-only machinery: the base solver's slab carries
    # no patch partition to block on.  The two switches are refused on
    # their VALUE (their defaults are the inert ones) and the calibrated
    # magnitude pcg_blk_it on its STATEMENT (a FORBIDDEN_WHEN row).
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_pcg_blk != 1', 'assert': 'i_amr == 1',
     'message': 'i_pcg_blk/=1 requires i_amr=1 (the per-patch block '
                'preconditioner stage is forest-only machinery; the base solver '
                'has none)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_pcg_diag > 0', 'assert': 'i_amr == 1 or i_ionosphere >= 1',
     'message': 'i_pcg_diag > 0 requires i_amr=1 or i_ionosphere>=1 (it instruments the '
                'forest implicit-diffusion solve and the electrostatic potential solve)'},
    # The promotion direction is the ion module's normalized geomagnetic
    # unit vector, and the band it acts in exists only there.
    # [C1 check_inputs.f i_amr block]
    {'when': 'amr_bprom > 0', 'assert': 'i_ionosphere >= 1',
     'message': 'amr_bprom > 0 requires i_ionosphere>=1 (the promotion direction '
                'is the geomagnetic unit vector the ion module normalizes)'},
    # [C1 check_inputs.f i_amr block] two-way ionosphere under AMR:
    # admitted only on the forest-hosted IMEX core -- one level-coupled
    # implicit diffusion solve over every leaf (amr_krylov.f), the
    # coarse-fine faces closed inside the operator, with the whole-forest
    # RKC pass (amr_rkc.f) as its only fallback (issues #357/#358).
    {'when': 'i_amr == 1 and i_ionosphere == 2',
     'assert': 'i_dycore == 1',
     'message': 'i_amr=1 two-way ionosphere (i_ionosphere=2) requires the forest-hosted '
                "IMEX core: i_dycore=1 (the forest's one implicit "
                'diffusion arrangement)'},
    # The forest-resident ion plasma (issue #458, the forest's one ion
    # path under the ionosphere): the
    # classes the leaves do not host yet, each naming the record that
    # lifts it -- the open ion y at Ny > 1 (the leaves carry no y-z
    # plane, issue #537), the held leaf sources (issue #644), the open
    # ion x at the domain-edge windows (issue #645) and the per-leaf ion
    # sponge (issue #646).  At Ny > 1 on a periodic ion y the plasma is
    # hosted on every y block of the forest (issue #640).
    # A refined forest is admitted since
    # the ion coarse-fine faces and the ion regrid transfer (issue #461),
    # and a restart since the forest ion checkpoint (issue #460); the
    # restart's frame-dependent refusals are run-time refusals of the
    # reader and of the arm of the ion group.
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and i_ionosphere >= 1 and Ny > 1',
     'assert': 'i_iono_bc_y == 0',
     'message': 'i_amr=1 with the ionosphere refuses i_iono_bc_y/=0 at Ny>1: the leaves carry '
                'no y-z plane; the open ion y runs on the slab engine (i_amr=0, issue #537)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and i_ionosphere >= 1', 'assert': 'n_skip_iono <= 1',
     'message': 'i_amr=1 with the ionosphere refuses n_skip_iono>1: the leaf sources are not '
                'held across skipped neutral steps (issue #644)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and i_ionosphere >= 1', 'assert': 'i_iono_bc_x != 1',
     'message': 'i_amr=1 with the ionosphere refuses i_iono_bc_x=1: the open ion x faces '
                'clamp and book the export ledger at every x line end, not at the domain edge '
                'windows alone (issue #645)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and i_ionosphere >= 1', 'assert': 'i_iono_sponge == 0',
     'message': 'i_amr=1 with the ionosphere refuses i_iono_sponge/=0: the ion lateral sponge '
                'holds no per-leaf reference or sink ledger (issue #646)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'i_tau_open_neutral != 1',
     'message': 'i_amr=1 does not support the neutral tau_open relaxation '
                '(i_tau_open_neutral=1): its x-mean column profiles are not AMR-aware'},
    # [C1 check_inputs.f i_amr block] the forest's y blocks (issue #640):
    # n_pencil_y blocks, each one replicated x-z tree; one block at Ny=1.
    {'when': 'i_amr == 1 and Ny == 1', 'assert': 'n_pencil_y == 1',
     'message': 'i_amr=1 at Ny=1 holds one y block (n_pencil_y=1)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and Ny > 1', 'assert': 'n_pencil_y >= 1 and '
                                               'Ny % n_pencil_y == 0 and '
                                               'Ny >= 2*n_pencil_y',
     'message': 'i_amr=1 y blocks: n_pencil_y must divide Ny and leave at least two '
                'planes per block (Ny >= 2*n_pencil_y)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'Ny != 2',
     'message': "i_amr=1 refuses Ny=2: one y block's periodic y ghost planes would be "
                'its own two interior planes, and two blocks would hold one plane each; '
                'use Ny=1 (2-D) or Ny>=3'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and Ny >= 3', 'assert': 'iubc_y1 == 5 and iubc_y2 == 5',
     'message': 'i_amr=1 supports periodic y only (iubc_y1=iubc_y2=5) for Ny>=3 in v1; '
                'open/sponge/inflow y is a later extension'},
    # [C1 check_inputs.f i_amr block] the forest is built with a
    # NON-PERIODIC z topology: amr_driver.f amr_load_forest() passes
    # pz = 0 to forest_init_brick while the x and y periodicity flags it passes
    # follow iubc_x1 and iubc_y1, so a deck stating a periodic z
    # condition would run that condition on a forest whose bottom and
    # top base faces carry no wrap neighbour.
    {'when': 'i_amr == 1', 'assert': 'iubc_z1 != 5 and iubc_z2 != 5',
     'message': 'i_amr=1 requires non-periodic z: the patch forest is built with a '
                'non-periodic z topology, so a periodic z condition (iubc_z1/z2=5) '
                'would run on an inconsistent forest topology'},
    # [C1 check_inputs.f i_dm_avg refusals, issue #93]
    {'when': 'n_les == 2', 'assert': 'i_dm_avg in (0, 1, 2, 3, 12)',
     'message': 'i_dm_avg=13 (local volume average) is refused as unimplemented, and any '
                'value outside {0,1,2,3,12} is range-refused (issue #93: 13 previously '
                'passed the deck check and silently left vt/kt/qt untouched)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'n_les != 1',
     'message': 'i_amr=1 does not support the Smagorinsky-Lilly closure (n_les=1): its '
                'ghost completion and its engagement instrument are world collectives '
                'taken once per call, which the per-patch viscosity stage would enter '
                'once per local patch'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'n_les != 2',
     'message': 'i_amr=1 does not support the dynamic LES model (n_les=2): its planar '
                'averages are not AMR-aware'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'n_les != 3',
     'message': 'i_amr=1 does not support the prognostic TKE closure (n_les=3): the patch '
                'loop evaluates no e-row transport and the closure\'s instruments are world '
                'collectives taken once per call'},
    # The energy-budget statistics on the forest (issue #462): rhs1 reduces
    # them over the zone communicator at each first-stage call, and the
    # forest calls rhs1 once per local patch, a rank-dependent count.  The
    # solver refuses the value that survives the Cartesian-only reset of
    # i_e_stats (every other grid class is set to 0 with a warning), hence
    # the grid term of the guard.  [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and i_grid == 1', 'assert': 'i_e_stats != 1',
     'message': 'i_amr=1 does not support the energy-budget statistics (i_e_stats=1): '
                'rhs1 reduces them at each first-stage call, and the forest calls it once '
                'per local patch, a rank-dependent count'},
    # The prognostic turbulent-kinetic-energy closure (n_les=3, issue #407):
    # the cadence its frozen kinematics require and the classes it is not
    # hosted on.  Its four shape keys are the VALUE_CHECKS rows above.
    # [C1 check_inputs.f n_les block]
    {'when': 'n_les == 3', 'assert': 'n_skip_model == 1',
     'message': 'n_les=3 requires n_skip_model=1: the closure freezes the strain and '
                'stratification of every step at its rebuild and its sources read them at '
                'every stage'},
    # [C1 check_inputs.f n_les block]
    {'when': 'n_les == 3', 'assert': 'i_full != 1',
     'message': 'n_les=3 is not hosted on the full-grid flux path (i_full=1): the '
                'e-row transport kernel exists on the Cartesian and terrain-following paths '
                'alone'},
    # [C1 check_inputs.f n_les block]
    {'when': 'n_les == 3', 'assert': 'iubc_z1 != 11',
     'message': 'n_les=3 with iubc_z1=11: the forced bottom carries no provider for the '
                'turbulent-kinetic-energy ground-face flux'},
    # [C1 check_inputs.f n_les block]
    {'when': 'n_les == 3', 'assert': 'iubc_z1 != 5 and iubc_z2 != 5',
     'message': 'n_les=3 with periodic z (iubc_z1 or iubc_z2 = 5): the eddy-part ghost '
                'completion of the closures mirrors the coefficient at the vertical boundary '
                'rows (a wall), so the e row would not diffuse across the seam'},
    # The deviation convention of the diffusive terms (issue #417): mode 2
    # (the instantaneous planar mean) is formed by the one-dimensional-
    # background flux path alone; the full-background classes act on the
    # deviation from the prescribed background at mode 1 and, with the
    # register live (i_backg_flux=1), at mode 0 as well -- one rule
    # (set_class_flags) for the face-normal and the edge terms of every
    # path.  The {0,1,2} range refusal of the same block is carried by the
    # enum of the two keys.
    # [C1 check_inputs.f i_diff_mean block]
    {'when': 'i_dycore >= 1',
     'assert': 'i_diff_meanU != 2 and i_diff_meanT != 2',
     'message': 'i_diff_meanU/T=2 (the instantaneous planar mean as the diffusion '
                'reference) is not formed by the implicit diffusion operator of the IMEX '
                'core (i_dycore=1): use mode 1 (the deviation from the '
                'background)'},
    # [C1 check_inputs.f i_diff_mean block]
    {'when': "i_grid == 2 or bg_form == 'lattice' or i_full == 1",
     'assert': 'i_diff_meanU != 2 and i_diff_meanT != 2',
     'message': 'i_diff_meanU/T=2 (the instantaneous planar mean as the diffusion '
                'reference) is formed on the one-dimensional-background path only: the '
                'full-background flux assemblies (terrain mesh, lattice background, full grid) act '
                'on the deviation from the prescribed background at i_diff_meanU/T=1'},
    # The convective mixing of resolved overturning layers (issue #418):
    # its two magnitudes are positive, it acts on the deviation from the
    # prescribed background (the i_kbg convention rule); the patch forest
    # is admitted at every level (issue #347: the layer depth the run scan
    # of the forest's own z lines, the background-part face flux carried
    # single-valued at a coarse-fine z face) but a refined forest under
    # level subcycling is refused, and so is a dynamic refined forest off
    # the unit coefficient cadence (the closure's family is formed on that
    # cadence alone).
    # [C1 check_inputs.f i_ovmix block]
    {'when': 'i_ovmix == 1', 'assert': 'c_ovmix > 0',
     'message': 'c_ovmix (mixing-length fraction of the unstable layer depth) must be > 0 '
                'when i_ovmix=1'},
    # [C1 check_inputs.f i_ovmix block]
    {'when': 'i_ovmix == 1', 'assert': 'pr_ovmix > 0',
     'message': 'pr_ovmix (turbulent Prandtl number of the overturning mixing) must be > 0 '
                'when i_ovmix=1'},
    # [C1 check_inputs.f i_ovmix block]
    {'when': 'i_ovmix == 1 and i_amr == 1 and amr_max_level >= 1',
     'assert': 'i_amr_subcycle != 1',
     'message': 'i_ovmix=1 on a refined patch forest refuses level subcycling '
                '(i_amr_subcycle=1): the closure\'s layer depth is one column statement over '
                'every leaf and the background part of its flux one carried face flux, both on '
                'one clock, while a leaf above the deck advances on its own; set '
                'i_amr_subcycle 0 or amr_max_level 0'},
    # [C1 check_inputs.f i_ovmix block]
    {'when': 'i_ovmix == 1 and i_amr == 1 and amr_max_level >= 1 and amr_regrid_int > 0',
     'assert': 'n_skip_mol <= 1 and (n_les == 0 or n_skip_model <= 1)',
     'message': 'i_ovmix=1 on a dynamic refined forest refuses a coefficient cadence above 1 '
                '(n_skip_mol > 1, or n_skip_model > 1 with n_les /= 0): the closure\'s family '
                'is formed only by overturning_forest.f ov_forest_rebuild() on that cadence, so '
                'a leaf born at a regrid would carry a stale family until the next rebuild '
                '(issue #572); set '
                'n_skip_mol 1 (and n_skip_model 1) or use a static forest (amr_regrid_int 0)'},
    # [C1 check_inputs.f i_ovmix block]
    {'when': 'i_ovmix == 1', 'assert': 'iubc_z1 != 5 and iubc_z2 != 5',
     'message': 'i_ovmix=1 requires non-periodic z: the unstable-layer chain runs from '
                'the bottom boundary to the top of each zone'},
    # [C1 check_inputs.f i_ovmix block]
    {'when': 'i_ovmix == 1', 'assert': 'i_diff_meanU != 2 and i_diff_meanT != 2',
     'message': 'i_ovmix=1 refuses i_diff_meanU/T=2: the field the closure would mix is the '
                'deviation from the instantaneous planar mean, not from a deck-reproducible '
                'background'},
    # [C1 check_inputs.f i_ovmix block]
    {'when': 'i_ovmix == 1',
     'assert': "(i_diff_meanU == 1 or ((i_grid == 2 or bg_form == 'lattice' or i_full == 1) and "
               "i_backg_flux == 1)) and (i_diff_meanT == 1 or "
               "((i_grid == 2 or bg_form == 'lattice' or i_full == 1) and "
               "i_backg_flux == 1))",
     'message': 'i_ovmix=1 requires the deviation convention of the flux assembly -- '
                'i_diff_meanU=1 and i_diff_meanT=1 (or i_backg_flux=1 on a full-background '
                'deck): the closure mixes the deviation from the prescribed background'},
    # The background eddy-diffusivity profile (issue #408): the two
    # half-value heights must be ordered, and the profile is defined as
    # acting on the deviation from the prescribed background, the
    # i_diff_meanU/T = 1 convention of the flux assembly.
    # [C1 check_inputs.f i_kbg block]
    {'when': 'i_kbg == 1', 'assert': 'z2_kbg > z1_kbg',
     'message': 'z2_kbg must exceed z1_kbg (the upper and lower half-value heights of '
                'the background eddy-diffusivity layer, m) when i_kbg=1'},
    # [C1 check_inputs.f i_kbg block]
    {'when': 'i_kbg == 1', 'assert': 'i_diff_meanU != 2 and i_diff_meanT != 2',
     'message': 'i_kbg=1 refuses i_diff_meanU/T=2: the field the profile would attenuate '
                'is the deviation from the instantaneous planar mean, not from a '
                'deck-reproducible background'},
    # [C1 check_inputs.f i_kbg block]
    {'when': 'i_kbg == 1',
     'assert': "(i_diff_meanU == 1 or ((i_grid == 2 or bg_form == 'lattice' or i_full == 1) and "
               "i_backg_flux == 1)) and (i_diff_meanT == 1 or "
               "((i_grid == 2 or bg_form == 'lattice' or i_full == 1) and "
               "i_backg_flux == 1))",
     'message': 'i_kbg=1 requires the deviation convention of the flux assembly -- '
                'i_diff_meanU=1 and i_diff_meanT=1 (or i_backg_flux=1 on a full-background '
                'deck): the profile acts on the deviation from the prescribed background'},
    # [C1 check_inputs.f i_kbg block]
    {'when': 'i_kbg == 1 and i_amr == 1', 'assert': "i_grid == 2 or bg_form == 'lattice'",
     'message': 'i_kbg=1 is not admitted on the pure Cartesian forest (i_amr=1, i_grid=1, '
                'no lattice background.neutral): the deviation convention the profile requires is not '
                'patch-aware on the rhs1 path'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'i_noise == 0',
     'message': 'i_amr=1 does not support i_noise (rank-sequenced noise is not '
                'reproducible on a dynamic forest)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'amr_nquiet >= 1',
     'message': 'amr_nquiet must be >= 1 (1 = release immediately)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 't_amr_start >= 0',
     'message': 't_amr_start must be >= 0'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1',
     'assert': 'i_amr_spinup == 0 or i_amr_spinup == 1 or i_amr_spinup == 2',
     'message': 'i_amr_spinup must be 0, 1 or 2'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': '0 <= amr_rho_exp <= 1',
     'message': 'amr_rho_exp (density-impact exponent for amr_ind=3) must be in [0, 1]'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and i_amr_spinup == 0', 'assert': 'amr_regrid_int > 0',
     'message': 'i_amr_spinup=0 (no static pre-refinement) requires amr_regrid_int > 0, '
                'or nothing ever refines'},
    # [C1 check_inputs.f i_amr block] the initial hierarchy (issue #506)
    {'when': 'i_amr == 1 and i_amr_spinup == 2',
     'assert': 'amr_regrid_int > 0 and amr_max_level >= 1',
     'message': 'i_amr_spinup=2 (the initial hierarchy of a fresh dynamic start) requires '
                'amr_regrid_int > 0 and amr_max_level >= 1'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'i_diff_meanT != 2 and i_diff_meanU != 2',
     'message': 'i_amr=1 supports i_diff_meanT/U = 0 or 1 only (mode 2 computes '
                'instantaneous planar means)'},
    # [C1 check_inputs.f i_amr block] rhs1 keeps a process-wide xy_mean profile
    # seeded from the FIRST patch's window; the consuming deck class is refused.
    {'when': "i_amr == 1 and i_grid == 1 and bg_form != 'lattice'",
     'assert': 'i_backg_flux != 1 and i_diff_meanT != 1 and i_diff_meanU != 1',
     'message': 'i_amr=1 on a pure Cartesian deck (i_grid=1, no lattice background.neutral) does not '
                'support i_backg_flux=1 or i_diff_meanT/U=1 yet (rhs1 xy_mean is not '
                'patch-aware; issue #786)'},
    # [C1 check_inputs.f i_amr block] the forest ramp evaluates every patch
    # background from the class's master (amr_regen.f regen_background_at())
    # and re-bases the state by the base routine's per-cell rule
    # (amr_driver.f amr_wind_ramp()); the masters and the per-patch
    # background exist on the full-background classes only, and the base
    # adjust_winds' plain-Cartesian 1-D-profile branch has no forest
    # evaluator.  Under i_amr=1 the
    # full-background classes are exactly i_grid=2 and the lattice (i_full=1
    # is refused), which is how the solver states the rule.
    {'when': 'i_amr == 1 and i_damp_wind == 1', 'assert': "i_grid == 2 or bg_form == 'lattice'",
     'message': 'ERROR: i_amr=1 with the wind ramp (i_damp_wind 1) requires a full-background '
                'deck: set i_grid=2 (terrain) or stage a lattice background.neutral.  The '
                'forest ramp reads the per-patch background, which is allocated on those '
                'classes only.'},
    # [C1 wall_ladder.f wl_load()] RUNTIME refusals at the load, mirrored
    # where the deck alone decides them (issue #928): on the wall-live
    # class (wall_ladder.f wl_live(): the deck's i_grid 2, i_backg_flux 1
    # and a bottom face that suppresses the advective flux with no
    # characteristic code, face_bc_kill.f face_bc_kill(): iubc_z1 0, 1 or
    # 11) the terrain wall forcing evaluates the background's own column
    # at the wall height, which a whole-column spline of a lattice
    # (i_spline 3) does not provide, and neither does the full-grid class
    # (i_full 1), which the load refuses first; the rows above refuse
    # i_full 1 only beside the IMEX core, the forced bottom, the forest or
    # a zoned deck, so it is mirrored here.  The load's other refusals
    # read the lattice's block (i_wind_grid, rotated winds on the forest)
    # and the composition over the terrain's height range, not the deck
    # alone.  Each
    # message carries the load's own clause after the scrubbed file
    # token, so a refusal row's expect_fail expression matches the
    # schema's violation and the run log alike.
    {'when': 'i_grid == 2 and iubc_z1 in (0, 1, 11) and i_backg_flux == 1',
     'assert': 'i_full != 1',
     'message': 'the terrain wall forcing (wall_ladder.f) evaluates the background\'s '
                'own column at the wall height; this deck\'s background class has no such '
                'column: i_full 1, the full-grid class, so i_full must be 0 on a terrain '
                'deck (i_grid=2) with i_backg_flux=1 and a wall bottom (iubc_z1 0, 1 or '
                '11) (issue #928)'},
    {'when': 'i_grid == 2 and i_backg_flux == 1 and iubc_z1 in (0, 1, 11) '
             "and i_full != 1 and bg_form == 'lattice'",
     'assert': 'i_spline == 1',
     'message': 'the terrain wall forcing (wall_ladder.f) evaluates the background\'s '
                'own column at the wall height; this deck\'s background class has no such '
                'column: i_spline other than 1 on a lattice background.neutral, whose column '
                'is the file\'s node column interpolated linearly, so i_spline must be 1 '
                '(issue #928)'},
    # [C1 check_inputs.f i_amr block] the station stream has no patch-AMR
    # engine, and the solver errors when n_skip_t <= n_steps or when its
    # time-based form is armed (t_skip_t < 1e9) -- warmx.f triggers the
    # writer on both key forms (issue #163 review).  The box stream IS
    # rendered under i_amr=1 (issue #292: amr_box_write runs the box
    # products off the live forest on the n_skip_s/t_skip_s cadence), so
    # the box cadence keys carry no AMR refusal.
    {'when': 'i_amr == 1', 'assert': 'n_skip_t > n_steps and t_skip_t >= 1e9',
     'message': 'i_amr=1 does not support the station (timeseries) writer (issue '
                '#198): n_skip_t '
                'must exceed n_steps and t_skip_t must stay unset; use the slice '
                'stream, the box products, and the checkpoint container'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'i_restart != 2',
     'message': 'i_restart=2 (zone-adding restart) is meaningless under i_amr=1'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1',
     'assert': 'iubc_x1 in (5, 8) and iubc_x2 in (5, 8) and itbc_x1 in (5, 8) and itbc_x2 in (5, 8)',
     'message': 'i_amr=1 admits the periodic (5) and characteristic (8) x faces only: '
                'iubc_x1/x2 and itbc_x1/x2 in {5, 8}'},
    # [C1 check_inputs.f i_amr block] block sizes: amr_bz=0 means "use amr_bx"
    # (the solver validates the EFFECTIVE value). The geometry checks below are
    # guarded on block-size validity exactly like the solver's if/else nesting,
    # which also keeps every divisor nonzero (a raising 'when'/'assert' would
    # silently skip the rule in validate_deck).
    {'when': 'i_amr == 1',
     'assert': 'amr_bx >= 8 and amr_bx % 2 == 0 and (amr_bz if amr_bz != 0 else amr_bx) >= 8 '
               'and (amr_bz if amr_bz != 0 else amr_bx) % 2 == 0',
     'message': 'amr_bx/amr_bz (cells per patch) must be even and >= 8 (amr_bz=0 means '
                '"use amr_bx")'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and amr_bx >= 8 and amr_bx % 2 == 0 '
             'and (amr_bz if amr_bz != 0 else amr_bx) >= 8 '
             'and (amr_bz if amr_bz != 0 else amr_bx) % 2 == 0',
     'assert': 'Nx % amr_bx == 0 and Nz % (amr_bz if amr_bz != 0 else amr_bx) == 0',
     'message': 'Nx and Nz must be divisible by amr_bx and amr_bz (the level-0 forest '
                'tiles the deck grid exactly); grid/scripts/check_decomp.py forest names '
                'the admissible amr_bx and the nearest admissible Nx'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and amr_bx >= 8 and amr_bx % 2 == 0 '
             'and (amr_bz if amr_bz != 0 else amr_bx) >= 8 '
             'and (amr_bz if amr_bz != 0 else amr_bx) % 2 == 0',
     'assert': '0 <= amr_max_level <= 8',
     'message': 'amr_max_level must lie in [0, 8]'},
    # [C1 check_inputs.f i_amr block] path-key budget (issue #347): the key of
    # the deepest leaf needs 2*bitlen(max(nbxr, nbz0) - 1) + n + 2*amr_max_level
    # bits, nbxr = Nx/(amr_bx*2**n) the root x block count and n the zone count,
    # and the field holds 42; bitlen(m - 1) <= R is m <= 2**R, so the row states
    # both root counts against 2**((42 - n - 2*amr_max_level)//2).  At n = 0 it
    # is exactly the per-dimension rule (N/amr_b)*2**amr_max_level <= 2**21.
    {'when': _AMR_BLK + ' and 0 <= amr_max_level <= 8',
     'assert': '(Nx // (amr_bx * 2**%s)) <= %s and (Nz // %s) <= %s'
               % (_NIF, _KEYR, _AMRBZ, _KEYR),
     'message': 'the AMR key budget is exceeded: the path key of the deepest leaf needs '
                '2*bitlen(max(Nx/(amr_bx*2**n), Nz/amr_bz) - 1) + n + 2*amr_max_level '
                'bits (n = the number of zone interfaces), above 42'},
    # [C1 check_inputs.f i_amr block] a patch at every level up to amr_max_level
    # must span whole base cells: its box and origin are multiples of
    # amr_bx/2**l and amr_bz/2**l base cells, so 2**amr_max_level must DIVIDE
    # both block sizes.  Gated on the key budget passing as well: the solver
    # checks this in the SAME else-if chain, so a budget-violating deck reports
    # only the budget.
    {'when': 'i_amr == 1 and amr_bx >= 8 and amr_bx % 2 == 0 '
             'and (amr_bz if amr_bz != 0 else amr_bx) >= 8 '
             'and (amr_bz if amr_bz != 0 else amr_bx) % 2 == 0 '
             'and 0 <= amr_max_level <= 8 '
             + ('and (Nx // (amr_bx * 2**%s)) <= %s and (Nz // %s) <= %s'
                % (_NIF, _KEYR, _AMRBZ, _KEYR)),
     'assert': 'amr_bx % 2**amr_max_level == 0 and '
               '(amr_bz if amr_bz != 0 else amr_bx) % 2**amr_max_level == 0',
     'message': '2**amr_max_level must divide amr_bx and amr_bz: a patch at every level '
                'up to amr_max_level spans whole base cells (its box and origin are '
                'multiples of amr_bx/2**l and amr_bz/2**l base cells)'},
    # [C1 check_inputs.f i_amr block] cap floor: at least the static-set patch
    # count (the level-0 count without zones; issue #347).
    {'when': _AMR_BLK,
     'assert': 'amr_patch_cap >= %s' % _NSET,
     'message': 'amr_patch_cap is below the static-set patch count (the level-0 count '
                '(Nx/amr_bx)*(Nz/amr_bz) without zones; with zones the sum over the zones '
                'of (Nx/(amr_bx*2**L))*(rows of zone L/amr_bz))'},
    # Zones under the patch forest (issue #347): a zone interface is a (2,1)
    # refinement step of the root lattice, admitted on the x-z forest, static
    # or dynamic (amr_regrid_int > 0 refines and releases the (2,2) and (2,1)
    # families, never below a leaf's zone depth), on the explicit core and in
    # the forest's IMEX arrangement (its envelope rows apply unchanged); each
    # refusal below is its own located message in the solver.
    # [C1 check_inputs.f i_amr block] the zone y rule (issue #640): at Ny>1 a
    # zone interface is a (2,2,1) step, x and y halved as on the zone engine,
    # so the y block rule binds the coarsest zone's plane count
    # nyz = Ny // 2**n: a multiple of n_pencil_y with at least two planes per
    # block, and at least three at one block.  (No builtins in the
    # validator: the two floors are two terms.)
    {'when': 'i_amr == 1 and %s > 0 and Ny > 1 and n_pencil_y >= 1' % _NIF,
     'assert': '(Ny // 2**%s) %% n_pencil_y == 0 and Ny // 2**%s >= 2*n_pencil_y '
               'and Ny // 2**%s >= 3' % (_NIF, _NIF, _NIF),
     'message': "i_amr=1 on a zoned deck at Ny>1: the coarsest zone's y count "
                'nyz = Ny/2**n (n = the number of interfaces) must be a multiple of '
                'n_pencil_y with at least two planes per y block, and at least three at '
                'one block (a block of two planes would take its periodic y ghost planes '
                'from its own interior planes)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and %s > 0 and %s > 0' % (_NIF, _AMRBZ),
     'assert': ' and '.join('k_interface%d %% %s == 0' % (_m, _AMRBZ)
                            for _m in range(1, 10)),
     'message': 'i_amr=1 on a zoned deck requires every k_interface to be a multiple of '
                'amr_bz (the patch rows tile each zone); grid/scripts/check_decomp.py '
                'forest names the nearest admissible interface rows'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and %s > 0 and amr_bx > 0' % _NIF,
     'assert': 'Nx %% (amr_bx * 2**%s) == 0' % _NIF,
     'message': "i_amr=1 on a zoned deck requires Nx to be a multiple of amr_bx*2**n "
                "(n = the number of interfaces): the coarsest zone's x count Nx/2**n is "
                'tiled by whole patches; grid/scripts/check_decomp.py forest names the '
                'nearest admissible Nx and amr_bx'},
    # [C1 check_inputs.f i_amr block] the tree lines of the forest's implicit
    # solve are rooted at the coarsest zone's depth, so a leaf at the deepest
    # depth n + amr_max_level spans whole root columns only when
    # 2**(n + amr_max_level) divides amr_bx.  The predicate names the users
    # of the tree lines on a zoned forest: the implicit diffusion
    # (i_dycore=1), the ion heat conduction on the leaves (i_ionosphere>=1,
    # plan slots 3 and 4 of the same tree lines) and the overturning
    # closure (i_ovmix=1, whose layer scan runs on the tree lines' z plan on
    # either core).
    {'when': 'i_amr == 1 and %s > 0 and (i_dycore == 1 or i_ionosphere >= 1 '
             'or i_ovmix == 1) and amr_bx > 0 and 0 <= amr_max_level <= 8' % _NIF,
     'assert': 'amr_bx %% 2**(%s + amr_max_level) == 0' % _NIF,
     'message': 'i_amr=1 on a zoned deck with the implicit diffusion (i_dycore=1), '
                'the leaf ion conduction (i_ionosphere>=1) or the overturning closure '
                '(i_ovmix=1) requires 2**(n + amr_max_level) to divide amr_bx (n = the number of '
                'interfaces): the tree lines of the implicit solve, of the leaf ion '
                "conduction and of the closure's layer scan are rooted at the coarsest zone, "
                'and a leaf at the deepest depth spans whole root columns'},
    # The topmost zone of a 3-D zoned ionosphere holds at least three y rows:
    # the 2-deep transport halos and the ion module's three-cell per-zone
    # arrays, the argument behind the global Ny = 2 refusal, apply per zone,
    # and the coarsest zone binds.  The solver counts the interfaces from
    # k_interface(1) up to the first zero, the count _NIF forms here.
    # [C1 check_inputs.f iono block]
    {'when': 'i_ionosphere >= 1 and %s > 0 and Ny > 1' % _NIF,
     'assert': 'Ny // 2**%s >= 3' % _NIF,
     'message': 'the 3-D zoned ionosphere needs Ny >= 3 in the topmost zone '
                '(input Ny / 2**n_interfaces >= 3)'},
    # [C1 check_inputs.f i_amr block] a zoned terrain forest off the
    # lattice: a patch context carries its owning rank's background
    # ladder, interpolated for refined leaves, and the leaf column
    # (atmos_master.f am_leaf_col_on()) serves i_grid=1 alone.
    {'when': 'i_amr == 1 and %s > 0 and i_grid == 2' % _NIF,
     'assert': "bg_form == 'lattice'",
     'message': "ERROR: i_amr=1 on a zoned terrain deck (i_grid=2) requires a lattice "
                "background.neutral: a patch context carries its owning rank's background "
                'ladder, interpolated for refined leaves, and the leaf column '
                '(atmos_master.f am_leaf_col_on()) serves i_grid=1 alone (issue #347).  '
                'Use i_amr=0 (the zone engine) or a lattice background.neutral.'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'amr_ahi > amr_alo',
     'message': 'amr_ahi (refine threshold) must exceed amr_alo (coarsen threshold)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'z_amr_lo < z_amr_hi',
     'message': 'z_amr_lo must be below z_amr_hi'},
    # The x refinement window's reversed ordering names the WRAPPING
    # interval and is legal on a periodic-x deck alone (issue #368).
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1 and not (iubc_x1 == 5 and iubc_x2 == 5)',
     'assert': 'x_amr_lo <= x_amr_hi',
     'message': 'x_amr_lo > x_amr_hi selects the wrapping x refinement window, '
                'which requires a periodic-x deck (iubc_x1 = iubc_x2 = 5)'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 1', 'assert': 'amr_regrid_int >= 0 and amr_nbuf >= 1',
     'message': 'amr_regrid_int must be >= 0 (0 = static refinement only, no dynamic '
                'regrid) and amr_nbuf must be >= 1'},
    # ----------------------------------------------------------------------
    # Value refusals appended at the END of check_inputs.f (issues #317/#318).
    # Each is conditional on an integer intent, so it is a cross-field rule
    # rather than a value check: the same key is legal at zero on the classes
    # that do not dereference it.
    # ----------------------------------------------------------------------
    # t_force sets the wind ramp's duration (the ramp spans 4 t_force) and
    # the ramp divides by it.  'present' hands an ABSENT key to the promote
    # row above, which is the solver's own division of labour (required(i)
    # versus the value refusal).  [C1 check_inputs.f value_refusals block]
    {'when': 'i_damp_wind == 1',
     'present': ['t_force'], 'assert': 't_force > 0',
     'message': 'ERROR: t_force must be positive at i_damp_wind 1 (the ramp spans '
                '4 t_force)'},
    # The wind-damping mask divides by its width when the deck states the
    # damping pair itself.  [C1 check_inputs.f value_refusals block]
    {'when': 'i_damp_wind == 1', 'present': ['zw_damp_wind'],
     'assert': 'zw_damp_wind > 0',
     'message': 'zw_damp_wind must be positive when stated with i_damp_wind 1: '
                'the damping mask divides by it'},
    # The wind ramp's mask pair is stated whole or derived whole at
    # i_damp_wind 1 (get_background.f get_background()): one stated key is
    # refused, since the derived pair would replace it without a word.  The
    # assertion is false whenever the guard holds, which is how a presence
    # refusal is written in this table.
    # [C1 check_inputs.f value_refusals block]
    {'when': 'i_damp_wind == 1', 'present': ['zc_damp_wind'], 'absent': ['zw_damp_wind'],
     'assert': 'i_damp_wind != 1',
     'message': 'i_damp_wind 1 needs both zc_damp_wind and zw_damp_wind, or neither (the pair is '
                'then derived from the terrain and z1_fade)'},
    {'when': 'i_damp_wind == 1', 'present': ['zw_damp_wind'], 'absent': ['zc_damp_wind'],
     'assert': 'i_damp_wind != 1',
     'message': 'i_damp_wind 1 needs both zc_damp_wind and zw_damp_wind, or neither (the pair is '
                'then derived from the terrain and z1_fade)'},
    # Every face the i_sponge mask selects needs a positive width and
    # timescale -- set_sponge forms 1/w_sponge* and 0.5/t_sponge* on it.  The
    # face is addressed through the derived i_sponge_<face> name for the same
    # reason the vis_cap row is (the mask is a positional string).  This is
    # the neutral twin of the ion sponge rule in the
    # check_inputs.f i_iono_sponge block.
    # [C1 check_inputs.f value_refusals block]
    {'when': 'i_sponge_x1 == 1', 'present': ['w_spongex1', 't_spongex1'],
     'assert': 'w_spongex1 > 0 and t_spongex1 > 0',
     'message': 'the x1 face selected by i_sponge needs positive w_spongex1 '
                'and t_spongex1 (set_sponge divides by both)'},
    {'when': 'i_sponge_x2 == 1', 'present': ['w_spongex2', 't_spongex2'],
     'assert': 'w_spongex2 > 0 and t_spongex2 > 0',
     'message': 'the x2 face selected by i_sponge needs positive w_spongex2 '
                'and t_spongex2 (set_sponge divides by both)'},
    {'when': 'i_sponge_y1 == 1', 'present': ['w_spongey1', 't_spongey1'],
     'assert': 'w_spongey1 > 0 and t_spongey1 > 0',
     'message': 'the y1 face selected by i_sponge needs positive w_spongey1 '
                'and t_spongey1 (set_sponge divides by both)'},
    {'when': 'i_sponge_y2 == 1', 'present': ['w_spongey2', 't_spongey2'],
     'assert': 'w_spongey2 > 0 and t_spongey2 > 0',
     'message': 'the y2 face selected by i_sponge needs positive w_spongey2 '
                'and t_spongey2 (set_sponge divides by both)'},
    {'when': 'i_sponge_z1 == 1', 'present': ['w_spongez1', 't_spongez1'],
     'assert': 'w_spongez1 > 0 and t_spongez1 > 0',
     'message': 'the z1 face selected by i_sponge needs positive w_spongez1 '
                'and t_spongez1 (set_sponge divides by both)'},
    {'when': 'i_sponge_z2 == 1', 'present': ['w_spongez2', 't_spongez2'],
     'assert': 'w_spongez2 > 0 and t_spongez2 > 0',
     'message': 'the z2 face selected by i_sponge needs positive w_spongez2 '
                'and t_spongez2 (set_sponge divides by both)'},
    # --- issue #319: the divisors outside the arming census -----------------
    # Keys whose set_labels default is NOT zero and which a consumer divides
    # by under an intent.  check_inputs now refuses each one where that intent
    # is selected, in the value-refusal region at the end of the file, and
    # these rows are the offline mirror.  They are scoped rather than
    # unconditional for the reason the retired VALUE_CHECKS group above
    # records: on a deck that does not select the intent the key is inert and
    # the solver accepts any value, so an unconditional bound would report a
    # deck the run accepts as INVALID.
    #
    # The gravity-wave wavelengths (set_gw_params forms 2*pi/lambda for each
    # one the deck states): a STATED zero is refused at the wave source
    # (i_wave_source 1), the solver's own gate.  'present' mirrors
    # its found() test -- the 1e20 default stands for "not specified" (a
    # stated wavelength enters by its magnitude: input.rst :lambda_x:), so
    # only a stated 0 is the undefined case.
    # [C1 check_inputs.f value_refusals block]
    {'when': GW_IC_WHEN, 'present': ['lambda_x'], 'assert': 'lambda_x != 0',
     'message': 'a stated lambda_x of 0 is refused at the wave source '
                '(i_wave_source 1; the wavenumber is 2*pi/lambda_x)'},
    {'when': GW_IC_WHEN, 'present': ['lambda_y'], 'assert': 'lambda_y != 0',
     'message': 'a stated lambda_y of 0 is refused at the wave source '
                '(i_wave_source 1; the wavenumber is 2*pi/lambda_y)'},
    {'when': GW_IC_WHEN, 'present': ['lambda_z'], 'assert': 'lambda_z != 0',
     'message': 'a stated lambda_z of 0 is refused at the wave source '
                '(i_wave_source 1; the wavenumber is 2*pi/lambda_z)'},
]

# Presence constraints: when the guard holds, the listed fields must be ABSENT.
#
# A row may carry an optional 'unless_value' expression that exempts a PRESENT
# field whose value satisfies it (the token `value` binds to the field's
# number).  It exists for the value-aware half of a presence rule: a key whose
# explicit zero is inert and therefore legal, while a nonzero value is the
# authoring mistake the rule catches.  A present field whose token does not
# parse as a number is never exempt.
FORBIDDEN_WHEN = [
    # The pair shapes the near-ground mask of i_damp_wind 1 alone
    # (i_damp_wind 0 states no ramp): a stated key at i_damp_wind 0 is read
    # by no statement of the run.
    # [C1 check_inputs.f value_refusals block]
    {'when': 'i_damp_wind != 1', 'forbid': ['zc_damp_wind', 'zw_damp_wind'],
     'message': 'zc_damp_wind and zw_damp_wind shape the near-ground mask of i_damp_wind 1 alone; '
                'set i_damp_wind 1 to keep the mask, or remove the pair (i_damp_wind 0 states no '
                'ramp)'},
    # The block stage's engagement threshold is a calibrated magnitude whose
    # default IS the certified value, so what is refused off the forest is
    # the STATEMENT of the key, not a value (issue #367).
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr == 0', 'forbid': ['pcg_blk_it'],
     'message': 'pcg_blk_it requires i_amr=1; the per-patch block preconditioner '
                'stage it engages is forest-only machinery'},
    # The mechanism controls of the leaf ion vote and of the two-currency
    # partition of the forest-resident plasma (issue #462) are refused when
    # STATED while their intent is off: the cap and the gate bound the leaf
    # ion vote, armed only by i_amr=1 with i_ionosphere>=1, amr_ind=4 AND
    # amr_ion_ahi > 0 (its own threshold, whose default 0 leaves the vote
    # inert), the weight the partition of the plasma on the leaves
    # (i_amr=1 with i_ionosphere>=1).  Presence is what the solver tests (found()),
    # whatever the stated value.
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr != 1 or i_ionosphere < 1 or amr_ind != 4 or amr_ion_ahi <= 0',
     'forbid': ['amr_ion_lmax'],
     'message': 'a stated amr_ion_lmax requires i_amr=1 with i_ionosphere>=1, amr_ind=4 and '
                'amr_ion_ahi > 0; it caps the refinement the leaf ion vote of the '
                'forest-resident plasma drives'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr != 1 or i_ionosphere < 1 or amr_ind != 4 or amr_ion_ahi <= 0',
     'forbid': ['amr_ion_nmin'],
     'message': 'a stated amr_ion_nmin requires i_amr=1 with i_ionosphere>=1, amr_ind=4 and '
                'amr_ion_ahi > 0; it gates the cells the leaf ion vote of the '
                'forest-resident plasma counts'},
    # The release hold's disarm key (issue #464) needs the leaf ion vote
    # armed, as the cap and the gate do.
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr != 1 or i_ionosphere < 1 or amr_ind != 4 or amr_ion_ahi <= 0',
     'forbid': ['i_amr_ion_hold'],
     'message': 'a stated i_amr_ion_hold requires i_amr=1 with i_ionosphere>=1, amr_ind=4 and '
                'amr_ion_ahi > 0; it disarms the release hold of the leaf ion vote of '
                'the forest-resident plasma'},
    # [C1 check_inputs.f i_amr block]
    {'when': 'i_amr != 1 or i_ionosphere < 1', 'forbid': ['w_amr_ion'],
     'message': 'a stated w_amr_ion requires i_amr=1 with i_ionosphere>=1; it weighs the '
                'ion-set leaves in the partition of the forest-resident plasma'},
    # zoned ionosphere (issues #15/#66/#65): 2-D (Ny=1) zoned is fully
    # supported (band-in-top-zone and in-band); 3-D (Ny>1) zoned now supports
    # tilted fields too -- a tilted field (b_unit_y!=0) routes the in-band
    # conduction to the mixed-resolution y-z tree solver (iono_cond_yzt),
    # while band-in-top-zone/single-zone tilted decks stay on the single-zone
    # banded plane solve iono_cond_yz; there is no b_unit_y refusal any more.
    # 3-D zoned still requires periodic ion y BCs.  The top-zone Ny floor
    # Ny/2^n_if >= 3 is a CROSS_FIELD row on the interface count the zoned
    # forest rows form from the k_interface elements; the y-decomposition
    # floor (>= 2*n_pencil_y) and the in-band-at-Ny>1 staging refusal stay
    # catalog prose (iono_init owns the altitude scan).  The deck-checkable
    # sub-envelope mirrors the check_inputs.f iono zoned block, and tests
    # k_interface1 by PRESENCE (a deck that lists 'k_interface1 0' is
    # validator-refused here but solver-accepted).
    # [C1 check_inputs.f i_ionosphere>=1 zoned block]
    {'when': 'i_ionosphere >= 1 and Ny > 1 and i_iono_bc_y != 0', 'forbid': ['k_interface1'],
     'message': 'the 3-D (Ny>1) zoned ionosphere requires periodic ion y BCs (i_iono_bc_y=0): '
                'the interface transfer folds y halo rows as periodic images'},
    {'when': 'i_ionosphere >= 1 and i_ipot_precon == 2', 'forbid': ['k_interface1'],
     'message': 'i_ipot_precon=2 (banded direct) is single-zone: its root-gathered assembly '
                'has no composite-mesh form; use mode 1 on zoned decks'},
    # (issue #73: the i_restart=2 + zoned-ionosphere refusal is lifted --
    # added zones cold-start their ion state; continuing zones restore
    # their own block records of the checkpoint's ion section.
    # check_inputs.f prints an informational NOTE.)
    # issue #179: zoned + periodic z refused on EVERY core (the interface
    # predicates collide with the periodic wrap seam).  The presence form
    # carries the documented 'k_interface1 0' approximation.  The companion
    # zone-thickness floors (k_interface1 >= 2, successive interfaces >= 2
    # apart, each <= Nz-2) are ARRAY-ELEMENT relations the validator grammar
    # cannot evaluate -- catalog prose only, solver-enforced (the deliberate
    # posture recorded at the k_interface constraint entry).  The floor of
    # three planes with the cleanse or the scrub armed on the zone engine is
    # the same prose here and is hand-coded in validate_deck.py
    # check_zone_filter_planes().
    # [C1 check_inputs.f k_interface block]
    # The partitioner weight is an override of i_pencil_ion, not its switch
    # (issue #281), and since issue #332 it is also the override of the run-time
    # resolution: absence is the request to resolve the weight (from the
    # header's calibration record, else the fallback 10.0), and a stated value
    # pins it.  A deck carrying a POSITIVE w_pencil_ion alone would run the
    # historical layout while reading as if the exact partition were selected,
    # so the solver refuses that pairing outright.  An explicit 0.0 states the
    # inert posture and is accepted (the solver prints the inertness NOTE), so
    # the presence rule carries the matching 'unless_value' exemption.  The
    # solver's refusal is scoped to the warmx-named binaries; the offline
    # readers print the NOTE instead, which is not a deck property and has no
    # validator expression.
    # [C1 check_inputs.f i_pencil_ion block]
    {'when': 'i_pencil_ion == 0', 'forbid': ['w_pencil_ion'],
     'unless_value': 'value <= 0.0',
     'message': 'a positive w_pencil_ion is consulted only at i_pencil_ion=1; add '
                'i_pencil_ion 1, or remove w_pencil_ion to run the historical '
                'neutral-cell layout (an explicit 0.0 is inert and stays legal)'},
    {'when': 'iubc_z1 == 5 or iubc_z2 == 5', 'forbid': ['k_interface1'],
     'message': 'zonal refinement requires non-periodic z on every core: the interface '
                'predicates collide with the periodic wrap seam (issue #179)'},
    # issue #321: the anchoring fraction of the DERIVED sponge diffusivity cap
    # is a magnitude the derive intent consumes, so a deck that states it
    # beside an explicit cap -- or beside no cap at all -- is refused rather
    # than left with an inert key that reads as a control (rule R1 of the
    # parameter architecture; the w_pencil_ion precedent above).  PRESENCE is
    # exactly what the solver tests (found(i) .and. vis_cap_nu /= -1), so the
    # rule belongs here and not in CROSS_FIELD, where it had to be written as
    # a guard and an assertion that contradict each other to say the same
    # thing.  The 0.5 default is never the trigger, and the annotated template
    # therefore ships the record COMMENTED OUT at the shipped defaults
    # (vis_cap_nu 0), the way forbidden_at_defaults treats w_pencil_ion.
    # [C1 check_inputs.f vis_cap_zfrac block]
    {'when': 'vis_cap_nu != -1', 'forbid': ['vis_cap_zfrac'],
     'message': 'vis_cap_zfrac is consulted only under the derived sponge '
                'diffusivity cap: state it with vis_cap_nu -1, or remove it'},
]

# BC face-flag pairings the solver requires (a==value  <=>  b==value).
BC_PAIRINGS = [
    {'a': 'iubc_x1', 'b': 'iubc_x2', 'value': 5, 'note': 'periodic x must be set on both x faces'},
    {'a': 'iubc_x1', 'b': 'iubc_x2', 'value': 4, 'note': 'inflow/outflow x must be set on both x faces'},
    {'a': 'iubc_y1', 'b': 'iubc_y2', 'value': 5, 'note': 'periodic y must be set on both y faces'},
    {'a': 'iubc_y1', 'b': 'iubc_y2', 'value': 4, 'note': 'inflow/outflow y must be set on both y faces'},
    {'a': 'itbc_x1', 'b': 'itbc_x2', 'value': 5, 'note': 'periodic x (temperature) must match'},
    {'a': 'itbc_x1', 'b': 'itbc_x2', 'value': 4, 'note': 'inflow/outflow x (temperature) must match'},
    {'a': 'itbc_y1', 'b': 'itbc_y2', 'value': 5, 'note': 'periodic y (temperature) must match'},
    {'a': 'itbc_y1', 'b': 'itbc_y2', 'value': 4, 'note': 'inflow/outflow y (temperature) must match'},
    {'a': 'iubc_x1', 'b': 'itbc_x1', 'value': 5, 'note': 'velocity & temperature x1 must agree on periodic'},
    {'a': 'iubc_x1', 'b': 'itbc_x1', 'value': 4, 'note': 'velocity & temperature x1 must agree on inflow/outflow'},
    {'a': 'iubc_y1', 'b': 'itbc_y1', 'value': 5, 'note': 'velocity & temperature y1 must agree on periodic'},
    {'a': 'iubc_y1', 'b': 'itbc_y1', 'value': 4, 'note': 'velocity & temperature y1 must agree on inflow/outflow'},
]


# Row shapes of the three rule tables, checked by --check (and by
# check_table_shapes() for the tests): validate_deck.py reads each row by
# the keys of its own table, so a row written into the wrong table (a
# FORBIDDEN_WHEN row with an 'assert' and no 'forbid') or with a misspelled
# key would build and pass the schema's mirror comparison while the
# validator raises KeyError, or silently skips the rule, on every deck its
# guard selects (issue #347).  Each entry: (required keys, optional keys,
# keys whose value is a list of parameter names).
TABLE_SHAPES = {
    'CROSS_FIELD': ({'when', 'assert', 'message'}, {'present', 'absent'},
                    {'present', 'absent'}),
    'FORBIDDEN_WHEN': ({'when', 'forbid', 'message'}, {'unless_value'},
                       {'forbid'}),
    'BC_PAIRINGS': ({'a', 'b', 'value', 'note'}, set(), set()),
}


def check_table_shapes(tables=None):
    """The rows of CROSS_FIELD, FORBIDDEN_WHEN and BC_PAIRINGS against
    TABLE_SHAPES; returns a list of findings (empty when every row has its
    table's shape).  `tables` maps a table name to its rows (the module's
    own tables by default)."""
    if tables is None:
        tables = {'CROSS_FIELD': CROSS_FIELD,
                  'FORBIDDEN_WHEN': FORBIDDEN_WHEN,
                  'BC_PAIRINGS': BC_PAIRINGS}
    bad = []
    for name, rows in tables.items():
        req, opt, lists = TABLE_SHAPES[name]
        for i, row in enumerate(rows):
            tag = '%s row %d (%s)' % (name, i, str(row.get('when',
                                                       row.get('a', '')))[:60]
                                     if isinstance(row, dict) else '?')
            if not isinstance(row, dict):
                bad.append('%s: not a dict' % tag)
                continue
            keys = set(row)
            for k in sorted(req - keys):
                bad.append('%s: missing key %r' % (tag, k))
            for k in sorted(keys - req - opt):
                bad.append('%s: key %r is not a key of %s' % (tag, k, name))
            for k in sorted(keys & lists):
                v = row[k]
                if (not isinstance(v, list) or not v
                        or not all(isinstance(x, str) and x for x in v)):
                    bad.append('%s: %r must be a non-empty list of '
                               'parameter names' % (tag, k))
            for k in sorted(keys & {'when', 'assert', 'message', 'note',
                                    'unless_value', 'a', 'b'}):
                if not isinstance(row[k], str) or not row[k].strip():
                    bad.append('%s: %r must be a non-empty string'
                               % (tag, k))
    return bad


def _parse_enum_or_range(s):
    """Best-effort machine check from a semi-structured enum_or_range string.
    Returns {} when the form is symbolic (e.g. '0..Nz', '6-digit binary')."""
    s = (s or '').strip()
    if re.fullmatch(r'-?\d+(?:\|-?\d+)+', s):
        return {'enum': [int(x) for x in s.split('|')]}
    m = re.fullmatch(r'(-?\d+)\.\.(-?\d+)', s)
    if m:
        return {'min': int(m.group(1)), 'max': int(m.group(2))}
    m = re.fullmatch(r'>=\s*(-?\d+(?:\.\d+)?)', s)
    if m:
        return {'min': float(m.group(1)) if '.' in m.group(1) else int(m.group(1))}
    m = re.fullmatch(r'>\s*(-?\d+(?:\.\d+)?)', s)
    if m:
        return {'min_exclusive': float(m.group(1)) if '.' in m.group(1) else int(m.group(1))}
    return {}

# Hard impact overrides for load-bearing physical params (code-enforced safety:
# these win over the drafted enrichment so a mis-classification cannot make a
# high-impact field silently defaultable).  [authoring decision, tied to Phase-0]
IMPACT_OVERRIDE = {}
for _n in (REQUIRED_LOGIC['unconditional_required']
           + ['vis', 'R_gas', 'po', 'R_grav',
              'i_wave_source', 'lambda_x', 'lambda_y', 'lambda_z',
              'amplitude', 'omega', 't_force',
              'i_sponge', 'cfl0', 'dt0', 'n_steps', 'i_coriolis']):
    IMPACT_OVERRIDE[_n] = 'physical_high_impact'

# ===========================================================================
# 4. Slice-diagnostic stream (output-unification) -- the sole 2-D frame
#    output product.
# ===========================================================================
SLICE_DIAGNOSTIC = {
    'description': 'Scientific slice streams: one XML .vtu block mosaic '
                   '(UnstructuredGrid, appended raw binary, Float32 cell '
                   'arrays named from the output registry plus level (Int8) '
                   'and block_id (Int32), TimeValue/STEP FieldData and the '
                   'product block table) per product per frame, for single- '
                   'zone, zoned and patch-AMR decks alike. Step-indexed '
                   'filenames slc_xy01_n<step7>.vtu with a restart-safe '
                   'per-product .series/.pvd ledger. Full raw fields by '
                   'default (i_slc_scale=-2).',
    'xy_at_altitude': {'real_array': 'slc_xy_z', 'max_planes': 16,
                       'real_units': 'm (altitude)', 'real_sentinel': -99999},
    'xz_at_y': {'real_array': 'slc_xz_y', 'max_planes': 10,
                'real_units': 'm', 'real_sentinel': -99999},
    'yz_at_x': {'real_array': 'slc_yz_x', 'max_planes': 10,
                'real_units': 'm', 'real_sentinel': -99999},
    'fields': 'slc_field<n> (registry codes; 0/unset -> all state + '
              'vort_mag + divergence + KE + active iono fields; LES '
              'fields auto-append). Codes validated in-solver; iono codes '
              'need i_ionosphere>=1. The solver\'s electrodynamic outputs '
              '44-53 (E, (E x b)/B, the applied exchange) are in no default '
              'list and are written at i_amr=0 only. Table: '
              'field_registry.json.',
    'cadence': 'n_skip_slc XOR t_skip_slc; slices requested with NO cadence '
               'is FATAL (unlike the silent 1e9 default of earlier versions).',
    'v1_envelope': 'Slices of every orientation are '
                   'rendered on every deck class: the mosaic carries one '
                   'block per zone (or per intersected AMR patch) at that '
                   "block's native resolution, so no orientation and no y "
                   'decomposition is refused. The deviation modes '
                   '(i_slc_scale>=0) are admitted under zones with the '
                   'background reference (i_slc_dev 0, filled per cell '
                   'from the background array, so it never steps at an '
                   'interface; issue #362), while the horizontal-mean '
                   'reference i_slc_dev 1 stays single-zone. '
                   'i_slc_dev selects the deviation reference for the '
                   'deviation modes (i_slc_scale>=0): 0 = background-profile '
                   'deviations, 1 = instantaneous horizontal-mean removal '
                   '(single-zone, non-AMR, n_pencil_y=1). XY/YZ rejected '
                   'at Ny=1 (use slc_xz_y for the single 2-D plane); '
                   'slc_field code 8 rejected (request omega_x/y/z '
                   'explicitly). Under i_amr=1 the ionosphere codes are '
                   'rendered from the forest-resident ion plasma.',
    'volume_product': 'i_slc_vol=1 adds slc_vol_n<step7>.vtu -- the whole '
                      'domain as one mosaic at native resolution -- on the '
                      'same cadence and slc_field list. Refused above 8 '
                      'million cells (Nx*Ny*Nz); regenerate larger volumes '
                      'offline from the checkpoint container with vel2slice. '
                      'Requires the slice cadence even when no slice plane '
                      'is requested.',
    'activation_rule': 'physical-coordinate form only; -99999 = unused; '
                       'slots fill contiguously from slot 1; nearest '
                       'cell-centre snap (the grid_metrics plane pattern).',
    'provenance': 'source_confirmed',
}

# The background file and the fields the deck rules read from it.  Every run
# that builds a background reads background.neutral from its run directory
# (neutral_file.f nf_probe() reads line 1 and the preamble on the root rank
# after the deck is parsed and before check_inputs, so the rules below are
# deck rules of the solver keyed on the staged file).  validate_deck.py fills
# the fields from the background.neutral staged beside the deck, read through
# skill/stages/assimilation/scripts/wind_file.py; where none is staged, a rule
# whose verdict depends on a field is stated as could not check.  A field name
# is admitted in a rule's expression beside the deck keys.
BACKGROUND_FILE = {
    'file': 'background.neutral',
    'specification': 'skill/stages/assimilation/reference/background-neutral.md',
    'reader': 'skill/stages/assimilation/scripts/wind_file.py (read_neutral)',
    'fields': {
        'bg_form': {
            'values': ['column', 'lattice'],
            'from': "the first line of the file, '#neutral column' (the text column "
                    "form, the ladder engine) or '#neutral lattice hdr=<8 digits>' (the "
                    "binary lattice form, the array engine, the full-background class)",
        },
        'bg_law': {
            'values': ['default', 'stated', 'zero'],
            'from': 'the #gravity line of the preamble: none states the default law '
                    'GM/(R_grav+z)**2, g0= and reff= a stated law '
                    'g0*(reff/(reff+z))**2, g0=0 the zero law (a gravity-free column)',
        },
    },
    'unstaged': 'a rule whose verdict depends on a field is stated as could not check',
    'provenance': 'source_confirmed',
}
FILE_FIELDS = tuple(BACKGROUND_FILE['fields'])

# ===========================================================================
# 5. Build the parameter records and assemble the schema dict.
# ===========================================================================
def required_condition_for(name):
    """Return (required_bool, condition_or_None) merging set_labels + check_inputs."""
    if name in REQUIRED_LOGIC['unconditional_required']:
        return True, None
    conds = []
    escape = False
    for p in REQUIRED_LOGIC['promote']:
        if name in p['labels']:
            conds.append('required_if ' + p['when'] + '  (' + p['src'] + ')')
            if (p.get('or_supplied_by') == 'grid_header'
                    and name in GRID_HEADER_ADOPTABLE):
                escape = True
    if conds:
        # The escape qualifies the WHOLE condition set once: a key promoted by
        # two rules (lat_ref, x_ref, y_ref are promoted by both the Coriolis
        # and the solar-zenith rule) would otherwise restate it per rule.
        out = ' ; '.join(conds)
        if escape:
            out += ' [' + GRID_HEADER_ESCAPE + ']'
        return False, out
    return False, None

def _refuse_untiered(no_entry, bad_audience):
    """Report every undeclared label at once and refuse the build.

    Two populations, reported together because one causes the other: a label
    with no `_enrichment.json` entry at all (add the entry, prose and tier
    included) and a label whose entry carries no valid `audience` (add the
    field).  Raising inside the row loop on the first label found would name
    only one label, and for a wholly missing entry would name the wrong
    problem -- an absent entry has no audience field to be missing.
    """
    lines = []
    if no_entry:
        lines.append('  %d label(s) have NO _enrichment.json entry (add the '
                     'entry with description, notes and audience): %s'
                     % (len(no_entry), ', '.join(no_entry)))
    if bad_audience:
        lines.append('  %d label(s) carry no valid audience tier (one of %s '
                     'is mandatory -- see the schema audience_legend): %s'
                     % (len(bad_audience), '/'.join(sorted(AUDIENCE_TIERS)),
                        ', '.join('%s=%r' % (n, a) for n, a in bad_audience)))
    raise SystemExit('ERROR: the parameter table is not fully declared.\n'
                     + '\n'.join(lines))


# Value labels (issue #724).  An enumerated key may carry `value_labels` in
# its _enrichment.json entry: one short label per value its rule admits,
# written from the solver code path the value selects and citing that path
# in `src` as `<file>.f <routine>()`.  A binary mask key may carry
# `mask_digits`: the face order of its digits and the meaning of 0 and 1.
# A map is complete or absent -- build() refuses a partial, surplus or
# malformed one -- so a change of a labelled key's admitted set refuses the
# build until its labels follow.  The record carries the label strings
# alone: `src` never reaches the artifacts (the no-source-coordinates
# contract of the scrubber above) and is verified where it is written, in
# the enrichment file, by check_symbol_citations().  The procedure is step 5
# of doc/source/developer/parameters.rst.
LABEL_MAX_CHARS = 44
LABEL_MAX_WORDS = 7
_LABEL_KEY = re.compile(r'-?(?:0|[1-9][0-9]*)')
_MASK_WIDTH = re.compile(r'(\d+)-digit')
# Characters a label may not carry: a table cell separator and the inline
# markup openers of the two catalogs, so a label renders as written in the
# Markdown table, the RST list table and the report.
_LABEL_MARKUP = ('`', '|', '*')
_LABEL_FIELDS = {'label', 'src'}
_MASK_FIELDS = {'order', 'labels', 'src'}


def admitted_values(rec):
    """The admitted integer set of a schema record, in its rule's order.

    The machine rule decides, never the prose: the value-check enum, else an
    integer min..max range, else the enumerable enum_or_range forms
    (``a|b``, ``{a, b}``, ``a,b (not ...)``).  None for a key that admits no
    finite set (a real, a symbolic range, a mask)."""
    vc = rec.get('value_checks') or {}
    if 'enum' in vc:
        return [int(v) for v in vc['enum']]
    if rec['kind'] == 'integer' and 'min' in vc and 'max' in vc:
        return list(range(int(vc['min']), int(vc['max']) + 1))
    head = (rec.get('enum_or_range') or '').split(' (')[0].strip().strip('{}')
    toks = [t.strip() for t in re.split(r'[|,]', head) if t.strip()]
    try:
        return [int(t) for t in toks] or None
    except ValueError:
        return None


def _label_problem(lab):
    """Why a label string is refused, or None: one line of 1 to
    LABEL_MAX_WORDS words and at most LABEL_MAX_CHARS characters, no
    trailing punctuation, no ';' (the catalog's value separator), no
    parenthetical aside (function notation such as U(z) is allowed), no
    markup character, and unchanged by the source scrubber, so the emitted
    label is the authored one."""
    if (not isinstance(lab, str) or not lab.strip() or lab != lab.strip()
            or '\n' in lab):
        return 'is empty or not one line'
    if len(lab) > LABEL_MAX_CHARS or len(lab.split()) > LABEL_MAX_WORDS:
        return 'exceeds %d characters or %d words' % (LABEL_MAX_CHARS,
                                                      LABEL_MAX_WORDS)
    if lab[-1] in '.;:,':
        return 'ends in punctuation'
    if ';' in lab:
        return "carries a ';', the catalog's value separator"
    if re.search(r'\s\(', lab):
        return 'carries a parenthetical aside'
    if any(ch in lab for ch in _LABEL_MARKUP):
        return 'carries a markup character (%s)' % ' '.join(_LABEL_MARKUP)
    if _strip_src(lab) != lab:
        return 'would be altered by the source scrubber'
    return None


def _src_problem(src):
    """Why a label's `src` is refused, or None: it carries at least one
    `<file>.f <routine>()` citation."""
    if isinstance(src, str) and _SYMBOL_SITE.search(src):
        return None
    return 'src must cite <file>.f <routine>()'


def _value_labels(name, rec, vl, problems):
    """The emitted {value: label} map of one key in its rule's order, or
    None after appending every violation of the map to `problems`."""
    adm = admitted_values(rec)
    if not adm:
        problems.append('%s: value_labels on a key that admits no finite '
                        'set of values' % name)
        return None
    if not isinstance(vl, dict):
        problems.append('%s: value_labels must be an object keyed by value'
                        % name)
        return None
    start = len(problems)
    for k in vl:
        if not _LABEL_KEY.fullmatch(k):
            problems.append('%s: value key %r is not a canonical decimal '
                            'integer' % (name, k))
    want = [str(v) for v in adm]
    miss = [v for v in want if v not in vl]
    extra = [k for k in vl if k not in want]
    if miss:
        problems.append('%s: no label for admitted value(s) %s'
                        % (name, ', '.join(miss)))
    if extra:
        problems.append('%s: label(s) for value(s) its rule does not '
                        'admit: %s' % (name, ', '.join(extra)))
    for k, ent in vl.items():
        if not isinstance(ent, dict):
            problems.append('%s %s: a label entry must be an object with '
                            'label and src' % (name, k))
            continue
        if 'unverified' in ent:
            problems.append('%s %s: unresolved meaning: %s'
                            % (name, k, ent['unverified']))
        odd = sorted(set(ent) - _LABEL_FIELDS - {'unverified'})
        if odd:
            problems.append('%s %s: unknown field(s) %s'
                            % (name, k, ', '.join(odd)))
        why = _label_problem(ent.get('label'))
        if why:
            problems.append('%s %s: label %r %s'
                            % (name, k, ent.get('label'), why))
        why = _src_problem(ent.get('src'))
        if why:
            problems.append('%s %s: %s' % (name, k, why))
    if len(problems) > start:
        return None
    return {v: vl[v]['label'] for v in want}


def _mask_digits(name, rec, md, problems):
    """The emitted {order, labels} record of one binary mask key, or None
    after appending its violation to `problems`."""
    m = _MASK_WIDTH.match(rec.get('enum_or_range') or '')
    if name not in STRING_EXACT or not m:
        problems.append('%s: mask_digits needs a string-exact N-digit mask '
                        'key' % name)
        return None
    if not isinstance(md, dict) or set(md) != _MASK_FIELDS:
        problems.append('%s: mask_digits must carry exactly %s'
                        % (name, ', '.join(sorted(_MASK_FIELDS))))
        return None
    order, labels = md['order'], md['labels']
    width = int(m.group(1))
    if (not isinstance(order, list) or len(order) != width
            or len(set(order)) != width
            or not all(isinstance(f, str) and f for f in order)):
        problems.append('%s: mask_digits order must name the %d faces of '
                        'the mask, each once' % (name, width))
        return None
    if (not isinstance(labels, dict) or set(labels) != {'0', '1'}
            or any(_label_problem(t) for t in labels.values())):
        problems.append('%s: mask_digits labels must be {"0": label, '
                        '"1": label}, each a valid label' % name)
        return None
    why = _src_problem(md['src'])
    if why:
        problems.append('%s mask_digits: %s' % (name, why))
        return None
    return {'order': list(order), 'labels': {'0': labels['0'],
                                             '1': labels['1']}}


def value_label_fields(name, rec, e, problems):
    """The `value_labels` and `mask_digits` fields of one schema record from
    its enrichment entry `e` (empty when it carries neither), appending every
    rule violation to `problems`; build() refuses after its row loop, so all
    are reported at once."""
    out = {}
    if 'value_labels' in e:
        vl = _value_labels(name, rec, e['value_labels'], problems)
        if vl is not None:
            out['value_labels'] = vl
    if 'mask_digits' in e:
        md = _mask_digits(name, rec, e['mask_digits'], problems)
        if md is not None:
            out['mask_digits'] = md
    return out


def build():
    rows = parse_set_labels()
    enrich_doc = json.load(open(ENRICH)) if os.path.exists(ENRICH) else {}
    family_intros = {}
    enrichment = enrich_doc
    if isinstance(enrich_doc, dict) and 'enrichment' in enrich_doc:
        enrichment = enrich_doc['enrichment']
        family_intros = enrich_doc.get('family_intros', {})

    params = {}
    derived = {}                # derived header rows: no deck key (drv(i)=T)
    missing_prose = []          # entry present and tiered, but no description
    no_entry = []               # no _enrichment.json entry at all
    bad_audience = []           # entry present, audience absent or invalid
    label_problems = []         # value_labels / mask_digits rule violations
    for r in rows:
        name = r['name']
        e = enrichment.get(name, {})
        if r.get('derived'):
            # A derived header row (set_labels.f drv(i)=T): the program forms
            # it at every setup, the checkpoint header carries it, and a deck
            # line naming it meets the rule for a key that names no parameter.
            # It is recorded apart from the deck keys, with no deck rule.
            if not (e.get('description') or '').strip():
                missing_prose.append(name)
            drec = {'kind': r['kind'], 'array_size': r['array_size'],
                    'header_fill': r['default'],
                    'fixed_on_restart': bool(r['fixed_on_restart']),
                    'description': e.get('description', '')}
            if name in UNITS:
                drec['units'] = UNITS[name]
            if e.get('notes'):
                drec['notes'] = e['notes']
            derived[name] = drec
            continue
        req, cond = required_condition_for(name)
        if not e:
            no_entry.append(name)
        elif not (e.get('description') or '').strip():
            missing_prose.append(name)
        impact = IMPACT_OVERRIDE.get(name) or e.get('impact_class') or 'safe_to_default'
        # The audience tier is an interface contract, declared beside the
        # parameter prose because set_labels.f is column-72 saturated and the
        # solver has no consumer for it.  It is MANDATORY: a label without a
        # valid tier refuses the build and --check, so a new parameter cannot
        # reach the catalog, template or generator untiered.
        # Collect rather than raise inside the loop: a label with NO enrichment
        # entry also has no audience, and raising here would report the missing
        # field while hiding the missing entry that causes it.  Both populations
        # are reported once, after the loop.
        audience = e.get('audience')
        if audience not in AUDIENCE_TIERS:
            if e:
                bad_audience.append((name, audience))
            audience = 'internal'          # placeholder; the build refuses below
        rec = {
            'kind': r['kind'],
            'array_size': r['array_size'],
            'default': r['default'],
            'required': bool(req),
            'required_condition': cond,             # None if unconditional/optional
            'fixed_on_restart': bool(r['fixed_on_restart']),
            'impact_class': impact,
            'audience': audience,
            'tier': e.get('tier', 'mechanical' if impact == 'safe_to_default' else 'propose_confirm'),
            'provenance': 'source_confirmed',       # existence/default/req parsed from set_labels.f (C1)
            'semantics_provenance': e.get('semantics_provenance', 'source_confirmed'),
            'description': e.get('description', ''),
        }
        if name in STRING_EXACT:
            rec['compare_as'] = 'string_exact'   # binary mask: leading zeros significant
        if name in UNITS:
            rec['units'] = UNITS[name]
        er = e.get('enum_or_range', '')
        if er:
            rec['enum_or_range'] = er
        # machine-readable value check: curated VALUE_CHECKS wins; else parse
        # enum_or_range -- but never auto-enum a wide/uncertain selector.
        vc = VALUE_CHECKS.get(name) or ({} if name in NO_AUTO_ENUM else _parse_enum_or_range(er))
        ad = AUTHOR_DEFAULTS.get(name)
        if ad and 'min' in ad:
            vc = dict(vc); vc['min'] = ad['min']   # override the (unsafe) source-derived min
        if vc:
            rec['value_checks'] = vc
        rec.update(value_label_fields(name, rec, e, label_problems))
        if ad and 'author_default' in ad:
            # separate from the source `default` (kept = set_labels.f for verify_schema);
            # gen_deck prefers this when emitting a required safe-to-default param.
            rec['author_default'] = ad['author_default']
        if name in CONSTRAINTS:
            rec['constraints'] = CONSTRAINTS[name]
        notes = e.get('notes', '')
        if notes:
            rec['notes'] = notes
        params[name] = rec

    keys = [r for r in rows if not r.get('derived')]
    n_real = sum(r['array_size'] for r in keys if r['kind'] == 'real')
    n_int = sum(r['array_size'] for r in keys if r['kind'] == 'integer')

    schema = {
        'schema_version': 1,
        'meta': {
            'purpose': 'Authoritative machine-readable schema for warmx.inp. Single source '
                       'of truth consumed by the case-setup skill and (Phase 2) the run-gate validator.',
            'source_of_truth': 'the WARM-X solver input source -- the input label table (defaults/required/fixed) and the input validator (constraints/conditional-required). Parsed live by build_schema.py / verify_schema.py; no source line numbers are stored here.',
            'generated_by': 'stages/case-setup/scripts/build_schema.py (do not hand-edit; edit the builder + _enrichment.json and regenerate)',
            'label_count': len(keys),
            'derived_row_count': len(derived),
            'real_scalar_count': n_real,
            'integer_scalar_count': n_int,
            'total_scalar_count': n_real + n_int,
            'provenance_legend': 'C1 = confirmed in source (executed/read); C2 = inferred from docs. '
                                 'All %d parameters are source_confirmed for existence/default/required; '
                                 'a key that is not a label names no parameter, and neither does a '
                                 'derived header row.' % len(keys),
            'value_labels_legend': 'value_labels: for an enumerated key, the meaning of each '
                                   'admitted value (keys are the decimal values in the order '
                                   'of the key\'s rule), written from the solver code path the '
                                   'value selects; mask_digits: the face order and the digit '
                                   'meaning of a binary mask key.',
        },
        'audience_legend': AUDIENCE_LEGEND,
        'parser': {
            'keyword_column': 1,
            'value_column': 2,
            'comment_char': '#  (only when it is the first character of the line)',
            'blank_line_terminates_scan': True,
            'case_insensitive': True,
            'multiplier_suffixes': {'c': 100, 'k': 1000, 'm': 1000000},
            'plural_s_array_shorthand': 'e.g. "slc_xy_zs 1e4 2e4" fills slc_xy_z1, slc_xy_z2',
            'unknown_keyword_behavior': 'the solver refuses a deck key that names no parameter in every '
                                        'program that steps; a reader states it in one NOTE',
            # reader buffers, all from param_reader.f: n_rec_max = 10000,
            # i_end(30) and character(200) string1, declared in
            # param_reader.f read_params() and tested in
            # param_reader.f split_line().
            # NOTE: scrub() strips source locations from schema strings, so the note
            # below deliberately carries none.
            'max_lines': 10000,
            'max_record_elements': 30,
            'max_record_chars': 200,
            'record_limit_note': 'counting the keyword, the value and every word of a '
                                 'trailing inline annotation; the separators themselves are '
                                 'not stored. A field crossing the character bound is '
                                 'truncated and every later field is scanned but never '
                                 'stored. Column-1 "#" comment lines are exempt at any '
                                 'length and do not count toward the line limit.',
            'provenance': 'source_confirmed',
        },
        'sentinels': {'slice_real_unset': -99999, 'never_write_cadence': 1.0e9},
        'bc_pairings': BC_PAIRINGS,
        'cross_field_constraints': CROSS_FIELD,
        'forbidden_when': FORBIDDEN_WHEN,
        'required_logic': REQUIRED_LOGIC,
        'slice_diagnostic': SLICE_DIAGNOSTIC,
        'background_file': BACKGROUND_FILE,
        'parameters': params,
        'derived_header_rows': derived,
    }
    # Strip every WARM-X source-location reference before the schema is emitted;
    # keep the C1/C2 evidence tier. (Drops src/evidence/source_line keys too.)
    schema = scrub(schema)
    # Catalog prose blocks emitted by gen_catalog.py under matching family
    # headings. Added AFTER scrub: intros may legitimately cite source files.
    schema['family_intros'] = family_intros
    if no_entry or bad_audience:
        _refuse_untiered(no_entry, bad_audience)
    if label_problems:
        raise SystemExit('ERROR: value labels refused:\n  '
                         + '\n  '.join(label_problems))
    return schema, missing_prose

# ===========================================================================
# 6. Emit YAML (header comment + safe_dump body, insertion order preserved).
# ===========================================================================
HEADER = """\
# warmx.inp -- authoritative parameter schema (machine-readable).
#
# GENERATED by stages/case-setup/scripts/build_schema.py from the WARM-X solver source.
# DO NOT hand-edit: change the builder (constraints/required-logic) or
# scripts/_enrichment.json (descriptions/impact/tier) and regenerate.
#
# The WARM-X solver source is the only oracle (its input label table + input
# validator). Documentation that disagrees is reported in notes, not
# reconciled. No source file/line coordinates are stored in this file
# (they are version-brittle); the builder re-parses the source by structure.
#
# Provenance: every parameter's existence, default, kind and base-required flag is
# C1 (parsed from the label table). Constraint strings carry an inline [C1] or
# [C2] tag.
#
# Loader: stages/case-setup/scripts/schema_io.py  (load_schema()).
# Verify against source: stages/case-setup/scripts/verify_schema.py
"""

def _represent_none(dumper, _):
    return dumper.represent_scalar('tag:yaml.org,2002:null', 'null')

def emit_yaml(schema):
    if yaml is None:
        raise SystemExit('ERROR: PyYAML required to emit the schema.')
    yaml.add_representer(type(None), _represent_none)
    try:
        body = yaml.dump(schema, sort_keys=False, default_flow_style=False,
                     allow_unicode=True, width=100)
    except TypeError:
        # PyYAML < 5.1 has no sort_keys and dumps maps ALPHABETIZED --
        # a silent ~11k-line spurious re-sort of the schema that also
        # breaks the annotated template's source-order grouping (issue
        # #93 review finding).  Refuse instead of corrupting: use a
        # python3 with PyYAML >= 5.1 (the site file's WARMX_PYTHON).
        raise SystemExit('ERROR: PyYAML >= 5.1 required to emit the '
                         'schema in insertion order (this interpreter '
                         'would silently re-sort it); use a python3 '
                         "with PyYAML >= 5.1 (the site file's "
                         'WARMX_PYTHON).')
    return HEADER + '\n' + body

def _case_model_json_text():
    """case_model.json is a GENERATED mirror of case_model.yaml (PyYAML-absent
    fallback used by model_io.load_model) -- never hand-edit it."""
    if yaml is None:
        raise SystemExit('ERROR: PyYAML required to mirror case_model.yaml.')
    yml = os.path.join(os.path.dirname(HERE), 'case_model.yaml')
    data = yaml.safe_load(open(yml))
    data['_generated_by'] = ('stages/case-setup/scripts/build_schema.py from '
                             'case_model.yaml -- do not hand-edit; edit the yaml and regenerate')
    return json.dumps(data, indent=1)


# ===========================================================================
# 7. Source-citation checker (--check-citations, issues #221, #225, #233,
#    #309).
#
# Every `<file>.f:<line>` citation in the skill tree is pinned by
# scripts/citation_rules.py to the tokens that identify its rule in that
# solver file.  The sweep walks the WHOLE skill/ tree, so a citation written
# into any stage is caught the first time the gate runs.  The citations live
# in COMMENTS and in prose strings, so this works on the raw source text of
# each file, not on an AST.  Nothing here needs PyYAML, so the check runs on
# any interpreter; `--check` invokes it too, which puts every citation under
# the gate the schema already passes.
#
# THE CITATION POLICY (issues #233 and #309).  A numeric `<file>.f:N[-M]`
# solver pin may appear ONLY under skill/, where citation_rules.py pins it to
# its rule's tokens.  Everywhere else in the repository -- solver comments,
# CLAUDE.md, AGENTS.md, README.md, doc/source/** -- provenance is written in
# one of three LINELESS forms, each with its own checker:
#
#   <file>.f:N[-M][,N[-M]|/[:]N[-M]]...   a pinned line-range citation,
#                                         skill/ only  -> check_citations()
#   <file>.f <routine>()                  a routine, function, module or
#                                         program declared in that file
#                                         -> check_symbol_citations()
#   <file>.f <name> block                 the lineless named-block idiom
#                                         -> check_citations()
#   <file>.f <param> range                a deck-key range check
#                                         -> check_range_citations()
#
# and check_no_line_pins_outside_skill() enforces the prohibition over the
# tracked tree.  Bare continuation tails (`:N-M` with the file name only
# implied by the surrounding prose) are not used anywhere.  External sources
# that are not in this tree -- the GEMINI `.f90:` references in
# ionospheric_dynamics.f and the third-party iono_golden tree -- are cited
# freely and checked by nothing: the `.f90:` form cannot match a regex that
# requires ':' immediately after '.f', and the iono_golden tree is exempt by
# path.
# ===========================================================================
_RANGE_RE = r'\d+(?:-\d+)?'
_CITE_SITE = re.compile(r'\b([A-Za-z_][A-Za-z0-9_]*\.f):(%s(?:[,/]:?%s)*)'
                        % (_RANGE_RE, _RANGE_RE))
_CITE_RANGE = re.compile(r'(\d+)(?:-(\d+))?')
# The block NAME is an identifier plus the comparison/punctuation characters
# a block name may carry ('iubc_z1==11', a hyphen).  A looser `(\S+)` reads
# ordinary prose as a citation -- 'warmx.f (the block formerly inlined ...'
# in recover_pt.f matched with the block name '(the' -- which matters
# now that the sweep runs over the solver sources as well as skill/.
_BLOCK_SITE = re.compile(r'\b([A-Za-z_][A-Za-z0-9_]*\.f) '
                         r'([A-Za-z_][A-Za-z0-9_=<>!.-]*) blocks?\b')
# `<file>.f <routine>()` -- the trailing parentheses are the marker that
# separates a citation from ordinary prose ('warmx.f is a', 'check_inputs.f
# enforces'), which no other form can do for a bare identifier.
_SYMBOL_SITE = re.compile(r'\b([A-Za-z_][A-Za-z0-9_]*\.f) '
                          r'([A-Za-z_][A-Za-z0-9_]*)\(\)')
# `<file>.f <param> range` -- provenance for a deck-key range check.
_RANGE_SITE = re.compile(r'\b([A-Za-z_][A-Za-z0-9_]*\.f) '
                         r'([A-Za-z_][A-Za-z0-9_]*) ranges?\b')
# What a declaration of a cited routine is lives in citation_rules.py
# (DECL_RE, declares()), the one rule the symbol check shares with the
# readers of routine evidence.


def _cite_ranges(src_text):
    """The (a, b) line ranges of one citation site, in order; a chained tail
    contributes one pair each and a bare line number N reads as N-N.  Both
    chain separators are accepted -- ',' and '/', the latter optionally
    followed by a second ':' (the repeated-colon slash idiom the mesh
    checkers use).  Returns None when the text after the colon does not
    parse."""
    body = src_text.split(':', 1)[1]
    out = []
    for part in re.split(r'[,/]', body):
        m = _CITE_RANGE.fullmatch(part.lstrip(':'))
        if not m:
            return None
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        out.append((a, b))
    return out


def _read_text(path):
    """The file as text, or None when it is a binary/oversized artifact.

    The sweep covers the whole tree, which carries compiled products (the
    iono_golden build directory, Fortran .mod files, byte-compiled Python), so
    a suffix denylist plus a NUL-byte sniff keeps those out rather than
    decoding them into noise."""
    if path.endswith(citation_rules.SCAN_SKIP_SUFFIXES):
        return None
    try:
        if os.path.getsize(path) > citation_rules.SCAN_MAX_BYTES:
            return None
        with open(path, 'rb') as f:
            raw = f.read()
    except OSError:
        return None
    if b'\0' in raw[:4096]:
        return None
    return raw.decode('utf-8', errors='replace')


def _scan_tree():
    """Sweep skill/ once: {rel: (line_range_sites, named_block_sites)}.

    A line-range site is (line_no, citation_text, solver_file); a named-block
    site is (line_no, solver_file, block_name).  Only files carrying at least
    one of either appear."""
    out = {}
    excl = set(citation_rules.SCAN_EXCLUDE)
    for root in citation_rules.SCAN_ROOTS:
        top = os.path.normpath(os.path.join(SKILL_DIR, root))
        if not os.path.isdir(top):
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = [d for d in dirnames
                           if d not in citation_rules.SCAN_SKIP_DIRS]
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, SKILL_DIR).replace(os.sep, '/')
                if rel in excl:
                    continue
                text = _read_text(full)
                if not text:
                    continue
                sites = [(text.count('\n', 0, m.start()) + 1, m.group(0),
                          m.group(1)) for m in _CITE_SITE.finditer(text)]
                blocks = [(text.count('\n', 0, m.start()) + 1, m.group(1),
                           m.group(2)) for m in _BLOCK_SITE.finditer(text)]
                if sites or blocks:
                    out[rel] = (sites, blocks)
    return out


def _cited_files():
    """Every scanned file under skill/ that carries at least one line-range
    citation, as skill-relative POSIX paths."""
    return set(rel for rel, (sites, _blocks) in _scan_tree().items() if sites)


def _by_source(items, key):
    """Group a list into {solver file: [item, ...]}, preserving order."""
    out = {}
    for it in items:
        out.setdefault(key(it), []).append(it)
    return out


# --- the repository-wide sweep (issues #233 and #309) ---------------------
#
# The citation POLICY is defined over the files the NEXT COMMIT will carry.
# Two enumerations serve it (issue #441): the SWEEP that refuses a numeric
# pin runs over the git index (`git ls-files -c`: committed or staged) AND
# the untracked files no .gitignore rule excludes (`git ls-files -o
# --exclude-standard`), so a stray pin is refused before the file is even
# staged; the tracked-file count printed with the result counts the index
# alone, so it is a property of the commit and not of one working tree's
# untracked files.  The suite refuses an untracked, non-ignored text file
# outside skill/ by name: stage the file, ignore it or remove it.  An ignored
# run directory sitting inside the checkout is never gated, because
# --exclude-standard drops it.
# A checkout without git falls back to a directory walk.  That walk cannot read
# .gitignore, so it is a superset -- but only a usable one if it stops where
# the repository does: it does NOT descend into a nested checkout or worktree
# (any directory holding its own '.git' entry), and citation_rules.
# SCAN_SKIP_DIRS excludes the agent-worktree root '.claude'.  Without those
# two rules the walk enumerated this checkout's .claude/worktrees/agent-*
# copies, whose own skill/ trees are re-rooted and therefore lose the
# skill/-prefix exemption -- a measured 1911 false reports.  Which
# enumeration ran is printed with the result, so a silent degradation to the
# fallback is visible to the reader.
_TRACKED_CACHE = {}


def _git_ls_files(*flags):
    raw = subprocess.check_output(['git', 'ls-files', '-z'] + list(flags),
                                  cwd=REPO_DIR, stderr=subprocess.PIPE)
    return set(p.decode('utf-8', 'replace') for p in raw.split(b'\0') if p)


def _tracked_files():
    """(repo-relative POSIX paths to sweep, the subset that is untracked,
    how they were enumerated).

    The paths are the git index -- committed or staged -- plus the untracked
    files no .gitignore rule excludes; the second element names the latter,
    which the sweep reads but the tracked-file count omits.  Binary and
    oversized artifacts are dropped later by _read_text's suffix list, size
    cap and NUL sniff.  Without git (a snapshot export) a directory walk
    stands in and every file counts as tracked."""
    try:
        index = _git_ls_files('-c')
        untracked = _git_ls_files('-o', '--exclude-standard') - index
        if index:
            return (sorted(index | untracked), sorted(untracked),
                    'git ls-files -c -o --exclude-standard')
    except (OSError, subprocess.CalledProcessError):
        pass
    rels = []
    for dirpath, dirnames, filenames in os.walk(REPO_DIR):
        keep = []
        for d in dirnames:
            if d in citation_rules.SCAN_SKIP_DIRS or d == '.git':
                continue
            # A nested checkout or worktree: its files belong to another
            # repository (or to another copy of this one) and are not
            # tracked here, so the sweep stops at it.
            if os.path.exists(os.path.join(dirpath, d, '.git')):
                continue
            keep.append(d)
        dirnames[:] = keep
        for fn in filenames:
            rel = os.path.relpath(os.path.join(dirpath, fn), REPO_DIR)
            rels.append(rel.replace(os.sep, '/'))
    return sorted(rels), [], 'directory walk'


def _tracked_text():
    """({repo-relative path: text}, how the tree was enumerated).

    Read once per process.  Binary and oversized artifacts are dropped by
    _read_text; the third-party trees of SCAN_EXEMPT_PREFIXES and the two
    SCAN_EXCLUDE files (this gate's own table and its test, whose citation
    strings are data and deliberately-stale fixtures) are dropped by path.
    The untracked subset that survived those filters is kept beside the
    texts for untracked_text_paths().
    """
    # Keyed on REPO_DIR, so a test that points the checkers at a fixture tree
    # gets its own entry and cannot poison the live-tree one (or be poisoned
    # by it).
    if REPO_DIR not in _TRACKED_CACHE:
        rels, untracked, how = _tracked_files()
        out = {}
        for rel in rels:
            if rel.startswith(citation_rules.SCAN_EXEMPT_PREFIXES):
                continue
            if rel in citation_rules.SCAN_EXCLUDE_REPO:
                continue
            text = _read_text(os.path.join(REPO_DIR, rel))
            if text is None:
                continue
            out[rel] = text
        _TRACKED_CACHE[REPO_DIR] = (out, how,
                                    sorted(r for r in untracked if r in out))
    return _TRACKED_CACHE[REPO_DIR][:2]


def untracked_text_paths():
    """The untracked, non-ignored text files the sweep read but the printed
    tracked-file count does not include (issue #441): what the suite asks
    to stage, ignore or remove."""
    _tracked_text()
    return list(_TRACKED_CACHE[REPO_DIR][2])


# The repair named in every prohibition message, so the reader is told what
# to write instead of only what is refused.
_LINELESS_FORMS = ('write it lineless instead -- "<file>.f <routine>()" for '
                   'a routine, function, module or program, "<file>.f <name> '
                   'block" for a named region, "<file>.f <param> range" for '
                   'a deck-key range check')


def check_no_line_pins_outside_skill():
    """The numeric-pin prohibition (issues #233 and #309).

    A `<file>.f:N[-M]` solver pin may appear ONLY under skill/, where
    citation_rules.py pins it to its rule's tokens.  Anywhere else in the
    tracked tree -- solver comments, CLAUDE.md, AGENTS.md, README.md,
    doc/source/** -- it rots unwatched: the measured population before this
    gate was 34 pins in six solver sources, 26 of them off-target and two
    citing code that had moved to another file entirely.

    The GEMINI `.f90:` references are structurally exempt (the regex requires
    ':' immediately after '.f') and the third-party iono_golden tree is
    exempt by path.

    Returns (problems, n_scanned, how) -- n_scanned counts the INDEX files
    outside skill/ (the untracked files are swept for problems but not
    counted, see untracked_text_paths()), and `how` names the enumeration
    that ran ('git ls-files -c -o --exclude-standard' or 'directory walk'),
    so a checkout that silently degraded to the fallback says so in the
    result line.
    """
    texts, how = _tracked_text()
    untracked = set(untracked_text_paths())
    problems = []
    n_scanned = 0
    for rel in sorted(texts):
        if rel.startswith('skill/'):
            continue
        if rel not in untracked:
            n_scanned += 1
        text = texts[rel]
        for m in _CITE_SITE.finditer(text):
            problems.append('%s:%d: %s -- a numeric solver pin outside '
                            'skill/ is refused: %s'
                            % (rel, text.count('\n', 0, m.start()) + 1,
                               m.group(0), _LINELESS_FORMS))
    return problems, n_scanned, how


def check_symbol_citations():
    """The `<file>.f <routine>()` form (issue #233 population 2).

    Table-free: the named file must exist in the solver source tree and must
    declare the identifier as a subroutine, function, module, program or
    entry (citation_rules.declares()).  The trailing parentheses are the
    marker -- a bare `<file>.f
    <word>` cannot be told from ordinary prose ("warmx.f is a", "check_inputs
    .f enforces"), of which the solver comments carry about a hundred.

    Scope is the whole tracked tree, skill/ included.  The file is found
    by its base name through the locator.  Returns (problems, n_sites).
    """
    sources = _source_index()
    texts, _how = _tracked_text()
    problems = []
    n_sites = 0
    for rel in sorted(texts):
        text = texts[rel]
        for m in _SYMBOL_SITE.finditer(text):
            n_sites += 1
            line_no = text.count('\n', 0, m.start()) + 1
            fname, ident = m.group(1), m.group(2)
            path = sources.get(fname)
            if path is None:
                problems.append('%s:%d: %s names %s, which does not exist '
                                'in %s' % (rel, line_no, m.group(0), fname,
                                           SRC))
                continue
            with open(path, encoding='utf-8', errors='replace') as f:
                whole = f.read()
            if not citation_rules.declares(whole, ident):
                problems.append('%s:%d: %s -- %s declares no subroutine, '
                                'function, module, program or entry named '
                                '%r (renamed, moved or deleted?)'
                                % (rel, line_no, m.group(0), fname, ident))
    return problems, n_sites


def check_range_citations(labels=None):
    """The `<file>.f <param> range` form (issue #233 population 2).

    Table-free like the symbol check: the parameter must still be a live
    label in set_labels.f AND its token must appear in the cited file.  That
    is the retirement class the form has actually suffered -- i_slc_amr,
    i_amr_out and i_iono_zband were removed from the deck while citations
    naming their range checks stayed behind.  Asserting the token sits inside
    its OWN rule block would need per-parameter tokens, i.e. the table this
    form exists to avoid; the scope is recorded rather than widened.

    Scope is the whole tracked tree; the file is found by its base name
    through the locator.  Returns (problems, n_sites).
    """
    if labels is None:
        labels = set(r['name'] for r in parse_set_labels())
    sources = _source_index()
    texts, _how = _tracked_text()
    problems = []
    n_sites = 0
    _cache = {}
    for rel in sorted(texts):
        text = texts[rel]
        for m in _RANGE_SITE.finditer(text):
            n_sites += 1
            line_no = text.count('\n', 0, m.start()) + 1
            fname, param = m.group(1), m.group(2)
            if param not in labels:
                problems.append('%s:%d: %s names %r, which is not a live '
                                'label in set_labels.f (retired or '
                                'misspelled?)'
                                % (rel, line_no, m.group(0), param))
                continue
            if fname not in _cache:
                path = sources.get(fname)
                if path is not None:
                    with open(path, encoding='utf-8', errors='replace') as f:
                        _cache[fname] = f.read()
                else:
                    _cache[fname] = None
            whole = _cache[fname]
            if whole is None:
                problems.append('%s:%d: %s names %s, which does not exist '
                                'in %s' % (rel, line_no, m.group(0), fname,
                                           SRC))
                continue
            # Token boundary, not containment: where one live label is a
            # prefix of another (i_amr / i_amr_budget, i_amr_subcycle,
            # i_amr_spinup) a raw substring test is vacuous -- the citation
            # would stay green after the rule it names had been deleted, as
            # long as any longer label sharing the characters survived.
            if not re.search(r'\b%s\b' % re.escape(param), whole):
                problems.append('%s:%d: %s -- %s no longer mentions %r'
                                % (rel, line_no, m.group(0), fname, param))
    return problems, n_sites


# A citation must sit on ONE line: the four checkers above are per-line
# regexes over raw text, so a `<file>.f` left at the end of a line with its
# routine name, block name, range keyword or line number on the NEXT line is
# invisible to every one of them -- which is how a cart_mesh.f zone-count
# citation had gone ungated, and how a warmx.f "history block" citation
# naming a block that has no registry row survived a landing.  The head is
# the file name at end of line; the tail is the next non-blank line's first
# token after an optional comment prefix (fixed-form c/C/*/!, a deck or
# script '#') and the optional run of asterisks of the solver's banner
# comments ('c   *** '), behind which 25 splits had gone unseen until the
# follow-up of issue #458 -- two of them wrong: a warmx.f block with no
# registry row and a grid_metrics.f routine that does not exist.
_SPLIT_HEAD = re.compile(r'\b([A-Za-z_][A-Za-z0-9_]*\.f)[ \t]*$')
_SPLIT_TAIL = re.compile(r'^[ \t]*(?:[cC*!#]+[ \t]+)?(?:\*+[ \t]+)?'
                         r'(?:([A-Za-z_][A-Za-z0-9_]*\(\))'
                         r'|([A-Za-z_][A-Za-z0-9_=<>!.-]* blocks?\b)'
                         r'|([A-Za-z_][A-Za-z0-9_]* ranges?\b)'
                         r'|(:\d+(?:-\d+)?))')


def check_split_citations():
    """The one-line rule (issue #309).

    Reports a `<file>.f` at the end of a line whose next non-blank line
    opens with a citation tail -- `<routine>()`, `<name> block`, `<param>
    range` or `:N[-M]`.  Joined, each of those is a citation one of the
    other arms would check; split across a line break it is checked by
    nothing, so the split is the one way a citation can be both wrong and
    green.  Scope is the whole tracked tree.  Returns (problems, n_pairs)
    with n_pairs the number of head candidates examined.
    """
    texts, _how = _tracked_text()
    problems = []
    n_pairs = 0
    for rel in sorted(texts):
        lines = texts[rel].split('\n')
        for i, line in enumerate(lines):
            m = _SPLIT_HEAD.search(line)
            if not m:
                continue
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j >= len(lines):
                continue
            n_pairs += 1
            t = _SPLIT_TAIL.match(lines[j])
            if not t:
                continue
            tail = next(g for g in t.groups() if g)
            problems.append('%s:%d: "%s" ends the line and "%s" opens line '
                            '%d -- a citation must sit on ONE line, or no '
                            'checker sees it; join them as "%s %s"'
                            % (rel, i + 1, m.group(1), tail, j + 1,
                               m.group(1), tail))
    return problems, n_pairs


def _src_block_sites():
    """Named-block citations OUTSIDE skill/, as (rel, line, file, name).

    The idiom is not skill-only: the issue #233 conversion of the solver's
    numeric pins introduced warmx.f blocks and rhs_fluxes.f blocks, and
    amr_reflux_apply.f cites the rhs_fluxes.f rhs3_energy_row block.  They go through the same NAMED_BLOCK_RULES existence check as
    the skill sites.
    """
    texts, _how = _tracked_text()
    out = []
    for rel in sorted(texts):
        if rel.startswith('skill/'):
            continue
        text = texts[rel]
        for m in _BLOCK_SITE.finditer(text):
            out.append((rel, text.count('\n', 0, m.start()) + 1,
                        m.group(1), m.group(2)))
    return out


def check_citations(verbose=True):
    """Verify every pinned citation against the live solver sources.

    Fails when a cited range does not contain its rule's tokens, when a range
    is out of bounds or inverted, when a range is wider than
    citation_rules.MAX_RANGE_WIDTH without being an allowed envelope block,
    when a chained tail does not parse, when a cited solver file does not
    exist, when a named-block citation names an unpinned block, or when the
    citation sites and the table rows disagree in either direction.

    Rows are matched to sites positionally WITHIN each cited solver file, so a
    skill file may list its per-file groups in any order (issue #225).

    An absent solver source tree is a FAILURE, not a silent pass: this gate
    exists to catch citations that no longer resolve, and a checker that
    cannot read the source has verified nothing.  Point WARMX_SRC at the tree
    to run it against a checkout elsewhere.  A cited file is found by its base
    name through the locator (src_tree.py); a base name the tree holds twice
    fails the check, since a citation could not tell the two apart.
    """
    problems = []
    if not os.path.isfile(CHECK_INPUTS):
        print('CITATION CHECK UNAVAILABLE: no solver source at %s '
              '(set WARMX_SRC to the WARM-X src/ directory).' % CHECK_INPUTS)
        return False
    try:
        sources = _source_index()
    except src_tree.SourceError as exc:
        print('CITATION DRIFT: the solver tree cannot be indexed: %s' % exc)
        return False

    _cache = {}

    def solver_lines(fname):
        """The cited solver file's lines, read once; None when absent."""
        if fname not in _cache:
            path = sources.get(fname)
            if path is not None:
                with open(path, encoding='utf-8', errors='replace') as f:
                    _cache[fname] = f.readlines()
            else:
                _cache[fname] = None
        return _cache[fname]

    tree = _scan_tree()
    table = citation_rules.SOURCE_CITATIONS
    on_disk = set(rel for rel, (sites, _b) in tree.items() if sites)
    for rel in sorted(on_disk - set(table)):
        problems.append('%s: carries solver-source citations but has no row '
                        'group in citation_rules.py' % rel)
    for rel in sorted(set(table) - on_disk):
        path = os.path.join(SKILL_DIR, rel)
        if not os.path.exists(path):
            problems.append('%s: pinned in citation_rules.py but the file is '
                            'absent' % rel)
        else:
            problems.append('%s: pinned in citation_rules.py but carries no '
                            'solver-source citation' % rel)

    n_sites = 0
    n_ranges = 0
    cited_sources = set()
    for rel in sorted(set(table) & on_disk):
        sites_by_src = _by_source(tree[rel][0], lambda s: s[2])
        rows_by_src = _by_source(table[rel],
                                 lambda r: r[1].split(':', 1)[0])
        for fname in sorted(set(rows_by_src) - set(sites_by_src)):
            problems.append('%s: %d table row(s) pin %s but the file carries '
                            'no %s citation'
                            % (rel, len(rows_by_src[fname]), fname, fname))
        for fname in sorted(sites_by_src):
            cited_sources.add(fname)
            sites = sites_by_src[fname]
            rows = rows_by_src.get(fname, [])
            if len(sites) != len(rows):
                problems.append('%s: %d %s citation site(s) but %d table '
                                'row(s) -- add or remove the matching row'
                                % (rel, len(sites), fname, len(rows)))
            lines = solver_lines(fname)
            if lines is None:
                problems.append('%s: cites %s, which does not exist in %s'
                                % (rel, fname, SRC))
                continue
            n_lines = len(lines)
            for i, (line_no, site, _f) in enumerate(sites):
                n_sites += 1
                if i >= len(rows):
                    problems.append('%s:%d: %s has no table row'
                                    % (rel, line_no, site))
                    continue
                rule, want, tokens = rows[i]
                if site != want:
                    problems.append('%s:%d: cites %s but the table row %r '
                                    'pins %s' % (rel, line_no, site, rule,
                                                 want))
                    continue
                ranges = _cite_ranges(site)
                if ranges is None:
                    problems.append('%s:%d: %s (%s) is not a well-formed line '
                                    'citation' % (rel, line_no, site, rule))
                    continue
                per_range = citation_rules.normalized_tokens(tokens,
                                                             len(ranges))
                if len(per_range) != len(ranges):
                    problems.append('%s:%d: %s (%s) cites %d range(s) but the '
                                    'table gives %d token list(s)'
                                    % (rel, line_no, site, rule, len(ranges),
                                       len(per_range)))
                    continue
                for (a, b), toks in zip(ranges, per_range):
                    n_ranges += 1
                    if not (1 <= a <= b <= n_lines):
                        problems.append('%s:%d: %s (%s) range %d-%d is '
                                        'inverted or outside %s (1..%d)'
                                        % (rel, line_no, site, rule, a, b,
                                           fname, n_lines))
                        continue
                    width = b - a + 1
                    if (width > citation_rules.MAX_RANGE_WIDTH
                            and site not in citation_rules.WIDE_RANGE_ALLOW):
                        problems.append('%s:%d: %s (%s) spans %d lines (bound '
                                        '%d): a citation is provenance for '
                                        'ONE rule, so narrow it to the rule\'s'
                                        ' own block or add it to '
                                        'WIDE_RANGE_ALLOW with the reason'
                                        % (rel, line_no, site, rule, width,
                                           citation_rules.MAX_RANGE_WIDTH))
                        continue
                    span = ''.join(lines[a - 1:b])
                    missing = [t for t in toks if t not in span]
                    if missing:
                        problems.append('%s:%d: %s (%s): %s:%d-%d does not '
                                        'contain %s'
                                        % (rel, line_no, site, rule, fname,
                                           a, b,
                                           ', '.join(repr(t)
                                                     for t in missing)))

    # --- the lineless `<file>.f <name> block` idiom -----------------------
    # Skill sites first (keyed skill-relative, as the messages above), then
    # the sites outside skill/ (keyed repository-relative): the solver carries
    # the idiom too, and the issue #233 conversion of its numeric pins added
    # eleven of them.
    n_blocks = 0
    seen_blocks = set()
    block_sites = [(rel, line_no, fname, name)
                   for rel in sorted(tree)
                   for line_no, fname, name in tree[rel][1]]
    block_sites += _src_block_sites()
    for rel, line_no, fname, name in block_sites:
        n_blocks += 1
        rules = citation_rules.NAMED_BLOCK_RULES.get(fname)
        if rules is None or name not in rules:
            problems.append('%s:%d: names the %s "%s block", which has no '
                            'row in citation_rules.NAMED_BLOCK_RULES'
                            % (rel, line_no, fname, name))
            continue
        seen_blocks.add((fname, name))
        lines = solver_lines(fname)
        if lines is None:
            problems.append('%s:%d: names a block of %s, which does not '
                            'exist in %s' % (rel, line_no, fname, SRC))
            continue
        whole = ''.join(lines)
        missing = [t for t in rules[name] if t not in whole]
        if missing:
            problems.append('%s:%d: the %s "%s block" is gone -- %s no '
                            'longer contains %s'
                            % (rel, line_no, fname, name, fname,
                               ', '.join(repr(t) for t in missing)))
    for fname, blocks in sorted(citation_rules.NAMED_BLOCK_RULES.items()):
        for name in sorted(blocks):
            if (fname, name) not in seen_blocks:
                problems.append('citation_rules.NAMED_BLOCK_RULES has a dead '
                                'entry: nothing cites the %s "%s block"'
                                % (fname, name))

    # --- the four repository-wide arms (issues #233 and #309) -------------
    pin_problems, n_scanned, how = check_no_line_pins_outside_skill()
    sym_problems, n_symbols = check_symbol_citations()
    rng_problems, n_rangec = check_range_citations()
    spl_problems, n_splits = check_split_citations()
    problems += pin_problems + sym_problems + rng_problems + spl_problems

    if problems:
        print('CITATION DRIFT: %d problem(s) against %s (tree enumerated by '
              '%s)' % (len(problems), SRC, how))
        for p in problems:
            print('  - %s' % p)
        return False
    if verbose:
        print('OK: %d citation site(s) / %d line range(s) into %d solver '
              'file(s) from %d skill file(s), plus %d named-block citation(s),'
              ' all contain their rule.'
              % (n_sites, n_ranges, len(cited_sources),
                 len(set(table) & on_disk), n_blocks))
        untracked = [r for r in untracked_text_paths()
                     if not r.startswith('skill/')]
        print('OK: %d symbol citation(s) and %d parameter-range citation(s) '
              'resolve; no numeric solver pin in the %d tracked file(s) '
              'outside skill/%s.'
              % (n_symbols, n_rangec, n_scanned,
                 ' (and in %d untracked, non-ignored file(s) swept but not '
                 'counted: %s)' % (len(untracked), ' '.join(untracked))
                 if untracked else ''))
        print('OK: no citation split across a line break (%d line-ending '
              '"<file>.f" candidate(s) examined); tree enumerated by %s.'
              % (n_splits, how))
    return True


def main():
    if _SOURCE_ERROR is not None:
        print('SOURCE TREE REFUSED: %s' % _SOURCE_ERROR)
        sys.exit(1)
    if '--check-citations' in sys.argv:
        sys.exit(0 if check_citations() else 1)
    schema, missing = build()
    text = emit_yaml(schema)
    json_out = OUT[:-5] + '.json' if OUT.endswith('.yaml') else OUT + '.json'
    json_text = json.dumps(schema, indent=1)
    model_out = os.path.join(os.path.dirname(HERE), 'case_model.json')
    model_text = _case_model_json_text()
    freg_out = os.path.join(CASE_DIR, 'field_registry.json')
    freg_text = field_registry_json_text()
    if '--check' in sys.argv:
        # Every rule-table row has its table's shape (TABLE_SHAPES): a row
        # the validator cannot read fails here, not on a deck (issue #347).
        shp = check_table_shapes()
        if shp:
            for m in shp:
                print('TABLE SHAPE: %s' % m)
            sys.exit(1)
        # The citation gate rides the schema gate: a check_inputs.f edit that
        # invalidates a citation fails here even though the citations are
        # scrubbed out of every generated artifact (issue #221).
        if not check_citations():
            sys.exit(1)
        drift = []
        cur = open(OUT).read() if os.path.exists(OUT) else ''
        if cur.strip() != text.strip():
            drift.append('warmx_inp_schema.yaml')
        cur = open(json_out).read() if os.path.exists(json_out) else ''
        if cur.strip() != json_text.strip():
            drift.append('warmx_inp_schema.json')
        cur = open(model_out).read() if os.path.exists(model_out) else ''
        if cur.strip() != model_text.strip():
            drift.append('case_model.json')
        cur = open(freg_out).read() if os.path.exists(freg_out) else ''
        if cur.strip() != freg_text.strip():
            drift.append('field_registry.json')
        if drift:
            print('DRIFT: committed %s differ(s) from a fresh build.' % ', '.join(drift))
            sys.exit(1)
        print('OK: schema + json mirrors match a fresh build from source.')
        return
    with open(OUT, 'w') as f:
        f.write(text)
    # JSON mirrors: let schema_io/model_io work even without PyYAML.
    with open(json_out, 'w') as f:
        f.write(json_text)
    with open(model_out, 'w') as f:
        f.write(model_text)
    with open(freg_out, 'w') as f:
        f.write(freg_text)
    print('wrote %s' % OUT)
    print('wrote %s' % json_out)
    print('wrote %s' % model_out)
    print('wrote %s' % freg_out)
    print('parameters: %d' % len(schema['parameters']))
    if missing:
        # A label with no entry at all, or with no audience tier, already
        # refused the build; what can still reach here is a tiered entry with
        # an empty description -- a soft warning, since the artifacts render.
        print('WARNING: %d label(s) carry an _enrichment.json entry with no '
              'description: %s'
              % (len(missing), ', '.join(missing[:20]) + (' ...' if len(missing) > 20 else '')))

if __name__ == '__main__':
    main()
