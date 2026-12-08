"""Every user-tier key of the schema is reachable from a user-manual page.

`doc/source/user/input.rst` is the narrative parameter chapter: it claims to
document "the keys a case author sets", and the audience tiers say which keys
those are.  The measured state before this gate existed was 246 user-tier keys
against 130 documented entries, with 48 of them absent from EVERY page of the
manual and the README -- including two members of a documented required-logic
group (`lambda_y`, `lambda_z`), the three real stability-duct keys, and three
whole forcing families.  Nothing noticed, because nothing compared the chapter
to the schema.

The rule this module enforces: a user-tier key either has a `:key:` field-list
entry in input.rst, or it is on the allow-list below, which records the user
page the key is DELEGATED to and one line saying why.  The allow-list is not a
waiver list -- an entry is a statement that some other user page is the right
narrative home (the slice stream, the vertical zones, patch AMR, the
ionosphere, data assimilation, the run chapter), or that the key belongs to a
family the narrative chapters do not yet cover and the generated reference
`doc/source/user/parameter_reference.rst` is its home for now.

The delegation arm accepts the key on the page the entry names, and nowhere
else: a key routed to a narrative chapter must be named in THAT chapter.
`parameter_reference.rst` is generated from the schema and names every
key, so accepting it as a universal fallback would make the arm unable to
fail; it satisfies the arm only for the entries that name it as their page,
which are the families no narrative chapter covers yet.

A key counts as named under any of the compressed spellings the manuals use
for array and face families: the plural deck form (`slc_xy_zs` for
`slc_xy_z`), a numbered element (`slc_yz_x1`), the family wildcard
(`w_iono_sp*`), and the paired-face shorthand (`i_ipot_bc_x1/x2`, or
`w_iono_spy1`/`y2`).

The module SKIPS when the documentation tree is absent (a scripts-only
checkout).
"""
import os
import re

import pytest

import schema_io

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
USER_DOCS = os.path.join(ROOT, "doc", "source", "user")
INPUT_RST = os.path.join(USER_DOCS, "input.rst")
PARAM_REF = "parameter_reference.rst"

pytestmark = pytest.mark.skipif(
    not os.path.isfile(INPUT_RST),
    reason="documentation tree absent",
)

P = schema_io.get_parameters()
USER_KEYS = sorted(k for k, v in P.items() if v.get("audience") == "user")

# --------------------------------------------------------------------------
# The allow-list: user-tier keys deliberately documented on another user page.
# key -> (page, one-line reason)
# --------------------------------------------------------------------------
_SLICES = ("slices.rst",
           "the 2-D slice and subvolume product stream has its own chapter, "
           "which carries the cadence, placement and field-code tables")
_ZONES = ("zones.rst",
          "the vertical-zone chapter is the narrative home of the interface "
          "mesh")
_AMR = ("amr.rst",
        "an AMR-only control; the patch-AMR chapter is its narrative home")
_IONO = ("ionosphere.rst",
         "an ionosphere deck key; the ionosphere user chapter carries the "
         "coupled-run recipe these belong to")
_ASSIM = ("assim.rst",
          "a control of a time-varying lattice background.neutral; the data "
          "assimilation chapter documents that workflow end to end")
_ZONES_IPOT = ("zones.rst",
               "the file-driven potential boundary bundle; the vertical-zone "
               "chapter states the envelope in which these three are refused, "
               "which is where a zoned-case author meets them")
_RUNNING = ("running.rst",
            "a model-time output cadence or end-of-run write, documented in "
            "the run chapter beside the outputs it produces")


def _ref(reason):
    return (PARAM_REF, reason)


ALLOW = {}

for _k in ("n_skip_slc", "t_skip_slc", "slc_field", "slc_xy_z", "slc_xz_y",
           "slc_yz_x", "i_slc_scale", "i_slc_dev", "i_e_stats"):
    ALLOW[_k] = _SLICES

for _k in ("k_interface",):
    ALLOW[_k] = _ZONES

for _k in ("amr_ion_ahi",):
    ALLOW[_k] = _AMR

for _k in ("f107", "f107a", "iono_date", "ut0_iono", "z_iono_bot", "te_inf",
           "e0_perp", "e0_zonal", "i_iono_bc_x", "i_iono_bc_y",
           "i_iono_sponge",
           "w_iono_spx1", "w_iono_spx2", "w_iono_spy1", "w_iono_spy2",
           "t_iono_spx1", "t_iono_spx2", "t_iono_spy1", "t_iono_spy2",
           "i_ipot_bc_x1", "i_ipot_bc_x2", "i_ipot_bc_y1", "i_ipot_bc_y2",
           "i_ipot_e0_file", "i_ipot_err_stop"):
    ALLOW[_k] = _IONO

