"""The offline mirror of the value-refusal region at the end of
``check_inputs.f`` (issues #317 and #318).

The arming census surfaced a DIVIDE-BY-A-STATED-ZERO class: keys an integer
intent promotes to required and a consumer then divides by, where presence
alone let a stated zero reach the division.  The solver now refuses those
values, and this module holds ``validate_deck`` to the same verdicts, so an
author learns offline what the run would otherwise learn at deck check.

Expectation column = measured solver behaviour, the block titled ``Value
refusals for keys a consumer divides by, or bounds on a key's own scale`` in
``check_inputs.f value_refusals block``:

  * the two intent selectors ``i_wave_source`` and ``i_damp_wind`` admit 0
    and 1 alone, the forms their consumers implement.
  * ``t_force`` is required and must be positive at ``i_damp_wind`` 1: the
    wind ramp spans 4 ``t_force`` and divides by it.
  * ``z_noise_cent`` must be >= 0 and ``z_noise_width`` > 0, and a positive
    centre requires the width stated beside it.
  * the packet widths are non-negative; a zero width leaves its direction
    unwindowed and is accepted.
  * every face the ``i_sponge`` mask selects needs a positive width and
    timescale (``set_sponge`` forms ``1/w_sponge*`` and ``0.5/t_sponge*``).
  * the wind ramp's mask pair ``zc_damp_wind``, ``zw_damp_wind`` is read at
    ``i_damp_wind`` 1 alone: stated whole or not at all there, never stated at
    another value (issue #925; presence rules, not values).

Two NOTEs of the same block, never refusals: a key of the wave source stated
at ``i_wave_source`` 0 and ``t_force`` stated at ``i_damp_wind`` 0 are read
by no statement of the run; the validator states each in its notes channel.

Beside that block, the background interpolation (issue #501): ``i_spline``
accepts the two interpolation kinds 1 and 3 on either form of
background.neutral and with none staged.  The gravity-wave block of the wave
source
(``i_wave_source`` 1) states exactly one of ``omega`` and ``lambda_z``.

And the bar on the horizontal plane with its ghost layer
(``check_inputs.f horizontal_plane_count block``): the solver counts the
``(Nx+2)*(Ny+2)`` points of the padded horizontal plane in default integers,
so a deck whose count exceeds 2147483647 (2**31 - 1, the largest default
integer) is refused, the validator with the solver's words.

Every arm filters the validator's failure list by the key under test, so a
fragment deck's unrelated findings (a missing mesh, an incomplete gravity-wave
initial condition) neither mask a refusal nor invent one.
"""
import math
import re

import pytest

import src_tree
import validate_deck as vd
from conftest import plant_neutral


