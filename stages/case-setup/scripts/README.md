# case-setup scripts

Two kinds: the case-authoring pipeline (the first three run for every case;
`deck_annotate.py` only for a deck written by hand) and the schema/build-time
tooling (run only when the solver source or schema changes).
The single source of truth is `../warmx_inp_schema.yaml`; everything else is
generated from or validated against it.

## Case-authoring pipeline (run these, in order)

| script | role | invocation |
|---|---|---|
| `gen_deck.py` | generate `warmx.inp` from a case-spec: bakes the two-axis flags, fills safe defaults, **elicits** missing high-impact fields (exit 3), refuses unknown keys, self-validates | `python3 gen_deck.py case-spec.json -o warmx.inp` |
| `validate_deck.py` | schema-driven deck validation: required-logic, enums/ranges, BC pairings, the grid class against `grid.inp`, slice, box and station coordinates against the mesh's cell centres, unknown-key rejection, the rules keyed on the form, gravity law and records of a staged `background.neutral` (the schema's file-derived fields, read through `assimilation/scripts/wind_file.py`), and the load refusals that read a staged `grid.dat` or `background.neutral` beside the deck or named by option, else named as unchecked (exit 0 = valid) | `python3 validate_deck.py warmx.inp [grid.inp] [--grid F] [--neutral F]` |
| `check_dims.py` | grid-dimension consumption check: `Nx/Ny/Nz` (+`z0`) in `warmx.inp` equal the grid's `grid.inp` (exit 0 = match) | `python3 check_dims.py grid.inp warmx.inp` |
| `orographic_regime.py` | the orographic regime of a terrain case from its staged `grid.dat` and lattice `background.neutral` over every frame of the window (N h/U in the advisory's and two continuum conventions, a N/U, U/(f a), Ri, the Scorer parameter, wind reversals, the source's resolution): the `regime` of the specification's `lower_boundary` record, which `spec_check.py` re-derives ([case-spec.md](../reference/case-spec.md) §3.2, §3.4) | `python3 orographic_regime.py <run_dir> [--spec case-spec.json] [--json]` |
| `deck_annotate.py` | rewrite a HAND-WRITTEN `warmx.inp` into the deck anatomy below, changing no value the solver reads; `--check` is the drift gate (exit 0 = already in the anatomy) | `python3 deck_annotate.py warmx.inp -o warmx.inp [--mesh grid.inp]` |

Libraries (import, don't run):

| module | role |
|---|---|
| `schema_io.py` | the ONE schema loader (`load_schema()`, `is_known_label()`); PyYAML-absent fallback reads `warmx_inp_schema.json`. run-gate `deck_check.py` imports it |
| `model_io.py` | loads `case_model.yaml`; resolves `{excitation, background}` → flag overlay; enforces intra-axis exclusions + the illegal cell |

## Build-time / maintenance (only when solver source or schema changes)

| script | role | invocation |
|---|---|---|
| `build_schema.py` | (re)generate `warmx_inp_schema.yaml` + JSON mirrors from the solver source (`set_labels.f`/`check_inputs.f` + `_enrichment.json`); `--check-citations` (also inside `--check`) verifies every `<file>.f:N[-M]` and named-block source citation under `skill/` against `citation_rules.py` — all cited solver files, not just `check_inputs.f` (issues #221/#225) | `python3 build_schema.py` (`--check` = drift guard, no write; `--check-citations` = citation gate alone) |
| `verify_schema.py` | C1 guard: independently re-parse the solver parser table and assert the committed schema matches (exit 0 = consistent; `WARMX_SRC` overrides source tree) | `python3 verify_schema.py` |
| `gen_catalog.py` | regenerate BOTH human catalogs from the schema: `warmx/reference/warmx-inp-parameters.md` (Markdown) and `doc/source/user/parameter_reference.rst` (the rendered manual page) | `python3 gen_catalog.py` |
| `gen_template.py` | regenerate the annotated full-parameter template `../warmx_inp.template.annotated`, which IS tracked: it is the all-parameter skeleton a person authoring `warmx.inp` by hand starts from (`doc/source/user/configuring.rst`). The agent authors with `gen_deck.py` instead | `python3 gen_template.py` |
| `check_single_source.py` | fails if any second typed parameter list re-appears anywhere in the skill | `python3 check_single_source.py` |

## The deck anatomy

Every deck this repository ships or generates has the same layout, so a
hand-authored deck and a generated one read the same way:

    <leading narrative / provenance comment block>
    # --- FAMILY ---                    one per functional family, in FAMILIES order
    #   case note: <this deck's own note about the family>
    <case records>                      the user tier: what the case IS
    # expert controls:
    <expert records>                    numerical/solver/stability, defensible defaults
    # internal controls (override only):
    <internal records>                  implementation choices, calibrations, instruments

Rules:

- the families and their order are `gen_template.FAMILIES`; the tier sub-blocks
  and their headings are `gen_template.TIER_HEADS`/`by_tier`, so the deck, the
  parameter catalog and the annotated template stay in ONE order;
- each record carries exactly ONE inline comment -- the author's own text when
  the source line has one, otherwise the schema's trimmed purpose statement
  (with its unit marker; the untrimmed prose stays in the catalog);
- a record the schema requires under THIS deck's own flag values
  (`gen_deck.required_set` on the deck's parsed map) is tagged `[REQ]` right
  after the `#`.  There is no per-record tier tag: the record buffer is
  clamped and the sub-block heading already carries the tier;
- values are the RAW token the author wrote (`i_sponge 000001`, `100k`,
  `1.0e-6` all survive verbatim), a plural-`s` array line is kept verbatim as
  one record at its base key's position, and there is never a blank line;
- every record goes through `gen_template.deck_record`, the stage's one
  clamp-safe emitter, so no record can overrun the reader's 30-field /
  200-character buffers (issue #212).

`gen_deck.py` writes that anatomy from a case spec; `deck_annotate.py` writes
it from an existing deck.  A deck with a `case-spec.json` beside it is
regenerated, never annotated -- `tests/test_deck_anatomy.py` requires it to be
byte-identical to its own regeneration, and requires every shipped deck to be
idempotent under `deck_annotate.py --check`.

### What `deck_annotate.py` guarantees, and what it refuses

Two verification arms run on the emitted text BEFORE anything is written, and
either one failing discards the output (exit 2):

- **A** -- `validate_deck.parse_deck`'s `{keyword: value}` map is identical,
  with no duplicate, no parse failure and no new warning;
- **B** -- the multiset of `(canonical keyword, raw value token)` pairs is
  identical.  Arm A alone cannot see a value *notation* rewrite, because
  `parse_deck` returns numbers: `000001` and `1`, `100k` and `100000`,
  `1.0e-6` and `1e-06` all compare equal there.

With `--mesh`, the validator's verdict must also be unchanged.  The tool
refuses (exit 1, nothing written) any input whose raw tokens cannot be trusted
or replayed: a parse failure, a duplicate keyword (`parse_deck` resolves
first-wins, the solver last-wins), an interior blank line (it terminates the
solver's scan), an unknown keyword, a `<placeholder>` value, an
indented keyword, a missing trailing newline, and a deck with no leading
comment block -- the provenance header is authored, never synthesised.