for _k in ("i_ipot_topbc", "i_ipot_bc_file", "i_ipot_fac_file"):
    ALLOW[_k] = _ZONES_IPOT

for _k in ("n_skip_b",):
    ALLOW[_k] = _ASSIM

for _k in ("t_skip_h", "t_skip_s", "t_skip_t", "t_skip_v", "i_write_vel_end"):
    ALLOW[_k] = _RUNNING

# Families with no narrative section in any chapter yet: the generated
# reference is their documentation until one is written.
for _k in ("sfc_amp_fac",):
    ALLOW[_k] = _ref("a forcing/surface-wind detail the Forcing section does "
                     "not yet cover in prose")

for _k in ("t_les",):
    ALLOW[_k] = _ref("an activation time for the turbulence model, carried "
                     "with that model's generated row")

for _k in ("z_noise_cent", "z_noise_width"):
    ALLOW[_k] = _ref("the altitude window of the seeded noise; the Initial "
                     "conditions section states the one window convention "
                     "the three consumers share (issue #318) in prose "
                     "rather than as per-key entries")

for _k in ("t_initial", "i_backg_flux", "t_skip_b"):
    ALLOW[_k] = _ref("a run-control or background-output key with no "
                     "narrative section of its own")

KNOWN_PAGES = ("slices.rst", "zones.rst", "amr.rst", "ionosphere.rst",
               "assim.rst", "running.rst", "configuring.rst", PARAM_REF)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _read(path):
    with open(path) as fh:
        return fh.read()


def _entries(text):
    """The set of `:key:` field-list names in an .rst file, lower-cased.

    Matches the plain form `:z0:` and the array form `:name(1\\:3):`.
    """
    return set(m.group(1).lower()
               for m in re.finditer(r"^:([A-Za-z_][A-Za-z0-9_]*)", text,
                                    re.M))


def _mentions(text, key):
    """True when the page names the key in any of the spellings the manuals use.

    Besides the key itself these are: the plural array form the deck accepts
    on an array line (``slc_xy_zs`` for ``slc_xy_z``), a numbered array
    element (``slc_yz_x1``), the family wildcard a page writes when one
    sentence covers all four faces (``w_iono_sp*``), and the paired-face
    shorthand in which the second face is written as its suffix alone after a
    slash (``i_ipot_bc_x1/x2``, or ``w_iono_spy1``/``y2``).
    """
    if re.search(r"(?<![A-Za-z0-9_])%s(?:s|\d+)?(?![A-Za-z0-9_])"
                 % re.escape(key), text):
        return True
    for m in re.finditer(r"(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]{3,})\*",
                         text):
        if key.startswith(m.group(1)):
            return True
    stem, face = key[:-2], key[-2:]
    if len(stem) >= 4 and re.match(r"[xyz][12]$", face):
        pair = (r"(?<![A-Za-z0-9_])%s[xyz][12][^A-Za-z0-9_]{0,8}/"
                r"[^A-Za-z0-9_]{0,8}(?:%s|%s)(?![A-Za-z0-9_])"
                % (re.escape(stem), re.escape(face), face[-1]))
        if re.search(pair, text):
            return True
    return False


INPUT_TEXT = _read(INPUT_RST)
INPUT_ENTRIES = _entries(INPUT_TEXT)


# --------------------------------------------------------------------------
# the allow-list itself
# --------------------------------------------------------------------------
def test_allow_list_names_only_real_user_tier_keys():
    unknown = sorted(k for k in ALLOW if k not in P)
    assert not unknown, "allow-list names keys that are not parameters: %s" % unknown
    wrong = sorted(k for k in ALLOW if P[k].get("audience") != "user")
    assert not wrong, ("allow-list names non-user-tier keys (the gate covers "
                       "user tier only): %s" % wrong)


def test_allow_list_pages_and_reasons_are_well_formed():
    bad_page = sorted(k for k, (pg, _r) in ALLOW.items()
                      if pg not in KNOWN_PAGES)
    assert not bad_page, "allow-list delegates to unknown pages: %s" % bad_page
    bad_reason = sorted(k for k, (_pg, r) in ALLOW.items()
                        if not r or len(r) < 20)
    assert not bad_reason, "allow-list entries without a reason: %s" % bad_reason


def test_allow_list_carries_no_key_input_rst_already_documents():
    """An entry that input.rst has since grown belongs in the chapter, not on
    the list, so that the list is not left standing after the gap it recorded
    has closed."""
    stale = sorted(k for k in ALLOW if k.lower() in INPUT_ENTRIES)
    assert not stale, ("these keys now have a :key: entry in input.rst and "
                       "should leave the allow-list: %s" % stale)