def _validate(tmp_path, text, name="t.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    return vd.validate(str(deck))


def _validate_on(tmp_path, text, name, form):
    """(fail, notes) of the deck `text` alone in its directory, with a
    background.neutral of `form` ('column' or 'lattice') staged beside it, or
    none."""
    d = tmp_path / name.replace(".", "_")
    d.mkdir()
    deck = d / name
    deck.write_text(text)
    if form is not None:
        plant_neutral(str(d), form)
    notes = []
    fail, _warn = vd.validate(str(deck), notes=notes)
    return fail, notes


def _hits(tmp_path, text, key, name="t.inp"):
    fail, _warn = _validate(tmp_path, text, name)
    return [f for f in fail if key in f]


def _value_hits(tmp_path, text, key, name="t.inp"):
    """`_hits` minus the missing-required findings.

    A fragment deck states a flag without the bundle that flag requires, so
    `i_damp_wind 1` without t_force reports it as missing and the message
    quotes the CONDITION -- which names i_damp_wind and t_force.  Those
    are the required-logic rows' findings, not this module's, and an arm that
    asserts a VALUE is accepted must not read them as a refusal of it.
    """
    return [f for f in _hits(tmp_path, text, key, name)
            if not f.startswith("required field")]


# --------------------------------------------------------------------------
# the domains of the two intent selectors
# --------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["i_wave_source", "i_damp_wind"])
@pytest.mark.parametrize("value", [-1, 2, 11])
def test_an_intent_selector_outside_its_domain_is_refused(tmp_path, key, value):
    hits = _sel_hits(tmp_path, "%s %d\n" % (key, value), key, "d.inp")
    assert any("%s=%d" % (key, value) in h for h in hits), hits


@pytest.mark.parametrize("key", ["i_wave_source", "i_damp_wind"])
@pytest.mark.parametrize("value", [0, 1])
def test_an_intent_selector_inside_its_domain_is_accepted(tmp_path, key, value):
    text = "%s %d\nt_force 600.0\n" % (key, value)
    assert not _sel_hits(tmp_path, text, key, "d.inp"), (key, value)


# --------------------------------------------------------------------------
# t_force -- required and positive under the wind ramp
# --------------------------------------------------------------------------
def test_a_zero_t_force_is_refused_under_the_ramp(tmp_path):
    hits = _hits(tmp_path, "i_damp_wind 1\nt_force 0.0\n", "t_force",
                 "tf.inp")
    assert any("must be positive at i_damp_wind 1" in h for h in hits), hits


def test_an_absent_t_force_is_required_under_the_ramp(tmp_path):
    fail, _warn = _validate(tmp_path, "i_damp_wind 1\n", "tf.inp")
    assert any(f.startswith("required field") and "t_force" in f
               for f in fail), fail


def test_a_zero_t_force_is_accepted_without_the_ramp(tmp_path):
    """At i_damp_wind 0 no statement reads t_force: its value is not
    refused (the solver prints a NOTE instead)."""
    text = "i_damp_wind 0\nt_force 0.0\n"
    assert not _value_hits(tmp_path, text, "t_force", "tf.inp")


def test_a_positive_t_force_is_accepted(tmp_path):
    assert not _value_hits(tmp_path, "i_damp_wind 1\nt_force 600.0\n",
                           "t_force")


# --------------------------------------------------------------------------
# the seeded-noise altitude window
# --------------------------------------------------------------------------
def test_a_negative_noise_centre_is_refused(tmp_path):
    hits = _hits(tmp_path, "z_noise_cent -1000.0\nz_noise_width 5000.0\n",
                 "z_noise_cent", "n.inp")
    assert hits, "a negative centre must be refused"
    assert any("below minimum" in h for h in hits), hits


def test_a_noise_centre_without_its_width_is_refused(tmp_path):
    hits = _hits(tmp_path, "z_noise_cent 95000.0\n", "z_noise_width", "n.inp")
    assert hits, "an armed window needs its width"
    assert any("required" in h for h in hits), hits


def test_a_non_positive_noise_width_is_refused(tmp_path):
    for value in ("0.0", "-100.0"):
        hits = _hits(tmp_path, "z_noise_cent 95000.0\nz_noise_width %s\n"
                     % value, "z_noise_width", "n.inp")
        assert hits, value


def test_the_armed_window_pair_is_accepted(tmp_path):
    text = "i_noise 1\nflct_u 0.02\nz_noise_cent 95000.0\nz_noise_width 5000.0\n"
    fail, _warn = _validate(tmp_path, text, "n.inp")
    assert not [f for f in fail if "z_noise" in f], fail


def test_the_default_no_window_state_is_accepted(tmp_path):
    """0 is the sentinel, so a deck that states neither key -- or states the
    centre as 0 -- must validate: that is the historical posture of every
    shipped deck but one."""
    fail, _warn = _validate(tmp_path, "i_noise 1\nflct_u 0.02\n", "n.inp")
    assert not [f for f in fail if "z_noise" in f], fail
    fail, _warn = _validate(tmp_path, "z_noise_cent 0.0\n", "n2.inp")
    assert not [f for f in fail if "z_noise" in f], fail


# --------------------------------------------------------------------------
# the packet envelope widths
# --------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["packet_width_x", "packet_width_y",
                                 "packet_width_z"])
def test_a_negative_packet_width_is_refused_on_every_class(tmp_path, key):
    hits = _hits(tmp_path, "%s -1000.0\n" % key, key, "p.inp")
    assert hits, key
    assert any("below minimum" in h for h in hits), hits


