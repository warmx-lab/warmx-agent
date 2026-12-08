"""Dynamic regrids and the frames column on a zoned patch forest (issue
#347).

A zoned deck (k_interface) under i_amr=1 is admitted with dynamic regrids
(amr_regrid_int > 0, i_amr_spinup 0 beside it) on both cores: the regrid
refines and releases the (2,2) families above the deck and the (2,1)
families of a coarsened zone, never below a leaf's zone depth.  Level
subcycling is admitted with its time levels above the deck alone (every
zone and every zone step on the deck clock), with a NOTE that says so and
the explicit-core WARNING restated per time level, and so is the ion vote
amr_ind=4 (a (2,1) family read on its parent lattice, with a NOTE), and
the overturning closure i_ovmix=1 at every level (the zone engine's
interface statement, refined leaves included, and the history column
n_unst_if of the interface census, with a NOTE; a refined forest under
level subcycling stays refused, and so does a dynamic refined forest off
the unit coefficient cadence, whose closure family is formed on that
cadence alone), and the field-aligned promotion amr_bprom (the lattice read
on the source's zone-host-depth ancestor, with a NOTE).  What stays refused
on a zoned deck keeps its own message: a terrain forest outside the
wind-column class; the static leaf map with regrids stays refused on every
forest.

  * the solver no longer states the zoned regrid refusal nor the vote's
    refusal, and states the vote's (2,1) statement in a NOTE;
  * validate_deck admits a dynamic zoned forest on the explicit and the
    IMEX core, with or without the static spin-up, and keeps the kept
    refusals, each with its own message;
  * a refined zoned forest on a time-varying lattice background.neutral is
    admitted, static or dynamic: the frames column is per zone and every
    leaf takes its own zone's column, a leaf no column serves stopping the
    run at load (amr_driver.f amr_frm_refresh()); a zoned terrain forest
    off a lattice stays refused, read from the staged file;
  * the generated schema prose of k_interface and i_amr states none of the
    refusals the deck check has lifted (the static zoned forest, the
    ionosphere on the host-depth class alone, the refined forest on a
    lattice) nor the retired startup refusal of a time-varying lattice:
    build_schema.py --check compares the prose with its builder, not with
    check_inputs.f, so the absent fragments are pinned here.
"""

import pytest

import build_schema as B
import schema_io
import src_tree
import validate_deck as vd
from conftest import plant_neutral

RETIRED = ("i_amr=1 on a zoned deck requires a static forest "
           "(amr_regrid_int=0)")
VOTE = "i_amr=1 on a zoned deck refuses amr_ind=4"


def _src():
    return open(src_tree.path("check_inputs.f", B.SRC),
                encoding="utf-8", errors="replace").read()


def _fails(tmp_path, text, name="a.inp", form=None):
    """The violations of the deck `text`, alone in its directory, with a
    background.neutral of `form` ('column' or 'lattice') staged beside it,
    or none."""
    d = tmp_path / name.replace(".", "_")
    d.mkdir()
    deck = d / name
    deck.write_text(text)
    if form is not None:
        plant_neutral(str(d), form, nt=3 if form == "lattice" else 1)
    fail, _warn = vd.validate(str(deck))
    return fail


def _deck(core=1, regrid=8, spinup=0, lmax=1, extra=""):
    s = ("i_amr 1\nNx 64\nNy 1\nNz 128\namr_bx 8\namr_bz 8\n"
         "amr_max_level %d\namr_regrid_int %d\ni_amr_spinup %d\n"
         "k_interface1 64\n" % (lmax, regrid, spinup))
    if core == 1:
        s += "i_dycore 1\ntheta_imp 1.0\n"
    else:
        s += "i_dycore 0\n"
    return s + extra


def test_the_solver_retires_the_zoned_regrid_refusal():
    text = _src()
    assert "'static forest (amr_regrid_int=0):', newline," not in text
    assert "'not built yet (issue #347).', newline," not in text
    assert "if( amr_ind .eq. 4 ) then" in text
    assert "'the parent lattice of a (2,1) family and the '," not in text
    assert "'zoned forest is static.  Use amr_ind 3 or '," not in text
    assert "'NOTE: amr_ind=4 on a zoned deck: a leaf '," in text


