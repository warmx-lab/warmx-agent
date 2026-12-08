"""validate_deck must mirror check_inputs' region-stream rules
(issues #192, #197 and #292).

The box stream carries up to eight requests per deck, each given in
coordinate form by `x_beg_sub<n>`/`x_end_sub<n>` and its y and z twins: an
axis pair is complete or absent (an absent pair spans the whole axis), a
request exists as soon as any of its six keys is given, the requests are
numbered contiguously from 1, the per-request strides are >= 1, an armed
cadence needs at least one request, and a request needs an armed cadence.  A
cadence counts as armed as soon as either key is set, whatever n_steps the leg
runs.
Alongside them: `n_skip_t` and `t_skip_t` are mutually exclusive, and
`sub_field` code 8 (the plane-normal omega component) has no meaning for a
region. Each case below writes a deck the solver would refuse (or, for the
positive controls, accept) and asserts the validator reaches the same
verdict, so an armed-stream deck cannot pass validation and then be refused
at `check_inputs`.

Only the region-stream violations are inspected: the skeleton decks are
deliberately incomplete in other respects, so the surrounding required-field
violations are filtered out rather than fixed.

No fixture data: every deck is written to pytest's tmp_path.
"""
import validate_deck as vd

# a minimal armed skeleton: the region checks need Nx/Ny/Nz for the box
# bounds and n_steps for the "armed" cadence test, nothing else.
BASE = "Nx 100\nNy 1\nNz 64\ni_grid 1\nn_steps 100\n"

# one complete box request, all three axes bounded
BOX1 = ("x_beg_sub1 0.0\nx_end_sub1 1000.0\n"
        "y_beg_sub1 0.0\ny_end_sub1 100.0\n"
        "z_beg_sub1 0.0\nz_end_sub1 5000.0\n")

# a second request, z only (x and y span their whole axes)
BOX2 = "z_beg_sub2 1000.0\nz_end_sub2 4000.0\n"


# the region checks tag every message with an issue number
_MARKERS = ("#192", "#197", "#292")


def region_fails(tmp_path, extra, name="warmx.inp"):
    """The issue #192 violations only, in deck order."""
    p = tmp_path / name
    p.write_text(BASE + extra)
    fail, _warn = vd.validate(str(p))
    return [f for f in fail if any(m in f for m in _MARKERS)]


def test_incomplete_axis_pair_is_refused(tmp_path):
    """A lone x_beg_sub1 cannot resolve a box edge: the pair is complete or
    absent, and an absent pair spans the whole axis."""
    f = region_fails(tmp_path, "n_skip_s 10\nx_beg_sub1 0.0\n"
                     "z_beg_sub1 0.0\nz_end_sub1 5000.0\n")
    assert any("x-axis pair of subvolume request 1 is incomplete" in m
               for m in f)


def test_absent_axis_pair_spans_the_whole_axis(tmp_path):
    """The positive control for the rule above: a request bounded on z alone
    is complete -- x and y span their whole axes."""
    f = region_fails(tmp_path, "n_skip_s 10\nz_beg_sub1 0.0\n"
                     "z_end_sub1 5000.0\n")
    assert not f, f


def test_numbering_gap_is_refused(tmp_path):
    """Requests are numbered contiguously from 1: reg_resolve stops at the
    first empty slot, so a request in slot 3 with slot 2 empty would be
    silently dropped."""
    f = region_fails(tmp_path, "n_skip_s 10\n" + BOX1 +
                     "z_beg_sub3 1000.0\nz_end_sub3 4000.0\n")
    assert any("request 3 is given but request 2 is not" in m for m in f)


def test_zero_stride_is_refused(tmp_path):
    """A stride below 1 would sample no cells (and divide the ladder by
    zero); the strides are per request, like the coordinate pairs."""
    f = region_fails(tmp_path, "n_skip_s 10\n" + BOX1 + "i_skip_sub1 0\n")
    assert any("i_skip_sub1 must be >= 1" in m for m in f)