@pytest.mark.parametrize("key", ["packet_width_x", "packet_width_y",
                                 "packet_width_z"])
def test_a_zero_packet_width_is_accepted_at_the_wave_source(tmp_path, key):
    """A zero width leaves its direction unwindowed (the former forms the
    reciprocal of a nonzero width alone), so it is never refused."""
    text = ("i_wave_source 1\nlambda_x 2.0e4\nomega 0.01\n%s 0.0\n" % key)
    assert not _value_hits(tmp_path, text, key, "p.inp")


# --------------------------------------------------------------------------
# the gravity-wave block: exactly one of omega and lambda_z
# (check_inputs.f gravity_wave block)
# --------------------------------------------------------------------------
_WAVE = "i_wave_source 1\nlambda_x 2.0e4\n"
_ONE = "states exactly one of omega and lambda_z"


@pytest.mark.parametrize("stated", ["", "omega 0.01\nlambda_z 6.0e3\n"])
def test_both_or_neither_of_omega_and_lambda_z_is_refused(tmp_path, stated):
    fail, _warn = _validate(tmp_path, _WAVE + stated, "w.inp")
    assert any(_ONE in f for f in fail), fail


@pytest.mark.parametrize("stated", ["omega 0.01\n", "lambda_z 6.0e3\n"])
def test_one_of_omega_and_lambda_z_is_accepted(tmp_path, stated):
    fail, _warn = _validate(tmp_path, _WAVE + stated, "w.inp")
    assert not any(_ONE in f for f in fail), fail
    assert not any("exactly one of" in f for f in fail), fail


def test_the_rule_is_inert_without_the_wave_source(tmp_path):
    fail, _warn = _validate(tmp_path, "i_wave_source 0\nlambda_x 2.0e4\n",
                            "w.inp")
    assert not any(_ONE in f or "exactly one of" in f for f in fail), fail


# --------------------------------------------------------------------------
# the wave source's amplitude and its two direction keys
# (check_inputs.f gravity_wave block and value_refusals block)
# --------------------------------------------------------------------------
_WAVE1 = _WAVE + "omega 0.01\n"


def test_a_wave_source_without_an_amplitude_is_refused(tmp_path):
    fail, _warn = _validate(tmp_path, _WAVE1, "a.inp")
    assert any(f.startswith("required field") and "amplitude" in f
               for f in fail), fail


@pytest.mark.parametrize("value", ["0.0", "0.5"])
def test_a_stated_amplitude_is_accepted_at_the_wave_source(tmp_path, value):
    """The requirement is that the deck states the amplitude; a stated zero
    is a deliberate null wave and is not refused."""
    assert not _hits(tmp_path, _WAVE1 + "amplitude %s\n" % value,
                     "amplitude", "a.inp")


def test_the_amplitude_is_not_required_without_the_wave_source(tmp_path):
    assert not _hits(tmp_path, "i_wave_source 0\n", "amplitude", "a.inp")


@pytest.mark.parametrize("key, value", [("i_gw_xy_dir", 3), ("i_gw_xy_dir", -1),
                                        ("i_gw_xy_dir", 5), ("i_gw_z_dir", 0),
                                        ("i_gw_z_dir", 2)])
def test_a_wave_direction_outside_its_domain_is_refused(tmp_path, key, value):
    hits = _value_hits(tmp_path, _WAVE1 + "amplitude 0.5\n%s %d\n"
                       % (key, value), key, "g.inp")
    assert any("%s=%d" % (key, value) in h for h in hits), hits


@pytest.mark.parametrize("key, value", [("i_gw_xy_dir", 0), ("i_gw_xy_dir", 1),
                                        ("i_gw_xy_dir", 2), ("i_gw_xy_dir", 4),
                                        ("i_gw_z_dir", 1), ("i_gw_z_dir", -1)])
def test_a_wave_direction_inside_its_domain_is_accepted(tmp_path, key, value):
    text = _WAVE1 + "amplitude 0.5\n%s %d\n" % (key, value)
    assert not _value_hits(tmp_path, text, key, "g.inp"), (key, value)