# --------------------------------------------------------------------------
# the coverage gate
# --------------------------------------------------------------------------
def test_every_user_tier_key_is_documented_or_delegated():
    missing = sorted(k for k in USER_KEYS
                     if k.lower() not in INPUT_ENTRIES and k not in ALLOW)
    assert not missing, (
        "%d user-tier key(s) have no :key: entry in doc/source/user/input.rst "
        "and no allow-list entry naming the page they are delegated to: %s"
        % (len(missing), missing))


@pytest.mark.parametrize("key", sorted(ALLOW))
def test_delegated_key_is_named_on_its_page(key):
    """The page the entry names must name the key.

    The generated reference is NOT a universal fallback here: it lists every
    key, so accepting it for a key delegated to a narrative chapter would
    make this arm unable to fail.  It satisfies the arm only for the entries
    whose page IS the generated reference.
    """
    page, _reason = ALLOW[key]
    path = os.path.join(USER_DOCS, page)
    if not os.path.isfile(path):
        pytest.skip("%s has not been written yet" % page)
    assert _mentions(_read(path), key), (
        "%s is delegated to %s but is not named there" % (key, page))


# --------------------------------------------------------------------------
# what the chapter must state about requiredness, enums and real key names
# --------------------------------------------------------------------------
def test_always_required_keys_all_have_an_entry():
    req = schema_io.load_schema()["required_logic"]["unconditional_required"]
    missing = sorted(k for k in req if k.lower() not in INPUT_ENTRIES)
    assert not missing, ("keys required in every deck with no :key: entry: %s"
                         % missing)


def _entry(key):
    """The text of the `:key:` field-list entry of input.rst, up to the next
    entry or the first blank line."""
    m = re.search(r"^:%s:(.*?)(?=^:[A-Za-z_]|^\s*$)" % re.escape(key),
                  INPUT_TEXT, re.M | re.S)
    assert m, "input.rst has no :%s: entry" % key
    return m.group(1)


@pytest.mark.parametrize("key", ["i_wave_source", "i_damp_wind"])
def test_two_valued_entry_states_every_schema_value(key):
    """A key whose values are stated in its entry rather than in a flag
    table names each value the schema accepts, as ``0, the default:`` or
    ``1:``, and no other."""
    values = [v.strip() for v in P[key]["enum_or_range"].split("|")]
    stated = set(re.findall(r"(?<![\w.=-])(\d+)(?=, the default:|:)",
                            " ".join(_entry(key).split())))
    assert stated == set(values), (
        "the %s entry states the values %s; the schema accepts %s"
        % (key, sorted(stated), values))


def test_the_reference_anchor_and_gw_group_rules_are_stated():
    """po at z0 is the deck's one anchor of the background column, which
    is read from background.neutral; the wave source's group rules are
    stated beside their keys."""
    assert "po" in INPUT_ENTRIES
    assert "background.neutral" in INPUT_TEXT
    for key in ("lambda_x", "lambda_y", "lambda_z", "omega"):
        assert key.lower() in INPUT_ENTRIES, key
    assert "at least one of" in INPUT_TEXT.lower()
    assert "exactly one of" in INPUT_TEXT.lower()


def test_the_unknown_key_refusal_and_the_newline_trap_are_stated():
    low = INPUT_TEXT.lower()
    assert "names no parameter of this program" in low, \
        "the refusal of a key that names no parameter is not stated"
    assert "validate_deck.py" in INPUT_TEXT, "the offline check is not named"
    assert "end with a newline" in low, "the trailing-newline trap is not stated"


_RULE = re.compile(r"^([-~=])\1{2,}\s*$")
_ENTRY = re.compile(r"^:[A-Za-z_][A-Za-z0-9_]*")


def _titled_rules(lines):
    """(index, rule character) of every underline that follows a title line."""
    return [(i, m.group(1))
            for i, m in ((i, _RULE.match(lines[i]))
                         for i in range(1, len(lines)))
            if m and lines[i - 1].strip()]


def test_every_subsection_carries_an_audience_line():
    """The tier is the reader's map: which of the chapter's ~2900 lines
    describe keys they should set, and which describe controls that already
    carry a certified default.

    Every ``~~~`` subsection is marked.  A ``---`` section is marked too when
    it carries `:key:` entries of its own, ahead of its first subsection --
    Fluid state and Boundary conditions do, and went unmarked while this gate
    inspected the subsection rules alone.
    """
    lines = INPUT_TEXT.split("\n")
    rules = _titled_rules(lines)
    unmarked = []
    for n, (i, char) in enumerate(rules):
        if char == "-":
            stop = rules[n + 1][0] - 1 if n + 1 < len(rules) else len(lines)
            if not any(_ENTRY.match(l) for l in lines[i + 1:stop]):
                continue
        elif char != "~":
            continue
        window = "\n".join(lines[i + 1:i + 6])
        if "**Audience:**" not in window:
            unmarked.append(lines[i - 1].strip())
    assert not unmarked, ("these sections carry no Audience line: %s"
                          % unmarked)
