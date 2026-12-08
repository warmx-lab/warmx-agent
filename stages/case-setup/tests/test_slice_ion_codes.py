"""validate_deck must mirror check_inputs' slice-code rule for the
ionosphere block: a slice field code 21-29 on a deck without the
ionosphere is refused by the solver (check_inputs.f, the slice-code block,
'slc_field ionosphere code ... requires i_ionosphere >= 1'), so the
validator refuses it too, as it refuses the sub_field twin; an ionosphere
deck admits the codes.  No fixture data: every deck is written to
pytest's tmp_path."""
import validate_deck as vd

BASE = ("Nx 100\nNy 1\nNz 64\ni_grid 1\nn_steps 100\nn_skip_slc 10\n"
        "slc_xz_y1 0.0\n")


def _fails(tmp_path, extra):
    p = tmp_path / "warmx.inp"
    p.write_text(BASE + extra)
    fail, _warn = vd.validate(str(p))
    return [f for f in fail if "slc_field" in f]


def test_ion_slice_code_without_ionosphere_is_refused(tmp_path):
    f = _fails(tmp_path, "slc_field1 1\nslc_field2 24\n")
    assert any("ionosphere code 24" in m and "i_ionosphere >= 1" in m
               for m in f), f


def test_ion_slice_code_with_ionosphere_passes(tmp_path):
    f = _fails(tmp_path, "i_ionosphere 1\nslc_field1 1\nslc_field2 24\n")
    assert not any("ionosphere code" in m for m in f), f


def test_neutral_slice_codes_pass(tmp_path):
    f = _fails(tmp_path, "slc_field1 1\nslc_field2 5\n")
    assert not any("ionosphere code" in m for m in f), f


def _all_fails(tmp_path, extra):
    p = tmp_path / "warmx.inp"
    p.write_text(BASE + extra)
    fail, _warn = vd.validate(str(p))
    return fail


def test_field_code_without_ionosphere_is_refused(tmp_path):
    f = _fails(tmp_path, "slc_field1 1\nslc_field2 44\n")
    assert any("ionosphere code 44" in m and "i_ionosphere >= 1" in m
               for m in f), f


def test_field_code_one_way_passes_and_exchange_code_needs_two_way(tmp_path):
    f = _fails(tmp_path, "i_ionosphere 1\nslc_field1 44\nslc_field2 47\n")
    assert not any("code 44" in m or "code 47" in m for m in f), f
    f = _fails(tmp_path, "i_ionosphere 1\nslc_field1 50\n")
    assert any("code 50" in m and "i_ionosphere = 2" in m for m in f), f
    f = _fails(tmp_path, "i_ionosphere 2\nslc_field1 50\nslc_field2 53\n")
    assert not any("code 50" in m or "code 53" in m for m in f), f


def test_new_codes_refused_on_the_forest(tmp_path):
    f = _all_fails(tmp_path, "i_ionosphere 2\ni_amr 1\nslc_field1 53\n")
    assert any("slc_field code 53" in m and "i_amr = 0" in m for m in f), f


def test_field_code_on_terrain_refuses_only_the_whole_column_fade(tmp_path):
    # the rule is the mesh rule (the fade-top node at or below the bottom
    # face of the lowest solved row, checked by the solver at the start of
    # the leg); the deck check refuses only z1_fade = 0, the fade over the
    # whole column, and never a deck the mesh rule can admit: a fade top
    # above z_iono_bot (8.0e4 by default) can still lie at or below that face
    base = BASE.replace("i_grid 1", "i_grid 2")
    p = tmp_path / "t.inp"
    for extra, refused in (("", True), ("z1_fade 0.0\n", True),
                           ("z1_fade 2.0e4\n", False),
                           ("z1_fade 8.0e4\n", False),
                           ("z1_fade 8.1e4\n", False),
                           ("z1_fade 1.0e5\n", False)):
        p.write_text(base + "i_ionosphere 1\nslc_field1 45\n" + extra)
        fail, _warn = vd.validate(str(p))
        hit = [m for m in fail if "slc_field code 45" in m and "z1_fade" in m]
        assert bool(hit) == refused, (extra, fail)
        if refused:
            assert "z1_fade = 0" in hit[0] and "mesh" in hit[0], hit
    # the exchange codes are pointwise, not a gradient: no terrain rule
    p.write_text(base + "i_ionosphere 2\nslc_field1 50\n")
    fail, _warn = vd.validate(str(p))
    assert not any("slc_field code 50" in m for m in fail), fail


def test_region_list_mirrors_the_slice_rules(tmp_path):
    extra = ("i_ionosphere 1\nn_skip_s 10\nx_beg_sub1 0.0\nx_end_sub1 1.0\n"
             "sub_field1 1\nsub_field2 51\n")
    f = _all_fails(tmp_path, extra)
    assert any("sub_field code 51" in m and "i_ionosphere = 2" in m for m in f), f
    f = _all_fails(tmp_path, extra.replace("sub_field2 51", "sub_field2 60"))
    assert any("sub_field value 60" in m for m in f), f
    f = _all_fails(tmp_path, extra.replace("sub_field2 51", "sub_field2 46"))
    assert not any("sub_field" in m and "46" in m for m in f), f