def test_the_default_wave_directions_are_accepted(tmp_path):
    fail, _warn = _validate(tmp_path, _WAVE1 + "amplitude 0.5\n", "g.inp")
    assert not any("i_gw_xy_dir" in f or "i_gw_z_dir" in f for f in fail), fail


# --------------------------------------------------------------------------
# the neutral sponge faces
# --------------------------------------------------------------------------
_FACE_DIGIT = {"x1": 0, "x2": 1, "y1": 2, "y2": 3, "z1": 4, "z2": 5}


def _mask(face):
    m = ["0"] * 6
    m[_FACE_DIGIT[face]] = "1"
    return "".join(m)


@pytest.mark.parametrize("face", sorted(_FACE_DIGIT))
def test_a_selected_sponge_face_refuses_a_zero_width(tmp_path, face):
    text = ("i_sponge %s\nw_sponge%s 0.0\nt_sponge%s 5.0\n"
            % (_mask(face), face, face))
    hits = _hits(tmp_path, text, "w_sponge%s" % face, "s.inp")
    assert hits, face
    assert any("set_sponge divides by both" in h for h in hits), hits


@pytest.mark.parametrize("face", sorted(_FACE_DIGIT))
def test_a_selected_sponge_face_refuses_a_zero_timescale(tmp_path, face):
    text = ("i_sponge %s\nw_sponge%s 100000.0\nt_sponge%s 0.0\n"
            % (_mask(face), face, face))
    hits = _hits(tmp_path, text, "t_sponge%s" % face, "s.inp")
    assert hits, face


@pytest.mark.parametrize("face", sorted(_FACE_DIGIT))
def test_a_selected_sponge_face_accepts_a_positive_pair(tmp_path, face):
    text = ("i_sponge %s\nw_sponge%s 100000.0\nt_sponge%s 5.0\n"
            % (_mask(face), face, face))
    fail, _warn = _validate(tmp_path, text, "s.inp")
    assert not [f for f in fail if "sponge%s" % face in f], (face, fail)


def test_an_unselected_sponge_face_is_not_checked(tmp_path):
    """A width left at 0 on a face the mask does not select is inert, and the
    solver's guard is the mask digit, not the value."""
    text = "i_sponge 000000\nw_spongez2 0.0\nt_spongez2 0.0\n"
    fail, _warn = _validate(tmp_path, text, "s.inp")
    assert not [f for f in fail if "set_sponge divides" in f], fail


# --------------------------------------------------------------------------
# the legal neighbours, all at once
# --------------------------------------------------------------------------
def test_a_deck_of_legal_neighbours_validates_on_all_of_these_keys(tmp_path):
    """One fragment that states every key this module refuses, each at a
    legal value: none of them may appear in the failure list.  This is the
    arm that would catch a mirror rule written with the wrong sense."""
    # The integer intents that arm each rule.  Their own findings (a
    # fragment states no thermodynamic reference, for instance) are not this
    # module's, so they are kept out of the filter.
    context = (
        "i_noise 1\n"
        "flct_u 0.02\n"
        "i_wave_source 1\n"
        "lambda_x 2.0e4\n"
        "omega 0.01\n"
        "i_sponge 000001\n")
    # The keys this module refuses, each at a legal value.
    tested = (
        "i_damp_wind 1\n"
        "t_force 600.0\n"
        "z_noise_cent 95000.0\n"
        "z_noise_width 5000.0\n"
        "packet_width_x 5000.0\n"
        "packet_width_y 5000.0\n"
        "packet_width_z 3000.0\n"
        "w_spongez2 100000.0\n"
        "t_spongez2 5.0\n")
    deck = tmp_path / "ok.inp"
    deck.write_text(context + tested)
    fail, _warn = vd.validate(str(deck))
    # The keys to filter on are READ BACK from the `tested` block rather than
    # written out a second time: that block is the only list, so the two can
    # never drift and no parameter catalog is duplicated here.
    probe = tmp_path / "tested.inp"
    probe.write_text(tested)
    keys = sorted(vd.parse_deck(str(probe))["present"])
    assert len(keys) == 9, keys
    offending = [f for f in fail if any(k in f for k in keys)]
    assert not offending, offending