def test_armed_cadence_with_no_request_is_refused(tmp_path):
    """An armed box cadence with no request would write nothing at all."""
    f = region_fails(tmp_path, "n_skip_s 10\n")
    assert any("armed but no box request" in m for m in f)


def test_a_cadence_longer_than_the_leg_still_arms_the_box(tmp_path):
    """The box cadence is armed as soon as either key is SET -- region_output's
    own l_box_armed predicate never consults n_steps -- so n_skip_s 500 on a
    100-step leg with no request is refused, not silently accepted."""
    f = region_fails(tmp_path, "n_skip_s 500\n")
    assert any("armed but no box request" in m for m in f)


def test_request_without_an_armed_cadence_is_refused(tmp_path):
    """The converse: a box the deck describes but never writes is a silently
    inert deck, so it is refused rather than accepted."""
    f = region_fails(tmp_path, BOX1)
    assert any("would never be written" in m for m in f)


def test_two_requests_pass(tmp_path):
    """The positive control for the family: two contiguously numbered
    requests, the second bounded on z alone, raise no violation."""
    f = region_fails(tmp_path, "n_skip_s 10\n" + BOX1 + BOX2)
    assert not f, f


def test_both_station_cadence_forms_are_refused(tmp_path):
    """n_skip_t and t_skip_t are mutually exclusive (newly enforced)."""
    f = region_fails(tmp_path, "n_skip_t 10\nt_skip_t 1.0\n")
    assert any("n_skip_t and t_skip_t are mutually exclusive" in m for m in f)


def test_sub_field_code_8_is_refused(tmp_path):
    """Code 8 is the plane-NORMAL omega component: it has no meaning for a
    volume region, so the registry code is refused rather than reinterpreted."""
    f = region_fails(tmp_path, "n_skip_s 10\n" + BOX1 + "sub_fields 1 8\n")
    assert any("code 8" in m for m in f)


def test_zoned_deck_accepts_a_box_request(tmp_path):
    """A box request needs no zoned rule: it is coordinate form on every
    deck, and reg_resolve renders one piece per intersected zone at that
    zone's native resolution inside one block-mosaic product (issue #197)."""
    f = region_fails(tmp_path, "k_interfaces 32\nn_skip_s 10\n" + BOX1)
    assert not f, f


# --- issue #197: zoned station probes (per-probe zone confinement) ---
#
# On a zoned deck a probe's k range is global (z is never coarsened) and
# picks the owning zone; the cross-axis i/j ranges are the owning zone's
# own interior indices.  Only i_dir_ts=1/2 carry their k range in the
# deck, so only those classes are deck-checkable; i_dir_ts=3 resolves k
# from pos_ts against the mesh and is checked in reg_resolve alone.

ZTS = "k_interfaces 16\nn_skip_t 10\n"


def test_zoned_station_k_crossing_is_refused(tmp_path):
    """A probe whose k range straddles the interface (zone 0 tops out at
    k=17 for k_interface=16) must be refused."""
    f = region_fails(tmp_path, ZTS + "i_dir_ts1 2\npos_ts1 50.0\n"
                     "i_beg_ts1 2\ni_end_ts1 10\nk_beg_ts1 10\nk_end_ts1 30\n")
    assert any("crosses the zone" in m for m in f)


def test_zoned_station_upper_zone_i_range_is_refused(tmp_path):
    """A zone-1 probe's i range is zone-local: with Nx=100 the zone-1
    interior is 2..51, so i_end_ts=60 is out of range."""
    f = region_fails(tmp_path, ZTS + "i_dir_ts1 2\npos_ts1 50.0\n"
                     "i_beg_ts1 2\ni_end_ts1 60\nk_beg_ts1 20\nk_end_ts1 30\n")
    assert any("i range exceeds zone 1" in m for m in f)