@pytest.mark.parametrize("core", [0, 1])
@pytest.mark.parametrize("spinup", [0, 1])
def test_a_dynamic_zoned_forest_is_admitted(tmp_path, core, spinup):
    fail = _fails(tmp_path, _deck(core=core, spinup=spinup))
    assert not [f for f in fail if "zoned" in f or "amr_regrid_int" in f
                or RETIRED in f], fail


def test_the_wave_recipe_is_admitted_on_a_zoned_forest(tmp_path):
    rcp = ("amr_ind 3\namr_rho_exp 0.25\namr_ahi 0.05\namr_alo 1.0e-9\n"
           "amr_rt_tol 1.0e-9\namr_cf_ramp 8\n")
    fail = _fails(tmp_path, _deck(extra=rcp))
    assert not [f for f in fail if "zoned" in f], fail


BPROM = "i_amr=1 on a zoned deck refuses amr_bprom>0"


def test_the_solver_admits_the_promotion_on_a_zoned_deck():
    text = _src()
    assert "'amr_bprom>0: the field-aligned', newline," not in text
    assert "'NOTE: amr_bprom>0 on a zoned deck: the '," in text


@pytest.mark.parametrize("key", ["", "w_amr_ion 4.8\n"])
def test_the_promotion_is_admitted_on_a_dynamic_zoned_forest(tmp_path, key):
    fail = _fails(tmp_path, _deck(core=1, extra="i_ionosphere 1\n"
                                  "iubc_x1 5\niubc_x2 5\namr_bprom 1\n" + key))
    assert not [f for f in fail if BPROM in f or "zoned deck" in f], fail


SUBCYC = "i_amr=1 on a zoned deck refuses i_amr_subcycle=1"


def test_the_solver_admits_level_subcycling_on_a_zoned_deck():
    text = _src()
    assert "'i_amr_subcycle=1: every depth at', newline," not in text
    assert "'NOTE: i_amr_subcycle=1 on a zoned deck: '," in text
    assert "'zone step is not a clock step); the '," in text
    # the explicit-core WARNING doubles per time level above the deck
    assert "'each time level above the deck (CFL_vis,l = '," in text
    assert "'each level (CFL_vis,l = 2**l * CFL_vis,0); a '," not in text


@pytest.mark.parametrize("core", [0, 1])
@pytest.mark.parametrize("regrid,spinup", [(0, 1), (8, 0)])
def test_level_subcycling_is_admitted_on_a_zoned_forest(tmp_path, core,
                                                        regrid, spinup):
    fail = _fails(tmp_path, _deck(core=core, regrid=regrid, spinup=spinup,
                                  extra="i_amr_subcycle 1\n"))
    assert not [f for f in fail if SUBCYC in f or "zoned" in f], fail


def test_the_subcycled_zoned_imex_forest_in_the_lie_split_is_admitted(
        tmp_path):
    # under subcycling the solver resolves an unstated i_imp_lie to 1 and
    # refuses a stated 0 (a statedness rule the offline evaluator leaves to
    # the prose); a stated 1 is the arrangement
    fail = _fails(tmp_path, _deck(core=1, extra="i_amr_subcycle 1\n"
                                  "i_imp_lie 1\n"))
    assert not [f for f in fail if "i_imp_lie" in f or "zoned" in f], fail


@pytest.mark.parametrize("core", [0, 1])
def test_the_vote_is_admitted_on_a_dynamic_zoned_forest(tmp_path, core):
    fail = _fails(tmp_path, _deck(core=core, extra="i_ionosphere 1\n"
                                  "iubc_x1 5\niubc_x2 5\n"
                                  "amr_ind 4\namr_ion_ahi 1.0e-2\n"))
    assert not [f for f in fail if VOTE in f or "zoned deck" in f], fail


OVM = "i_amr=1 on a zoned deck refuses i_ovmix=1"
OVM_REF = "i_ovmix=1 is admitted on a level-0 patch forest only"