# --------------------------------------------------------------------------
# The review round of the same landing: the Prandtl number and the
# wind-damping width.
# --------------------------------------------------------------------------
def test_a_zero_prandtl_number_is_refused(tmp_path):
    hits = _hits(tmp_path, "Pr 0.0\n", "Pr", "pr.inp")
    assert any("must be > 0" in h for h in hits), hits
    assert not _value_hits(tmp_path, "Pr 0.7\n", "Pr", "pr2.inp")


def test_a_zero_wind_damping_width_is_refused_only_with_the_damping_on(tmp_path):
    on = "t_force 600.0\ni_damp_wind 1\nzc_damp_wind 20000.0\nzw_damp_wind 0.0\n"
    hits = _hits(tmp_path, on, "zw_damp_wind", "zw.inp")
    assert any("damping mask divides by it" in h for h in hits), hits
    # at i_damp_wind 0 the width divides nothing: no positivity finding,
    # but the stated key is refused as read by no statement of the run
    off = "zw_damp_wind 0.0\n"
    hits = _value_hits(tmp_path, off, "zw_damp_wind", "zw2.inp")
    assert not any("damping mask divides by it" in h for h in hits), hits
    assert any(_PAIR_IDLE in h for h in hits), hits


# --------------------------------------------------------------------------
# The wind ramp's mask pair (issue #925, check_inputs.f value_refusals
# block): read at i_damp_wind 1 alone, stated whole or derived whole there.
# Both rules are presence rules (the solver's found()), the messages the
# solver's first sentences.
# --------------------------------------------------------------------------
_PAIR_HALF = ("i_damp_wind 1 needs both zc_damp_wind and zw_damp_wind, or "
              "neither (the pair is then derived from the terrain and z1_fade)")
_PAIR_IDLE = ("zc_damp_wind and zw_damp_wind shape the near-ground mask of "
              "i_damp_wind 1 alone")
_RAMP = "t_force 600.0\n"


@pytest.mark.parametrize("stated", ["zc_damp_wind 20000.0", "zw_damp_wind 10000.0"])
def test_one_key_of_the_mask_pair_is_refused_at_damping_one(tmp_path, stated):
    text = _RAMP + "i_damp_wind 1\n" + stated + "\n"
    fail, _warn = _validate(tmp_path, text, "half.inp")
    assert any(_PAIR_HALF in f for f in fail), fail
    assert not any(_PAIR_IDLE in f for f in fail), fail


@pytest.mark.parametrize("pair", ["", "zc_damp_wind 20000.0\nzw_damp_wind 10000.0\n"])
def test_the_mask_pair_whole_or_omitted_is_accepted_at_damping_one(tmp_path, pair):
    fail, _warn = _validate(tmp_path, _RAMP + "i_damp_wind 1\n" + pair, "whole.inp")
    assert not [f for f in fail if "damp_wind" in f], fail


@pytest.mark.parametrize("damp, pair, named", [
    (0, "zc_damp_wind 20000.0\nzw_damp_wind 10000.0\n", "zc_damp_wind, zw_damp_wind"),
    (0, "zw_damp_wind 10000.0\n", "zw_damp_wind"),
    (0, "zc_damp_wind 20000.0\n", "zc_damp_wind"),
])
def test_the_mask_pair_is_refused_where_no_mask_is_armed(tmp_path, damp, pair, named):
    text = _RAMP + "i_damp_wind %d\n" % damp + pair
    fail, _warn = _validate(tmp_path, text, "idle.inp")
    hits = [f for f in fail if _PAIR_IDLE in f]
    assert len(hits) == 1, fail
    assert hits[0].startswith("forbidden: %s must NOT be set" % named), hits
    assert not any(_PAIR_HALF in f for f in fail), fail


