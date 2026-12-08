"""deck_check.py policy tests: the chain-managed exemption (issue #206) and
the restart pair the deck names (issue #336 review).

deck_check.py had no dedicated test module, so the deck-vs-spec comparison policy
the run gate depends on was untested. These tests pin it as a CLI contract
(exit code + report lines), which is how spec_gate.sh consumes it.

The subject: on a MANAGED chain segment, `chain_step.sh decide` rewrites
i_restart / nt_restart / n_steps into the deck BEFORE the segment's spec gate runs,
so a strict deck-vs-spec comparison hard-fails on every segment -- including
segment 1, whose n_steps is already derived -- and the chain never launches.
`--chain-managed` downgrades a mismatch on exactly those three keys to a
could-not-check line that carries both values; nothing else moves.

Self-contained: every fixture is built under tmp_path from the shipped
NZ2D/W3_20250625/OneWay example and the NZ2D mesh (a missing
example deck fails the fixture), so no fixture data is committed and the shipped
decks are never modified.

Run from the repository root:
    python3 -m pytest skill/stages/run/tests/test_deck_check_chain_managed.py -x -q
"""
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
DECK_CHECK = os.path.join(SKILL, "warmx", "scripts", "deck_check.py")
EXAMPLES = os.path.join(SKILL, "examples")
NZ2D = os.path.join(EXAMPLES, "NZ2D")
SRC = os.path.join(NZ2D, "W3_20250625", "OneWay")

# The three keys the chain controller owns on a managed leg.
MANAGED = ("i_restart", "nt_restart", "n_steps")