def test_the_solver_admits_the_overturning_closure_on_a_zoned_forest():
    text = _src()
    assert "'i_ovmix=1: the overturning closure''s'," not in text
    assert "if( i_ovmix .eq. 1 .and. amr_max_level .eq. 0 ) then" not in text
    assert "'NOTE: i_ovmix=1 on a zoned forest: the '," in text
    # the refined refusal is retired, the census NOTE stated on both engines
    assert "'ERROR: i_ovmix=1 is admitted on a level-0 '," not in text
    assert "'NOTE: i_ovmix=1 on a zoned deck: the unstable '," in text


@pytest.mark.parametrize("core", [0, 1])
def test_the_overturning_closure_is_admitted_at_host_depth(tmp_path, core):
    fail = _fails(tmp_path, _deck(core=core, regrid=0, spinup=1, lmax=0,
                                  extra="i_ovmix 1\ni_diff_meanU 1\n"
                                  "i_diff_meanT 1\n"))
    assert not [f for f in fail if OVM in f or OVM_REF in f
                or "zoned deck" in f], fail


@pytest.mark.parametrize("core", [0, 1])
@pytest.mark.parametrize("regrid,spinup", [(0, 1), (8, 0)])
def test_the_refined_zoned_overturning_closure_is_admitted(tmp_path, core,
                                                           regrid, spinup):
    fail = _fails(tmp_path, _deck(core=core, regrid=regrid, spinup=spinup,
                                  extra="i_ovmix 1\n"
                                  "i_diff_meanU 1\ni_diff_meanT 1\n"))
    assert not [f for f in fail if OVM in f or OVM_REF in f
                or "zoned deck" in f], fail


def test_the_refined_unzoned_overturning_closure_is_admitted(tmp_path):
    deck = _deck(core=1, extra="i_ovmix 1\ni_diff_meanU 1\n"
                 "i_diff_meanT 1\n").replace("k_interface1 64\n", "")
    fail = _fails(tmp_path, deck)
    assert not [f for f in fail if OVM_REF in f or "i_ovmix" in f], fail


OVM_SUB = "i_ovmix=1 on a refined patch forest refuses level subcycling"


@pytest.mark.parametrize("zoned", [True, False])
def test_the_subcycled_refined_closure_stays_refused(tmp_path, zoned):
    deck = _deck(core=1, extra="i_ovmix 1\ni_diff_meanU 1\n"
                 "i_diff_meanT 1\ni_amr_subcycle 1\n")
    if not zoned:
        deck = deck.replace("k_interface1 64\n", "")
    fail = _fails(tmp_path, deck)
    assert [f for f in fail if OVM_SUB in f], fail


OVM_CAD = "i_ovmix=1 on a dynamic refined forest refuses a coefficient cadence"


@pytest.mark.parametrize("zoned", [True, False])
@pytest.mark.parametrize("cadence", ["n_skip_mol 2\n",
                                     "n_les 2\nn_skip_model 2\n"])
def test_the_dynamic_refined_closure_off_the_unit_cadence_is_refused(
        tmp_path, zoned, cadence):
    # the closure's family is formed by its rebuild on the coefficient
    # cadence alone, so off that cadence a leaf born at a regrid would book
    # its faces from a stale family: the class is refused, not noted
    deck = _deck(core=1, extra="i_ovmix 1\ni_diff_meanU 1\n"
                 "i_diff_meanT 1\n" + cadence)
    if not zoned:
        deck = deck.replace("k_interface1 64\n", "")
    fail = _fails(tmp_path, deck)
    assert [f for f in fail if OVM_CAD in f], fail


@pytest.mark.parametrize("regrid,spinup,lmax,cadence", [
    (8, 0, 1, "n_skip_mol 1\n"),      # the unit cadence: admitted
    (0, 1, 1, "n_skip_mol 2\n"),      # a static refined forest
    (8, 0, 0, "n_skip_mol 2\n"),      # a level-0 forest with regrids
])
def test_the_closure_outside_the_refused_cadence_class_is_admitted(
        tmp_path, regrid, spinup, lmax, cadence):
    fail = _fails(tmp_path, _deck(core=1, regrid=regrid, spinup=spinup,
                                  lmax=lmax, extra="i_ovmix 1\n"
                                  "i_diff_meanU 1\ni_diff_meanT 1\n"
                                  + cadence))
    assert not [f for f in fail if OVM_CAD in f], fail