# --------------------------------------------------------------------------
# The terrain wall forcing's load refusals the deck decides (issue #928,
# wall_ladder.f wl_load()): on the wall-live class the deck is not of the
# full-grid class (i_full 0), a lattice background.neutral is read linearly
# (i_spline 1).  Off the class (a characteristic or open bottom, the
# register off, a mesh without terrain) neither key is constrained by these
# rules.  The rule keyed on the file's form is read from the staged file, and
# is a could-not-check note without one.
# --------------------------------------------------------------------------
_WALL = "i_grid 2\ni_backg_flux 1\n"
_FULL = "this deck's background class has no such column: i_full 1"
_SPL = "this deck's background class has no such column: i_spline other than 1"


@pytest.mark.parametrize("iubc", [0, 1, 11])
def test_the_full_grid_class_is_refused_on_the_wall_live_class(tmp_path, iubc):
    text = _WALL + "iubc_z1 %d\ni_full 1\n" % iubc
    fail, _warn = _validate(tmp_path, text, "full.inp")
    assert any(_FULL in f for f in fail), fail


@pytest.mark.parametrize("extra", ["iubc_z1 8\ni_backg_flux 1\ni_grid 2\n",
                                   "iubc_z1 0\ni_backg_flux 0\ni_grid 2\n",
                                   "iubc_z1 0\ni_backg_flux 1\ni_grid 1\n"])
def test_the_full_grid_refusal_is_confined_to_the_wall_live_class(tmp_path, extra):
    fail, _warn = _validate(tmp_path, "i_full 1\n" + extra, "full2.inp")
    assert not any(_FULL in f for f in fail), fail


@pytest.mark.parametrize("iubc", [0, 1, 11])
def test_a_spline_lattice_is_refused_on_the_wall_live_class(tmp_path, iubc):
    text = _WALL + "iubc_z1 %d\ni_spline 3\n" % iubc
    fail, _notes = _validate_on(tmp_path, text, "spl.inp", "lattice")
    assert any(_SPL in f for f in fail), fail
    fail, _notes = _validate_on(tmp_path, text, "spc.inp", "column")
    assert not any(_SPL in f for f in fail), fail


def test_the_spline_rule_is_noted_where_no_file_is_staged(tmp_path):
    text = _WALL + "iubc_z1 0\ni_spline 3\n"
    fail, notes = _validate_on(tmp_path, text, "spn.inp", None)
    assert not any(_SPL in f for f in fail), fail
    assert any(_SPL in n and "could not check" in n for n in notes), notes


@pytest.mark.parametrize("extra", ["iubc_z1 8\ni_backg_flux 1\ni_grid 2\n",
                                   "iubc_z1 0\ni_backg_flux 0\ni_grid 2\n",
                                   "iubc_z1 0\ni_backg_flux 1\ni_grid 1\n",
                                   "iubc_z1 0\ni_backg_flux 1\ni_grid 2\ni_spline 1\n"])
def test_the_spline_refusal_is_confined_to_the_wall_live_class(tmp_path, extra):
    text = "i_spline 3\n" + extra if "i_spline 1" not in extra else extra
    fail, _notes = _validate_on(tmp_path, text, "spl2.inp", "lattice")
    assert not any(_SPL in f for f in fail), fail


# --------------------------------------------------------------------------
# The background interpolation (issue #501): a value that names no
# implemented kind is refused at the deck check (check_inputs.f i_spline
# range), on either form of background.neutral.
# --------------------------------------------------------------------------
def _sel_hits(tmp_path, text, key, name):
    """The value-check and cross-field findings that name `key=` (a group
    rule's message quotes the condition, which can name the key too)."""
    fail, _warn = _validate(tmp_path, text, name)
    return [f for f in fail
            if f.startswith("value check: %s=" % key)
            or f.startswith("cross-field: %s=" % key)]


@pytest.mark.parametrize("form", [None, "column", "lattice"])
def test_i_spline_2_is_refused_on_either_form(tmp_path, form):
    fail, _notes = _validate_on(tmp_path, "i_spline 2\n", "s.inp", form)
    assert any(f.startswith("value check: i_spline=2") for f in fail), fail