def run_check(run_dir, *flags):
    """Run deck_check.py as the gate does. Returns (rc, stdout+stderr)."""
    p = subprocess.run([sys.executable, DECK_CHECK, str(run_dir), *flags],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout


def counts(out):
    """The report's summary line -> dict(matched=..., hard-fail=..., ...)."""
    m = re.search(r"matched=(\d+)\s+hard-fail=(\d+)\s+placeholder=(\d+)\s+"
                  r"could-not-check=(\d+)", out)
    assert m, f"no summary line in:\n{out}"
    return {"matched": int(m.group(1)), "hard": int(m.group(2)),
            "ph": int(m.group(3)), "cnc": int(m.group(4))}


@pytest.fixture()
def rundir(tmp_path):
    """A run dir carrying the confirmed W3_20250625/OneWay spec (the one-way
    trunk) and its decks."""
    d = tmp_path / "run"
    d.mkdir()
    for src, name in ((SRC, "warmx.inp"), (SRC, "case-spec.json"),
                      (NZ2D, "grid.inp")):
        p = os.path.join(src, name)
        assert os.path.isfile(p), "the fixture input %s is missing" % p
        shutil.copy(p, str(d / name))
    return d


def set_key(deck, key, value):
    """Replace the value column of an existing deck line (keyword in column 1)."""
    lines = deck.read_text().splitlines(True)
    hit = 0
    for i, line in enumerate(lines):
        toks = line.split()
        if toks and toks[0] == key:
            rest = line.split("#", 1)
            comment = "  #" + rest[1] if len(rest) > 1 else "\n"
            lines[i] = f"{key:<16} {value}" + (comment if comment.endswith("\n")
                                               else comment + "\n")
            hit += 1
    assert hit == 1, f"expected exactly one '{key}' line, found {hit}"
    deck.write_text("".join(lines))


def _deck_token(deck, key):
    """The integer value of `key` in a deck, or None when it is absent or 0
    (a restart step of 0 is the placeholder, never a frame index)."""
    for line in deck.read_text().splitlines():
        toks = line.split()
        if toks and toks[0] == key:
            try:
                return int(float(toks[1]))
            except (IndexError, ValueError):
                return None
    return None


def add_line(deck, text):
    """Append a keyword line ABOVE the section-terminating blank line."""
    lines = deck.read_text().splitlines(True)
    cut = len(lines)
    for i, line in enumerate(lines):
        if line.strip() == "":
            cut = i
            break
    lines.insert(cut, text.rstrip("\n") + "\n")
    deck.write_text("".join(lines))


def stage_frame(run_dir, ext):
    """A COMMITTED checkpoint frame: the payload vel.<ext> and the header.<ext>
    the container writes last as the commit record."""
    (run_dir / ("vel.%s" % ext)).write_bytes(b"payload")
    (run_dir / ("header.%s" % ext)).write_text("#ckpt 2 x 1 1 1 %s\n" % ext)


def chain_edit(deck, nt=13889):
    """What `chain_step.sh decide` writes into the deck on a managed leg --
    including the frame it writes the token FROM: decide enumerates the
    committed header.<ext>/vel.<ext> pairs of the run directory and takes the
    newest, so a managed segment always restarts from a frame that is on disk.
    The fixture stages that pair for the same reason the controller guarantees
    it, and the restart-pair rule below is what asserts it."""
    set_key(deck, "i_restart", 1)
    set_key(deck, "nt_restart", nt)
    set_key(deck, "n_steps", nt)
    stage_frame(deck.parent, "%06d" % nt)


# --------------------------------------------------------------- baseline ---

def test_unedited_deck_passes_strict(rundir):
    rc, out = run_check(rundir)
    assert rc == 0, out
    assert counts(out)["hard"] == 0
    assert "PASS" in out


def test_chain_edits_hard_fail_without_the_flag(rundir):
    """The measured defect: a managed leg cannot pass the strict gate."""
    chain_edit(rundir / "warmx.inp")
    rc, out = run_check(rundir)
    assert rc == 1, out
    c = counts(out)
    assert c["hard"] == 3, out
    mismatched = set(re.findall(r"MISMATCH (\w+) ", out))
    assert mismatched == set(MANAGED), out


def test_chain_managed_flag_exempts_exactly_the_three_keys(rundir):
    deck = rundir / "warmx.inp"
    rc0, out0 = run_check(rundir)
    base = counts(out0)
    chain_edit(deck)
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 0, out
    c = counts(out)
    assert c["hard"] == 0, out
    # exactly three new could-not-check lines, one per managed key
    assert c["cnc"] == base["cnc"] + 3, out
    cnc = re.findall(r"\[CNC\] (\w+): CHAIN-MANAGED \(spec=(\S+) deck=(\S+)\)", out)
    assert {k for k, _, _ in cnc} == set(MANAGED), out
    # both values are preserved in the report (the operator can see the drift)
    values = {k: (s, d) for k, s, d in cnc}
    assert values["nt_restart"] == ("0", "13889"), out
    assert values["n_steps"] == ("250000", "13889"), out
    assert values["i_restart"] == ("0", "1"), out


def test_flag_is_inert_on_an_unedited_deck(rundir):
    """No edit, no exemption: the report is identical with and without the flag."""
    rc0, out0 = run_check(rundir)
    rc1, out1 = run_check(rundir, "--chain-managed")
    assert (rc0, counts(out0)) == (rc1, counts(out1))
    assert "CHAIN-MANAGED" not in out1


# ------------------------------------------- the flag must not widen further --

def test_genuine_drift_still_hard_fails_under_the_flag(rundir):
    """A physical/mechanical key outside the three still blocks the launch."""
    deck = rundir / "warmx.inp"
    chain_edit(deck)
    set_key(deck, "i_dycore", 0)
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "MISMATCH i_dycore" in out, out


def test_mesh_key_drift_still_hard_fails_under_the_flag(rundir):
    mesh = rundir / "grid.inp"
    assert mesh.is_file(), "no grid.inp in the example tree"
    chain_edit(rundir / "warmx.inp")
    set_key(mesh, "Nz", 999)
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "MISMATCH Nz" in out, out


def test_placeholder_policy_unchanged_under_the_flag(rundir):
    deck = rundir / "warmx.inp"
    chain_edit(deck)
    set_key(deck, "theta_imp", "<TODO>")
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert counts(out)["ph"] == 1, out
    assert "REMAINING PLACEHOLDERS" in out


def test_placeholder_on_a_managed_key_still_hard_fails(rundir):
    """An UNFINISHED managed key is not a controller edit: it must still block."""
    deck = rundir / "warmx.inp"
    set_key(deck, "nt_restart", "<TODO>")
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert counts(out)["ph"] == 1, out


def test_duplicate_policy_unchanged_under_the_flag(rundir):
    deck = rundir / "warmx.inp"
    chain_edit(deck)
    add_line(deck, "i_dycore         1")
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "duplicate keyword 'i_dycore'" in out, out


def test_duplicate_managed_key_still_hard_fails(rundir):
    """The exemption covers a VALUE the controller owns, not an ambiguous deck."""
    deck = rundir / "warmx.inp"
    chain_edit(deck)
    add_line(deck, "n_steps          13889")
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "duplicate keyword 'n_steps'" in out, out


def test_unknown_key_policy_unchanged_under_the_flag(rundir):
    deck = rundir / "warmx.inp"
    chain_edit(deck)
    add_line(deck, "duct_cent_z      100.0")
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "keyword 'duct_cent_z' in warmx.inp names no parameter" in out, out


def test_user_stated_absent_policy_unchanged_under_the_flag(rundir):
    deck = rundir / "warmx.inp"
    chain_edit(deck)
    lines = [l for l in deck.read_text().splitlines(True)
             if not l.split()[:1] == ["i_dycore"]]
    deck.write_text("".join(lines))
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "user-stated field 'i_dycore' ABSENT" in out, out


# ------------------------------------------------------------ CLI contract ---

def test_usage_errors(rundir):
    assert run_check(rundir, "--bogus")[0] == 2
    p = subprocess.run([sys.executable, DECK_CHECK],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    assert p.returncode == 2
    p = subprocess.run([sys.executable, DECK_CHECK, str(rundir), str(rundir)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    assert p.returncode == 2


# -------------------------------------------------- shipped-example gate -----

def _example_dirs():
    """Shipped example dirs that carry BOTH a deck and a confirmed spec."""
    out = []
    if not os.path.isdir(EXAMPLES):
        return out
    for root, _dirs, files in os.walk(EXAMPLES):
        if "warmx.inp" in files and "case-spec.json" in files:
            out.append(root)
    return sorted(out)


@pytest.mark.parametrize("example", _example_dirs())
def test_shipped_examples_stay_green_strict(example, tmp_path):
    """Regression gate: the strict (no-flag) default is unchanged on every shipped
    example whose directory carries a confirmed spec. The grid.inp may live any
    number of levels up (a nested group shares one at its root), so walk up
    to the examples root and stage a run dir."""
    d = tmp_path / os.path.basename(example)
    d.mkdir()
    ancestors = [example]
    cur = example
    while os.path.normpath(cur) != os.path.normpath(EXAMPLES):
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        ancestors.append(parent)
        cur = parent
    for name in ("warmx.inp", "case-spec.json", "grid.inp"):
        for src in ancestors:
            p = os.path.join(src, name)
            if os.path.isfile(p) and not (d / name).is_file():
                shutil.copy(p, str(d / name))
    # The library ships decks and specs, never run artifacts, so a BRANCH deck
    # (i_restart >= 1) names a checkpoint frame that only its staged run
    # directory can hold: stage the pair the operator stages, exactly as the
    # deck names it. A branch deck whose step is still the placeholder 0 has no
    # frame to stage -- that is the state the two-way decks NZ3D/warmx_twoway.inp
    # and NZ3D/warmx_forest.inp are shipped in, and the launch gate is now what
    # says so.
    nt = _deck_token(d / "warmx.inp", "nt_restart")
    branch = (_deck_token(d / "warmx.inp", "i_restart") or 0) >= 1
    if branch and nt:
        stage_frame(d, "%06d" % int(nt))
    rc, out = run_check(d)
    if branch and not nt:
        assert rc == 1, out
        assert counts(out)["hard"] == 1, out
        assert "PLACEHOLDER" in out, out
    else:
        assert rc == 0, out


# ------------------------------------------- the restart pair the deck names --
# A deck with i_restart >= 1 opens ONE checkpoint frame named by its own
# nt_restart token before it integrates anything, and nothing on the launch
# path used to check that the frame is there: the shipped two-way decks
# NZ3D/warmx_twoway.inp and NZ3D/warmx_forest.inp carry i_restart 1 with the
# placeholder nt_restart 0, which addresses
# header.000000/vel.000000 -- a pair no run ever writes.

def test_a_placeholder_restart_step_is_refused(rundir):
    """i_restart 1 with nt_restart 0 is an unresolved branch key, not a value."""
    deck = rundir / "warmx.inp"
    set_key(deck, "i_restart", 1)
    set_key(deck, "nt_restart", 0)
    rc, out = run_check(rundir)
    assert rc == 1, out
    assert "nt_restart 0" in out and "PLACEHOLDER" in out, out
    assert "header.000000/vel.000000" in out, out


def test_a_placeholder_restart_step_is_refused_under_the_chain_flag(rundir):
    """The flag exempts a spec DRIFT on the three managed keys; it says nothing
    about whether the frame exists, so the refusal stands."""
    deck = rundir / "warmx.inp"
    set_key(deck, "i_restart", 1)
    set_key(deck, "nt_restart", 0)
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "PLACEHOLDER" in out, out


def test_a_named_frame_that_is_absent_is_refused(rundir):
    """The gate opens exactly the file the leg would, and names what is missing
    and what the directory does hold. Run under --chain-managed so the spec
    drift on the two branch keys is exempt and the restart pair is the ONLY
    finding left -- which is also the posture a managed segment runs in."""
    deck = rundir / "warmx.inp"
    set_key(deck, "i_restart", 1)
    set_key(deck, "nt_restart", 8248)
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert counts(out)["hard"] == 1, out
    assert "header.008248/vel.008248" in out, out
    assert "holds no committed checkpoint frame" in out, out
    # a payload with no header is an interrupted write, not a committed frame
    (rundir / "vel.008248").write_bytes(b"payload")
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "header.008248 is not in" in out, out


def test_the_named_frame_present_passes(rundir):
    """With the pair staged the leg is launchable and the rule is silent -- the
    same shape a resolved two-way branch is staged in."""
    deck = rundir / "warmx.inp"
    set_key(deck, "i_restart", 1)
    set_key(deck, "nt_restart", 8248)
    stage_frame(rundir, "008248")
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 0, out
    assert counts(out)["hard"] == 0, out


def test_a_suffixed_restart_token_addresses_the_suffixed_frame(rundir):
    """The extension grammar is the solver's own (fileop_subs.f ckpt_ext,
    addressed through mult_restart from the deck token): `nt_restart 12k` opens
    vel.00012k, NOT vel.012000 -- and this deck's own nt_scale does not enter
    it, that key names the frames this leg writes."""
    deck = rundir / "warmx.inp"
    set_key(deck, "i_restart", 1)
    set_key(deck, "nt_restart", "12k")
    stage_frame(rundir, "012000")            # the wrong family
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 1, out
    assert "header.00012k/vel.00012k" in out, out
    stage_frame(rundir, "00012k")
    rc, out = run_check(rundir, "--chain-managed")
    assert rc == 0, out


def test_a_fresh_start_deck_is_not_asked_for_a_frame(rundir):
    """i_restart 0 names no frame: the rule must not fire on a trunk leg."""
    rc, out = run_check(rundir)
    assert rc == 0, out
    assert "restart read" not in out, out