def test_zoned_station_confined_probe_passes(tmp_path):
    """The positive control: a zone-1 probe with zone-local indices in
    range raises no region violation."""
    f = region_fails(tmp_path, ZTS + "i_dir_ts1 2\npos_ts1 50.0\n"
                     "i_beg_ts1 2\ni_end_ts1 10\nk_beg_ts1 20\nk_end_ts1 25\n")
    assert not f, f


def test_zoned_station_d1_j_range_is_refused(tmp_path):
    """The j-range twin of the i-range rule: an i_dir_ts=1 probe's j
    range is zone-local (Ny=8, zone 1 interior j = 2..5)."""
    f = region_fails(tmp_path, "Ny 8\nk_interfaces 16\nn_skip_t 10\n"
                     "i_dir_ts1 1\npos_ts1 50.0\n"
                     "j_beg_ts1 2\nj_end_ts1 7\nk_beg_ts1 20\nk_end_ts1 25\n")
    assert any("j range exceeds zone 1" in m for m in f)


def test_punctuated_interface_list_is_refused(tmp_path):
    """A nonzero k_interface entry after a zero entry is refused: the
    solver's interface count is the leading nonzero run, so the entry
    would be silently ignored while other checks counted it."""
    f = region_fails(tmp_path,
                     "k_interface1 16\nk_interface3 32\nn_skip_t 10\n")
    assert any("nonzero after a zero entry" in m for m in f)


def test_ny_zero_deck_reports_gracefully(tmp_path):
    """A malformed Ny=0 deck with zoned probes must produce a normal
    failure report (the Ny minimum), not an exception from the
    zone-dimension arithmetic."""
    p = tmp_path / "warmx.inp"
    p.write_text("Nx 100\nNy 0\nNz 64\ni_grid 1\nn_steps 100\n" + ZTS +
                 "i_dir_ts1 1\npos_ts1 50.0\n"
                 "j_beg_ts1 2\nj_end_ts1 2\nk_beg_ts1 20\nk_end_ts1 25\n")
    fail, _warn = vd.validate(str(p))
    assert any("Ny" in m for m in fail)


def test_gap_probe_is_not_evaluated(tmp_path):
    """The solver stops at the first i_dir_ts gap; a probe declared in
    slot 3 with slot 2 absent is never evaluated, so the validator
    must not fail its (never-consulted) zone confinement."""
    f = region_fails(tmp_path, ZTS + "i_dir_ts1 3\npos_ts1 5000.0\n"
                     "i_beg_ts1 2\ni_end_ts1 9\nj_beg_ts1 2\nj_end_ts1 2\n"
                     "i_dir_ts3 2\npos_ts3 50.0\n"
                     "i_beg_ts3 2\ni_end_ts3 9\nk_beg_ts3 10\nk_end_ts3 30\n")
    assert not any("crosses the zone" in m for m in f), f


def test_zoned_station_y_saturation_accepts_one_cell_zone(tmp_path):
    """y coarsening SATURATES at one cell (ny_c = min(2**L, Ny),
    set_pencil_dims): on an Ny=4 deck a zone-2 probe's j interior is
    2..2, and the mirror must not integer-divide it to zero and refuse
    a legal j=2..2 range (the divisor is min(2**L, Ny), not 2**L)."""
    f = region_fails(tmp_path, "Ny 4\nk_interfaces 8 16\nn_skip_t 10\n"
                     "i_dir_ts1 1\npos_ts1 50.0\n"
                     "j_beg_ts1 2\nj_end_ts1 2\nk_beg_ts1 20\nk_end_ts1 25\n")
    assert not f, f


def test_zoned_station_dir3_probe_is_not_deck_checked(tmp_path):
    """An i_dir_ts=3 probe resolves its k from pos_ts against the mesh,
    which the deck validator cannot see; its zone confinement is enforced
    by reg_resolve at init, so the validator raises nothing here."""
    f = region_fails(tmp_path, ZTS + "i_dir_ts1 3\npos_ts1 5000.0\n"
                     "i_beg_ts1 2\ni_end_ts1 60\nj_beg_ts1 2\nj_end_ts1 2\n")
    assert not f, f