@pytest.mark.parametrize("value", [0, 4, -1])
def test_an_i_spline_outside_the_two_kinds_is_refused(tmp_path, value):
    hits = _sel_hits(tmp_path, "i_spline %d\n" % value, "i_spline",
                     "sk.inp")
    assert any("i_spline=%d" % value in h for h in hits), hits


@pytest.mark.parametrize("value", [1, 3])
def test_the_two_interpolation_kinds_are_accepted(tmp_path, value):
    assert not _sel_hits(tmp_path, "i_spline %d\n" % value, "i_spline",
                         "sa.inp")



# --------------------------------------------------------------------------
# The NOTEs of keys the stated intent does not read (rule R5 of
# doc/source/developer/parameters.rst, its NOTE branch;
# check_inputs.f value_refusals block): informational, never a refusal.
# --------------------------------------------------------------------------
def _inert_notes(tmp_path, text, name="n.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    return vd.notes_inert_intent(vd.parse_deck(str(deck))["present"])


def test_the_first_wave_key_is_named_with_the_count_of_the_others(tmp_path):
    got = _inert_notes(tmp_path, "omega 0.01\npacket_width_z 3000.0\n"
                       "amplitude 1.0\n")
    assert got == ["the deck states amplitude (and 2 more key(s)) of the wave "
                   "source, which i_wave_source 0 does not read: no wave is "
                   "formed"], got


def test_a_single_wave_key_is_named_alone(tmp_path):
    got = _inert_notes(tmp_path, "i_wave_source 0\ni_gw_z_dir 1\n")
    assert got == ["the deck states i_gw_z_dir of the wave source, which "
                   "i_wave_source 0 does not read: no wave is formed"], got


def test_t_force_without_the_ramp_is_noted(tmp_path):
    got = _inert_notes(tmp_path, "t_force 30.0\n")
    assert got == ["the deck states t_force, which i_damp_wind 0 does not "
                   "read: the background wind stands as stated from t = 0"], got


def test_the_keys_of_the_stated_intent_draw_no_note(tmp_path):
    assert _inert_notes(tmp_path, "i_wave_source 1\nomega 0.01\n"
                        "i_damp_wind 1\nt_force 30.0\n") == []


def test_the_noted_keys_are_not_refused(tmp_path):
    fail, _warn = _validate(tmp_path, "amplitude 1.0\nt_force 30.0\n",
                            "n.inp")
    assert not [f for f in fail if "amplitude" in f or "t_force" in f], fail


def test_the_notes_are_the_solver_notes():
    """The solver tests the wave keys in the validator's order and words
    both NOTEs as the validator does."""
    src = open(src_tree.path("check_inputs.f")).read()
    m = re.search(r"wv_keys\(13\) = \(/(.*?)/\)", src, re.S)
    assert m, "the wave-key list of check_inputs.f"
    keys = tuple(re.findall(r"'(\w+) *'", m.group(1)))
    assert keys == vd.WAVE_SOURCE_KEYS, keys
    assert "' of the wave source, which i_wave_source 0 '" in src
    assert "' (and ', trim( cnv_chk ), ' more key(s))'" in src
    assert "'does not read: no wave is formed'" in src
    assert "'NOTE: the deck states t_force, which i_damp_wind 0 '" in src
    assert "'stated from t = 0'" in src
    assert "' = 1): the window multiplies the whole wave '" in src
    assert "'by its value at that cell (1 where the '" in src
    assert "' window is formed, and the wave '" in src
    assert "'does not depend on packet_cent_'//cax_chk" in src
    assert "', and packet_cent_z '" in src
    assert "//'is the reference height of the dispersion '" in src
    assert "//'relation and of the envelope'" in src


def test_a_width_along_a_one_cell_direction_is_noted(tmp_path):
    got = _inert_notes(tmp_path, "i_wave_source 1\nNx 64\nNy 1\nNz 64\n"
                       "packet_width_x 6000.0\npacket_cent_x 0.0\n"
                       "packet_width_y 1.0e9\n")
    assert got == ["packet_width_y is stated but y has one cell (Ny = 1): "
                   "the window multiplies the whole wave by its value at "
                   "that cell (1 where the cell centre is packet_cent_y)"], got


def test_a_z_width_over_one_cell_names_the_reference_height(tmp_path):
    got = _inert_notes(tmp_path, "i_wave_source 1\nNx 64\nNy 8\nNz 1\n"
                       "packet_width_z 6000.0\npacket_cent_z 3.0e4\n")
    assert got == ["packet_width_z is stated but z has one cell (Nz = 1): "
                   "the window multiplies the whole wave by its value at "
                   "that cell (1 where the cell centre is packet_cent_z), "
                   "and packet_cent_z is the reference height of the "
                   "dispersion relation and of the envelope"], got


def test_a_centre_without_its_width_is_noted(tmp_path):
    got = _inert_notes(tmp_path, "i_wave_source 1\nNx 64\nNy 8\nNz 64\n"
                       "packet_cent_x 0.0\npacket_cent_z 3.0e4\n"
                       "packet_width_z 6000.0\n")
    assert got == ["packet_cent_x is stated but packet_width_x is 0: no x "
                   "window is formed, and the wave does not depend on "
                   "packet_cent_x"], got


def test_a_centred_window_over_several_cells_draws_no_note(tmp_path):
    got = _inert_notes(tmp_path, "i_wave_source 1\nNx 64\nNy 8\nNz 64\n"
                       "packet_cent_x 0.0\npacket_width_x 6000.0\n"
                       "packet_width_y 6000.0\n")
    assert got == [], got


# --------------------------------------------------------------------------
# The horizontal plane with its ghost layer.
_NODES = "the largest default integer, in which the solver counts horizontal"
_LIMIT = 2**31 - 1                     # huge() of a 4-byte default integer
# The edges formed from the rule (Nx+2)*(Ny+2) <= _LIMIT: the largest
# admitted square and the smallest refused one, and the same on a thin
# Ny 1 plane of three rows.
_SQ = math.isqrt(_LIMIT) - 2
_THIN = _LIMIT // 3 - 2


def test_the_edges_are_the_rule():
    assert (_SQ + 2)**2 <= _LIMIT < (_SQ + 3)**2
    assert (_THIN + 2)*3 <= _LIMIT < (_THIN + 3)*3


@pytest.mark.parametrize("nx, ny", [(50000, 50000), (_SQ + 1, _SQ + 1),
                                    (_THIN + 1, 1)])
def test_a_horizontal_plane_count_above_the_default_integer_is_refused(
        tmp_path, nx, ny):
    """The least excess of a square and of a thin Ny 1 plane, and the
    solver row's deck."""
    got = _hits(tmp_path, "Nx %d\nNy %d\nNz 8\n" % (nx, ny), _NODES)
    assert len(got) == 1, got
    assert "(Nx+2)*(Ny+2)" in got[0] and "2147483647" in got[0]
    assert got[0].endswith("; lower Nx or Ny"), got[0]


@pytest.mark.parametrize("nx, ny", [(_SQ, _SQ), (_THIN, 1),
                                    (999999, 1000)])
def test_a_horizontal_plane_count_within_the_default_integer_is_accepted(
        tmp_path, nx, ny):
    """The largest admitted square and thin plane, and a wide box."""
    assert _hits(tmp_path, "Nx %d\nNy %d\nNz 8\n" % (nx, ny), _NODES) == []


def test_the_horizontal_plane_refusal_is_the_solver_rule():
    """The solver forms the padded plane in 8-byte integers, compares it
    with the largest default integer and words its refusal as the validator
    does, ending with the remedy."""
    src = open(src_tree.path("check_inputs.f")).read()
    assert "npl_chk = ( int(Nx,8) + 2 )*( int(Ny,8) + 2 )" in src
    assert "npl_chk .gt. int(huge(Nx),8)" in src
    assert "' give (Nx+2)*(Ny+2) = '" in src
    assert "' points of the horizontal plane with its ghost layer, '//" in src
    assert ("'which the solver counts horizontal points; lower Nx or '//"
            in src)