def test_the_solver_refuses_the_dynamic_refined_closure_off_cadence():
    text = _src()
    assert "'NOTE: i_ovmix=1 on a dynamic refined forest at '," not in text
    assert "'ERROR: i_ovmix=1 on a dynamic refined forest '," in text
    assert "'overturning_forest.f ov_forest_rebuild()'," in text
    assert ("amr_regrid_int .gt. 0 .and. ( n_skip_mol .gt. 1 .or."
            in text)


def test_the_solver_states_the_subcycled_refusal_and_the_census():
    text = _src()
    assert "'ERROR: i_ovmix=1 on a refined patch forest '," in text
    assert "'refuses level subcycling (i_amr_subcycle=1): '," in text
    assert "'n_unst_if counts the cells with '," in text


def test_the_schema_states_no_refined_closure_refusal():
    schema = B.build()
    text = str(schema)
    assert "i_ovmix=1 is admitted on a level-0 patch forest only" not in text
    assert "a refined zoned forest is refused by the i_ovmix rule" not in text


FRAMES = "requires amr_max_level=0"
TERRAIN = "i_amr=1 on a zoned terrain deck (i_grid=2) requires a lattice"


def test_the_solver_retires_the_refined_frames_refusal():
    text = _src()
    assert "'frames pair, and the deck check cannot '," not in text
    # the per-zone frames column's run-time invariant is the load's stop
    assert "amr_driver.f amr_frm_refresh() stops on a leaf no column" in text


@pytest.mark.parametrize("regrid,spinup", [(0, 1), (8, 0)])
def test_a_refined_zoned_frames_forest_is_admitted(tmp_path, regrid,
                                                   spinup):
    fail = _fails(tmp_path, _deck(regrid=regrid, spinup=spinup),
                  form="lattice")
    assert not [f for f in fail if FRAMES in f or "zoned" in f], fail


def test_a_zoned_terrain_forest_off_a_lattice_is_refused(tmp_path):
    fail = _fails(tmp_path, _deck(extra="i_grid 2\n"), form="column")
    assert [f for f in fail if TERRAIN in f], fail
    fail = _fails(tmp_path, _deck(extra="i_grid 2\n"), "w.inp", form="lattice")
    assert not [f for f in fail if TERRAIN in f], fail
    # with no file staged the rule reads the file's form: a could-not-check
    # note, never a verdict
    deck = tmp_path / "n.inp"
    deck.write_text(_deck(extra="i_grid 2\n"))
    notes = []
    fail, _w = vd.validate(str(deck), notes=notes)
    assert not [f for f in fail if TERRAIN in f], fail
    assert [n for n in notes if TERRAIN in n and "could not check" in n], notes


# Fragments of refusals the deck check no longer makes (and of the
# retired startup refusal of a time-varying lattice under i_amr=1); the
# prose of master 3bac836b carried each of them.
STALE = ("amr_regrid_int=0",
         "static x-z forest",
         "static host-depth class",
         "a refined ion forest (amr_max_level>0 with i_ionosphere>=1)",
         "amr_max_level>0 with the ionosphere",
         "forest and a terrain",
         "Ntwind>1 (a multi-time")


@pytest.mark.parametrize("label", ["k_interface", "i_amr"])
def test_the_schema_prose_states_no_lifted_zoned_refusal(label):
    prose = " ".join(schema_io.get_parameters()[label]["constraints"])
    assert not [s for s in STALE if s in prose], label
    # what the deck check states on every zoned forest since dynamic
    # regrids and the refined ionosphere were admitted
    assert "with dynamic regrids" in prose, label
    assert "at any amr_max_level" in prose, label
    assert "the plasma on the leaves" in prose, label
    assert "both host modes" not in prose, label


def test_the_frames_class_runs_under_subcycling_on_a_per_level_clock():
    # the load-time statement the deck check cannot make (Ntwind is read
    # with the lattice): subcycling runs on the frames class, zoned or
    # not, and the frames class is admitted without a load-time stop
    prose = " ".join(schema_io.get_parameters()["i_amr"]["constraints"])
    assert "with Ntwind>1 stops at AMR startup" not in prose
    assert "the frames class) is admitted" in prose
    assert "refreshed at its own level's crossing of a frame time" in prose
