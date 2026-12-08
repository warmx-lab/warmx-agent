"""One deck anatomy for every deck WARM-X ships or generates.

Every `warmx.inp` in the repository -- the five generated from a case spec and
the eight hand-written ones -- carries the same layout: a leading narrative /
provenance comment block, then one `# --- FAMILY ---` banner per functional
family (gen_template.FAMILIES) with the case records first and the
`# expert controls:` / `# internal controls (override only):` sub-blocks after
them (gen_template.by_tier), each record carrying ONE inline comment and, when
this deck's own flag values make it required, the tag `[REQ]`.

Two emitters produce that anatomy -- gen_deck.py from a case spec and
deck_annotate.py from an existing deck -- so the gate has two halves:

  * every shipped deck is IDEMPOTENT under `deck_annotate.py --check` (the tool
    reproduces it byte for byte, which is what makes the anatomy a drift gate
    rather than a one-off reformat), and
  * every deck that has a case spec beside it is BYTE-IDENTICAL to its own
    regeneration, so a generated deck can never drift from its spec unnoticed.

The module SKIPS when the example tree is absent.
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

import gen_deck
import schema_io
import validate_deck as vd
from conftest import EXAMPLES, example_decks, example_specs
from gen_template import FAMILIES, FORMER_TITLES, TIER_HEADS

import deck_annotate as da

DECKS = example_decks()
SPECS = example_specs()
SCRIPTS = os.path.normpath(os.path.join(os.path.dirname(EXAMPLES),
                                        "stages", "case-setup", "scripts"))
P = schema_io.get_parameters()
TITLES = [t for t, _n in FAMILIES]
HEADINGS = [h for _t, h in TIER_HEADS if h]

pytestmark = pytest.mark.skipif(not DECKS,
                                reason="example decks not present at %s" % EXAMPLES)


def _records(path):
    """[(line number, keyword, canonical keyword, tag or '')] for one deck."""
    out = []
    for i, raw in enumerate(open(path), 1):
        line = raw.rstrip("\n")
        if line.startswith("#") or not line.strip():
            continue
        toks = [t for t in vd._SEPS.split(line) if t]
        tag = ""
        if "#" in line:
            m = re.match(r"^\[(REQ)\]", line.split("#", 1)[1].strip())
            tag = m.group(1) if m else ""
        out.append((i, toks[0], vd.canon(toks[0]), tag))
    return out


# --------------------------------------------------------------------------
# the two emitters agree with the artifacts on disk
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name,deck,mesh", DECKS, ids=[d[0] for d in DECKS])
def test_shipped_deck_is_idempotent_under_the_annotator(name, deck, mesh):
    """`deck_annotate.py --check` exits 0: the shipped bytes ARE the anatomy.

    This is the drift gate. It also proves the tool is safe to re-run on a deck
    a user has edited: re-annotating changes only what the edit changed.
    """
    r = subprocess.run([sys.executable,
                        os.path.join(SCRIPTS, "deck_annotate.py"), deck,
                        "--check"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, "%s: %s" % (name, r.stderr.decode())


@pytest.mark.skipif(not SPECS, reason="no shipped case-spec to regenerate")
@pytest.mark.parametrize("name,spec", SPECS, ids=[s[0] for s in SPECS])
def test_generated_deck_is_byte_identical_to_its_regeneration(name, spec, tmp_path):
    """A deck with a case spec beside it is exactly what the generator writes
    from that spec -- not merely key-for-key equal to it.

    Before this gate the four ALO2D decks and AndesALO were all stale: they
    still carried an `# --- OTHER (uncategorized) ---` block the current
    generator cannot produce, and AndesALO's spec had dropped two keys
    (n_skip_slc, slc_xz_y1) its deck still set.
    """
    out = tmp_path / "warmx.inp"
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gen_deck.py"),
                        spec, "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stderr.decode()
    deck = os.path.join(os.path.dirname(spec), "warmx.inp")
    assert out.read_text() == open(deck).read(), (
        "%s: the committed deck is not what its case spec generates" % name)


# --------------------------------------------------------------------------
# the anatomy itself
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name,deck,mesh", DECKS, ids=[d[0] for d in DECKS])
def test_family_banners_are_canonical_ordered_and_unique(name, deck, mesh):
    """Every `# --- ... ---` line is a FAMILIES title, appears AT MOST ONCE,
    and the banners run in FAMILIES order.

    A duplicated banner is the leading-block boundary defect: reading the
    header as 'every leading # line' consumes the deck's own first banner and
    emits it twice (it would fire on 7 of the 13 shipped decks).
    """
    got = [da.banner_text(ln.rstrip("\n"))
           for ln in open(deck) if ln.startswith("# --- ")]
    assert got, name
    assert len(got) == len(set(got)), (name, got)
    for t in got:
        assert t in TITLES, (name, t)
    assert got == [t for t in TITLES if t in set(got)], (name, got)


@pytest.mark.parametrize("name,deck,mesh", DECKS, ids=[d[0] for d in DECKS])
def test_tier_sub_blocks_are_ordered_and_group_the_right_records(name, deck, mesh):
    """Inside a family the case records come first, then the expert sub-block,
    then the internal one -- each heading at most once per family, in
    TIER_HEADS order, and every record under it of that audience tier."""
    tier, seen, order = "user", set(), []
    for raw in open(deck):
        line = raw.rstrip("\n")
        if line.startswith("# --- "):
            tier, seen, order = "user", set(), []
            continue
        if line.rstrip() in HEADINGS:
            t = [k for k, h in TIER_HEADS if h == line.rstrip()][0]
            assert t not in seen, (name, line)
            seen.add(t)
            order.append(t)
            assert order == [k for k, _h in TIER_HEADS if k in seen], (name, order)
            tier = t
            continue
        if line.startswith("#") or not line.strip():
            continue
        bn = vd.base_name(vd.canon(line.split()[0]))
        assert P[bn].get("audience") == tier, (name, line.split()[0], tier)


@pytest.mark.parametrize("name,deck,mesh", DECKS, ids=[d[0] for d in DECKS])
def test_deck_shape_rules_hold(name, deck, mesh):
    """No interior blank line (one ends the solver's scan), exactly one
    trailing newline, a leading comment block, and no record that overruns the
    reader's record buffers."""
    text = open(deck).read()
    assert text.endswith("\n") and not text.endswith("\n\n"), name
    body = text.split("\n")[:-1]
    assert not [i for i, l in enumerate(body) if not l.strip()], name
    assert body[0].startswith("#"), name
    assert not [l for l in body
                if not l.startswith("#") and vd.record_overflow(l)], name


@pytest.mark.parametrize("name,deck,mesh", DECKS, ids=[d[0] for d in DECKS])
def test_the_required_tag_is_this_decks_own_required_set(name, deck, mesh):
    """`[REQ]` marks exactly the records this deck's own flag values make
    required -- gen_deck.required_set on the parsed deck, which is the same
    promotion logic the validator applies.

    The static schema marker (gen_template.req_marker) is NOT that set: it
    prints `req?` for 3-28 records per deck whose condition this deck already
    satisfies or already rules out.
    """
    req = gen_deck.required_set(vd.parse_deck(deck)["present"])
    bad = []
    for _i, _kw, ckw, tag in _records(deck):
        want = "REQ" if (ckw in req or vd.base_name(ckw) in req) else ""
        if tag != want:
            bad.append((ckw, tag, want))
    assert not bad, (name, bad[:5])


def test_every_shipped_deck_carries_at_least_one_required_tag():
    """The sweep really ran: the twelve boundary-condition flags alone are
    unconditionally required on every deck."""
    for name, deck, _mesh in DECKS:
        tags = [r for r in _records(deck) if r[3]]
        assert len(tags) >= 12, (name, len(tags))


# --------------------------------------------------------------------------
# nothing the decks said was lost
# --------------------------------------------------------------------------
# The case-specific text of the 12 family banners the three hand-written
# ionosphere/AMR decks carried before the rewrite -- text a canonical banner
# would have dropped. Each now lives on a '#   case note:' line under its
# family.
CASE_NOTES = [
    ("IonoQuiet", "(REQUIRED two-way combination; see header)"),
    ("IonoQuiet", "quiescent -- no initial perturbation and no forcing"),
    ("IonoQuiet", "(upper z only)"),
    ("IonoQuiet", "u, w, T + iono 21-28"),
    ("IonoQuiet", "(leg 1 = one-way spin-up; leg 2 flips to 2, see README)"),
    ("IonoForest", "(IonoQuiet's REQUIRED two-way combination, unchanged)"),
    ("IonoForest", "(two-way from the start: the battery's V1 two-way anchor)"),
    ("IonoOpenY", "add slc_xy_z/slc_yz_x for more cuts"),
    ("IonoOpenY", "(the campaign flags)"),
    ("IonoAMR", "(single zone)"),
    ("IonoAMR", "one level-coupled implicit diffusion solve over every leaf"),
    ("IonoAMR", "(lateral x + upper z)"),
    ("IonoAMR", "the NmF2 column of history.out remains the live ion signal"),
    ("IonoAMR", "(one-way)"),
    ("ShearWave3D", "one theta-implicit Krylov solve per RK stage"),
    ("ShearWave3D", "two stacked tanh layers rooted at the ground"),
    ("ShearWave3D", "i_wave_source 1 (no window) with BOTH horizontal wavelengths"),
    ("ShearWave3D", "none: a sponge is outside diffusion_verify's contract"),
]


@pytest.mark.parametrize("name,text", CASE_NOTES,
                         ids=["%s-%d" % (n, i) for i, (n, _t)
                              in enumerate(CASE_NOTES)])
def test_case_specific_banner_text_survives_as_a_case_note(name, text):
    deck = dict((n, d) for n, d, _m in DECKS).get(name)
    if deck is None:
        pytest.skip("%s is not present" % name)
    # a note long enough to wrap occupies consecutive case-note lines, so the
    # prefixes are stripped before the search
    notes = " ".join(l[len(da.CASE_NOTE):].strip() for l in open(deck)
                     if l.startswith(da.CASE_NOTE))
    assert text in notes, (name, text)


def test_the_case_note_population_covers_the_annotated_decks():
    """12 banners across three decks carried case-specific text, ShearWave3D four (issue #431), IonoForest,
    derived from IonoQuiet, its five (issue #460), IonoTID's two decks,
    generated from their case specs, theirs (issue #486), and the two
    examples of the coupled dynamic forest (IonoTID's warmx_2w and
    IonoTwoSeam3D's warmx_forest, issue #642); the sweep above must really
    be reading case-note lines, not the whole file."""
    seen = set()
    for name, deck, _mesh in DECKS:
        if any(l.startswith(da.CASE_NOTE) for l in open(deck)):
            seen.add(name)
    assert seen == {"IonoQuiet", "IonoOpenY", "IonoAMR",
                    "ShearWave3D", "IonoForest",
                    "IonoTID", "IonoTID/warmx_zonal", "IonoTID/warmx_2w",
                    "IonoTwoSeam3D/warmx_forest"}, seen


# The two ways a case note can go nowhere. `_case_notes` can see only the
# first: whether the title is a family title at all. The second -- a
# legitimate title whose family THIS deck emits no record of -- is invisible
# there, because the emitted key set is not one of its arguments, and the
# emission loop skips such a family (`if not here: continue`) BEFORE it reaches
# the notes, so the note was dropped in silence and the case record went on
# claiming a line the deck did not carry. generate() now refuses it once the
# emitted set is known.
_NOTE_REFUSALS = [
    ("unknown title", "SPONGES AND OTHER THINGS", "not a deck family title"),
    ("family with no record", "TIME-SERIES PROBES",
     "of which this deck emits no record"),
]


@pytest.mark.skipif(not SPECS, reason="no shipped case-spec to regenerate")
@pytest.mark.parametrize("what,title,msg", _NOTE_REFUSALS,
                         ids=[r[0] for r in _NOTE_REFUSALS])
def test_a_case_note_that_would_go_nowhere_is_refused(what, title, msg,
                                                      tmp_path):
    """Both refusals name the offending family, and no deck is written.

    The fixture is the shipped IonoAMR spec, whose deck emits no TIME-SERIES
    PROBES record (Ny=1, no station writer) -- so the second row exercises a
    title that IS in FAMILIES and still has nowhere to go.
    """
    src = dict(SPECS)["IonoAMR"]
    spec = json.load(open(src))
    assert title not in spec["case_notes"]
    spec["case_notes"][title] = "a note with nowhere to go"
    staged = tmp_path / "case-spec.json"
    staged.write_text(json.dumps(spec, indent=2) + "\n")
    out = tmp_path / "warmx.inp"
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gen_deck.py"),
                        str(staged), "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode != 0
    err = r.stderr.decode()
    assert msg in err and title in err, err
    assert not out.exists()


@pytest.mark.skipif(not SPECS, reason="no shipped case-spec to regenerate")
def test_the_refused_note_is_the_only_difference(tmp_path):
    """Non-vacuity of the arm above: the same staged spec WITHOUT the added
    note regenerates the shipped deck, so the refusal is the note's doing and
    not the staging's."""
    src = dict(SPECS)["IonoAMR"]
    staged = tmp_path / "case-spec.json"
    shutil.copyfile(src, str(staged))
    out = tmp_path / "warmx.inp"
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gen_deck.py"),
                        str(staged), "-o", str(out)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stderr.decode()
    assert out.read_text() == open(
        os.path.join(os.path.dirname(src), "warmx.inp")).read()


@pytest.mark.parametrize("name,deck,mesh", DECKS, ids=[d[0] for d in DECKS])
def test_no_record_lost_its_inline_comment(name, deck, mesh):
    """Every record carries an inline comment (its own text or the schema purpose): the author's own text
    where the source had one, otherwise the schema's trimmed purpose."""
    bare = [l.rstrip("\n") for l in open(deck)
            if not l.startswith("#") and l.strip()
            and len(l.split("#", 1)) < 2]
    assert not bare, (name, bare[:3])


# --------------------------------------------------------------------------
# the annotator's own hazards, on synthetic input
# --------------------------------------------------------------------------
SYNTH_HEAD = """# ==========================================================================
# warmx.inp -- synthetic fixture for the deck-anatomy round trip.
# ==========================================================================
"""

# A plural-'s' array line (every digit-bearing field is an element) and a
# bare-text trailing comment whose commas are punctuation to the author but
# field separators to the reader.
SYNTH_BODY = """Nx  32
Ny  1
Nz  64
i_grid  1  1-cartesian, 2-terrain-following, the two supported values
z0  0.0
k_interfaces  20 40
n_steps  100
i_cfl  1
cfl0  0.8
nrk_max  3
po  1.0e5
vis  1.57e-05
Pr  1.0
R_gas  287.0
i_wave_source  0
iubc_x1  5
iubc_x2  5
iubc_y1  5
iubc_y2  5
iubc_z1  0
iubc_z2  8
itbc_x1  5
itbc_x2  5
itbc_y1  5
itbc_y2  5
itbc_z1  1
itbc_z2  8
i_sponge  000001
w_spongez2  5000.0
t_spongez2  1.0
i_cleanse  0
n_skip_h  10
n_skip_v  100
"""


def _annotate(tmp_path, text, stem="warmx"):
    src = tmp_path / ("%s.inp" % stem)
    src.write_text(text)
    out = tmp_path / ("%s.out.inp" % stem)
    rc = da.main([str(src), "-o", str(out)])
    return rc, src, out


def test_synthetic_round_trip_keeps_the_plural_line_and_the_commas(tmp_path):
    """The two classes a naive rewriter loses silently.

    A reader that re-emits fields 1 and 2 drops every element of a plural line
    (`k_interfaces 20 40` -> k_interface1/2 gone, and the shortened deck still
    validates). A comment rebuilt by rejoining the tokenizer's output loses
    every comma, because the comma is a field separator to the reader.
    """
    rc, src, out = _annotate(tmp_path, SYNTH_HEAD + SYNTH_BODY)
    assert rc == 0
    text = out.read_text()
    assert "k_interfaces  20 40" in text                     # verbatim, one record
    assert vd.parse_deck(str(src))["present"] == vd.parse_deck(str(out))["present"]
    assert vd.parse_deck(str(out))["present"]["k_interface2"] == 40
    assert "1-cartesian, 2-terrain-following, the two supported values" in text
    assert "i_sponge         000001" in text                 # raw token, not 1


def test_synthetic_round_trip_is_idempotent(tmp_path):
    rc, _src, out = _annotate(tmp_path, SYNTH_HEAD + SYNTH_BODY)
    assert rc == 0
    assert da.main([str(out), "--check"]) == 0
    rc2 = da.main([str(out), "-o", str(tmp_path / "again.inp")])
    assert rc2 == 0
    assert (tmp_path / "again.inp").read_text() == out.read_text()


def test_value_notations_are_re_emitted_verbatim(tmp_path):
    """Arm B's subject: parse_deck returns NUMBERS, so it cannot see
    `i_sponge 000001` -> `1`, `100k` -> `100000` or `1.0e-6` -> `1e-06`. The
    raw token is what the reader of the deck relies on."""
    body = SYNTH_BODY.replace("w_spongez2  5000.0", "w_spongez2  5k")
    rc, _src, out = _annotate(tmp_path, SYNTH_HEAD + body)
    assert rc == 0
    text = out.read_text()
    assert re.search(r"^w_spongez2\s+5k\s+#", text, re.M), text
    assert re.search(r"^i_sponge\s+000001\s+#", text, re.M), text
    assert re.search(r"^vis\s+1\.57e-05\s+#", text, re.M), text


@pytest.mark.parametrize("mutate,why", [
    (lambda t: t.replace("i_cfl  1\n", "i_cfl  1\n\n"), "blank line"),
    (lambda t: t.replace("nrk_max  3\n", "nrk_max  3\nNx  64\n"), "duplicate"),
    (lambda t: t + "bogus_key  1\n", "unknown keyword"),
    (lambda t: t.replace("cfl0  0.8", "cfl0  <fill>"), "placeholder"),
    (lambda t: t.replace("nrk_max  3\n", "nrk_max\n"), "valueless keyword"),
])
def test_hazardous_inputs_are_refused_and_nothing_is_written(mutate, why, tmp_path):
    """Each class would be rewritten into a DIFFERENT deck, silently: a blank
    line hides everything below it from the solver, a duplicate resolves
    first-wins here and last-wins in the solver, an unknown keyword has no
    family or tier to place it under, and a placeholder has no value to keep."""
    src = tmp_path / "warmx.inp"
    src.write_text(mutate(SYNTH_HEAD + SYNTH_BODY))
    out = tmp_path / "out.inp"
    assert da.main([str(src), "-o", str(out)]) == 1, why
    assert not out.exists(), why


def test_a_deck_with_no_leading_block_is_refused(tmp_path):
    """The provenance header is part of the anatomy: three shipped decks had
    none and one was authored for each rather than synthesised."""
    src = tmp_path / "warmx.inp"
    src.write_text(SYNTH_BODY)
    assert da.main([str(src), "-o", str(tmp_path / "out.inp")]) == 1


def test_the_leading_block_stops_at_the_first_banner(tmp_path):
    """A deck whose header is immediately followed by a family banner must not
    emit that banner twice."""
    text = SYNTH_HEAD + "# --- GRID & GEOMETRY ---\n" + SYNTH_BODY
    rc, _src, out = _annotate(tmp_path, text)
    assert rc == 0
    assert out.read_text().count("# --- GRID & GEOMETRY ---\n") == 1


def test_verification_is_a_hard_gate(tmp_path, monkeypatch):
    """A rewrite that changed a value must never reach disk. The emitter is
    perturbed to drop one record; arm A catches it and the output is
    discarded."""
    real = da.record_lines

    def drop_one_record(rec, P_, req):
        return [] if rec["ckw"] == "cfl0" else real(rec, P_, req)

    monkeypatch.setattr(da, "record_lines", drop_one_record)
    src = tmp_path / "warmx.inp"
    src.write_text(SYNTH_HEAD + SYNTH_BODY)
    out = tmp_path / "out.inp"
    assert da.main([str(src), "-o", str(out)]) == 2
    assert not out.exists()


def test_arm_b_catches_a_value_notation_rewrite(tmp_path, monkeypatch, capsys):
    """Arm A compares parsed numbers, so 32 -> 32.0 passes it; arm B (the
    raw-token multiset) is the gate that refuses the rewrite."""
    real = da.record_lines

    def renormalise(rec, P_, req):
        lines = real(rec, P_, req)
        return [re.sub(r"^(Nx\s+)32(\s)", r"\g<1>32.0\2", l) for l in lines]

    monkeypatch.setattr(da, "record_lines", renormalise)
    src = tmp_path / "warmx.inp"
    src.write_text(SYNTH_HEAD + SYNTH_BODY)
    out = tmp_path / "out.inp"
    assert da.main([str(src), "-o", str(out)]) == 2
    assert "arm B" in capsys.readouterr().err
    assert not out.exists()


def test_an_orphaned_canonical_banner_is_not_a_case_note(tmp_path):
    """A family banner left without records (its only record deleted) or a
    canonical banner placed above another family's records is regenerated by
    the emitter, never copied into a '#   case note:' line."""
    src = tmp_path / "warmx.inp"
    src.write_text(SYNTH_HEAD + "# --- GRID-SCALE FILTERS ---\n"
                   + "# --- GRID & GEOMETRY ---\n" + SYNTH_BODY)
    out = tmp_path / "out.inp"
    assert da.main([str(src), "-o", str(out)]) == 0
    assert "case note: GRID-SCALE FILTERS" not in out.read_text()
    assert da.main([str(out), "--check"]) == 0


@pytest.mark.parametrize("former", FORMER_TITLES)
def test_an_orphaned_former_banner_is_not_a_case_note(tmp_path, former):
    """A hand-written deck keeps the banner of a family a landing renamed; with
    its records deleted (a retired key's line) the banner and its tier heading
    are regenerated like a current one, never carried into a case note of the
    family that follows."""
    src = tmp_path / "warmx.inp"
    src.write_text(SYNTH_HEAD + "# --- %s ---\n# expert controls:\n" % former
                   + "# --- GRID & GEOMETRY ---\n" + SYNTH_BODY)
    out = tmp_path / "out.inp"
    assert da.main([str(src), "-o", str(out)]) == 0
    assert former not in out.read_text()
    assert da.main([str(out), "--check"]) == 0
    assert not any(former == t for t, _n in FAMILIES)


def test_the_in_place_replace_keeps_the_file_mode(tmp_path):
    src = tmp_path / "warmx.inp"
    src.write_text(SYNTH_HEAD + SYNTH_BODY)
    os.chmod(str(src), 0o751)          # not reproducible by any umask
    assert da.main([str(src), "-o", str(src)]) == 0
    assert oct(os.stat(str(src)).st_mode & 0o777) == oct(0o751)


def test_a_symlinked_output_is_refused_and_a_planted_temp_link_is_harmless(tmp_path):
    src = tmp_path / "warmx.inp"
    src.write_text(SYNTH_HEAD + SYNTH_BODY)
    victim = tmp_path / "victim.txt"
    victim.write_text("PRECIOUS\n")
    link = tmp_path / "out.inp"
    os.symlink(str(victim), str(link))
    assert da.main([str(src), "-o", str(link)]) == 1
    assert victim.read_text() == "PRECIOUS\n"
    # a link planted on the old predictable temp name no longer matters
    out = tmp_path / "fresh.inp"
    os.symlink(str(victim), str(out) + ".annotate.tmp")
    assert da.main([str(src), "-o", str(out)]) == 0
    assert victim.read_text() == "PRECIOUS\n"
    assert not os.path.islink(str(out))


def test_stdout_mode_round_trips_a_non_ascii_comment_byte(tmp_path):
    src = tmp_path / "warmx.inp"
    body = SYNTH_BODY.replace("z0  0.0\n", "z0  0.0  # 0 \u00b0 reference\n", 1)
    assert body != SYNTH_BODY
    src.write_bytes((SYNTH_HEAD + body).encode("latin-1"))
    out = tmp_path / "out.inp"
    assert da.main([str(src), "-o", str(out)]) == 0
    assert b"\xb0" in out.read_bytes()
    assert da.main([str(out), "--check"]) == 0


def test_a_near_miss_banner_form_is_a_banner_not_a_note(tmp_path):
    src = tmp_path / "warmx.inp"
    src.write_text(SYNTH_HEAD + "#--- grid & geometry ---\n" + SYNTH_BODY)
    out = tmp_path / "out.inp"
    assert da.main([str(src), "-o", str(out)]) == 0
    assert "case note: ---" not in out.read_text()
    assert "case note: grid" not in out.read_text()


def test_banner_residue_keeps_the_case_text_and_drops_the_restatement():
    """The relocation rule, in isolation: shared leading words go, a remainder
    that only restates the canonical title goes, the case's own note stays."""
    assert da.banner_residue("GRID & GEOMETRY (single zone)",
                             "GRID & GEOMETRY") == "(single zone)"
    assert da.banner_residue("OUTPUT CADENCE",
                             "OUTPUT CADENCE (n_skip_* steps XOR t_skip_* time)") == ""
    assert da.banner_residue("MISC", "RESTART & MISC") == ""
    assert da.banner_residue("INITIAL CONDITION: warm bubble",
                             "INITIAL CONDITION / GRAVITY-WAVE PACKET") == "warm bubble"
