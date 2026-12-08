"""The ionosphere on a zoned patch forest (issue #347).

A zoned deck (k_interface) with i_ionosphere >= 1 runs under i_amr=1 with
the plasma on the leaves (the forest-resident plasma, the forest's one ion
path) at any amr_max_level, where every in-band interface is a (2,1) z face
of the leaf plasma and a leaf refined above its zone carries the plasma at
its own resolution.  The ion vote amr_ind=4 runs on a zoned ion deck (a
(2,1) family read on its parent lattice, with a NOTE).  No message advises
the internal-tier weight w_amr_ion on a zoned ion forest, and the
refinement-band NOTE of the ion band prints only where refinement exists
(amr_max_level >= 1).

  * the solver, parsed from check_inputs.f, states the vote's NOTE,
    and the retired refusals of the vote, of the ionosphere and of a
    refined ion forest with zones are gone, as are the removed migration
    key and the NOTE of the retired host-slab resolution;
  * validate_deck admits a zoned ion forest at any amr_max_level, static
    or dynamic, the vote among them, with and without a stated w_amr_ion;
    a forest without zones and a zoned deck without the ionosphere are not
    touched; no note names w_amr_ion;
  * the 3-D zoned ionosphere's topmost-zone y rule (Ny / 2**n_interfaces
    >= 3) is mirrored offline with the solver's message;
  * the zoned forest at Ny > 1 (issue #640) is bound by the zone y rule on
    the coarsest zone (Ny / 2**n a multiple of n_pencil_y, two planes per
    y block, three at one block), mirrored with the solver's message, and
    the retired refusal of Ny > 1 on a zoned forest is gone.
"""

import pytest

import build_schema as B
import src_tree
import validate_deck as vd

LVL_RETIRED = ("i_amr=1 on a zoned deck with the ionosphere "
               "(i_ionosphere>=1) requires amr_max_level=0")
VOTE = "i_amr=1 on a zoned deck refuses amr_ind=4"
RETIRED = ("i_amr=1 on a zoned deck refuses the ionosphere "
           "(i_ionosphere>=1)")


def _src():
    return open(src_tree.path("check_inputs.f", B.SRC),
                encoding="utf-8", errors="replace").read()


def _fails(tmp_path, text, name="a.inp"):
    deck = tmp_path / name
    deck.write_text(text)
    fail, _warn = vd.validate(str(deck))
    return fail


def _deck(lmax=0, kif=(64,), iono=1, ind=None, extra=""):
    s = ("i_amr 1\nNx 64\nNy 1\nNz 128\namr_bx 8\namr_bz 8\n"
         "amr_max_level %d\namr_regrid_int 0\ni_dycore 1\n"
         "theta_imp 1.0\ni_ionosphere %d\n"
         % (lmax, iono))
    if ind is not None:
        s += "amr_ind %d\n" % ind
    for m, k in enumerate(kif, 1):
        s += "k_interface%d %d\n" % (m, k)
    return s + extra


def test_the_solver_states_the_two_refusals_and_retires_the_old_one():
    text = _src()
    assert "'ERROR: i_amr=1 on a zoned deck refuses the '," not in text
    assert "i_iono_" + "forest" not in text
    assert "'w_amr_ion unstated: the ion-leaf', newline," not in text
    assert "'requires amr_max_level=0: the ion host on a '," not in text
    assert "'zoned forest is the static', newline," not in text
    assert "'NOTE: on a zoned deck the coupling resolution '," not in text
    assert "'host-resolution solution.', newline" not in text
    assert "if( amr_ind .eq. 4 ) then" in text
    assert "'amr_ind=4: the ion vote and its', newline," not in text
    assert "'NOTE: amr_ind=4 on a zoned deck: a leaf '," in text
    assert "'(sqrt((xP/4)**2 + zP**2) on the', newline," in text


@pytest.mark.parametrize("kif", [(64,), (32, 64, 96)])
@pytest.mark.parametrize("key", ["", "w_amr_ion 4.8\n"])
def test_a_zoned_ion_forest_at_host_depth_is_admitted(tmp_path, kif, key):
    fail = _fails(tmp_path, _deck(0, kif, extra=key))
    assert not [f for f in fail if VOTE in f or RETIRED in f
                or "zoned deck" in f], fail


@pytest.mark.parametrize("iono", [1, 2])
def test_the_plasma_on_refined_zoned_leaves_is_admitted(tmp_path, iono):
    for extra in ("", "w_amr_ion 4.8\n",
                  "amr_regrid_int 8\ni_amr_spinup 0\namr_ind 3\n",
                  "w_amr_ion 4.8\namr_regrid_int 8\n"
                  "i_amr_spinup 0\namr_ind 3\n"):
        fail = _fails(tmp_path, _deck(1, iono=iono, extra=extra))
        assert not [f for f in fail if "zoned deck" in f
                    or LVL_RETIRED in f], fail


def test_no_message_advises_the_weight_on_a_zoned_ion_forest(tmp_path):
    assert not hasattr(vd, "notes_amr_ion_zoned")
    for name, extra in (("k.inp", ""),
                        ("w.inp", "w_amr_ion 4.8\n")):
        deck = tmp_path / name
        deck.write_text(_deck(0, extra=extra))
        fail, warn = vd.validate(str(deck))
        notes = vd.notes_for(vd.parse_deck(str(deck))['present'])
        # the internal-tier note names a STATED w_amr_ion only, as it names
        # every internal key a deck sets
        assert not [n for n in notes if "w_amr_ion" in n
                    and "internal-tier" not in n], notes
        assert bool([n for n in notes if "w_amr_ion" in n]) == (
            "w_amr_ion" in extra), notes
        assert not [f for f in fail + warn if "w_amr_ion" in f], fail


def test_the_band_advisory_prints_only_where_refinement_exists():
    """The NOTE of the refinement band over the ion band (the plasma on
    the leaves) takes amr_max_level >= 1: on a forest at its deck or host
    depth every transfer is a copy and no refinement band exists.  The
    WARNING of the retired base-grid coupling is gone."""
    text = _src()
    assert ("         if( i_ionosphere .ge. 1 .and. z_amr_hi .gt. z_iono_bot\n"
            "     &       .and. amr_max_level .ge. 1\n") in text
    assert "'WARNING: the AMR refinement band [z_amr_lo, '," not in text
    assert "'NOTE: the AMR refinement band [z_amr_lo, '," in text


Y3 = "the 3-D zoned ionosphere needs Ny >= 3 in the topmost zone"


@pytest.mark.parametrize("ny,kif,want", [
    (4, (64,), True),          # 4 // 2 = 2
    (6, (64,), False),         # 6 // 2 = 3
    (8, (32, 64), True),       # 8 // 4 = 2
    (12, (32, 64), False),     # 12 // 4 = 3
    (1, (32, 64), False),      # Ny = 1 is not bound
    (4, (), False),            # no zones
])
def test_the_topmost_zone_y_rule_is_mirrored(tmp_path, ny, kif, want):
    deck = ("Nx 64\nNy %d\nNz 128\ni_ionosphere 1\n" % ny
            + "".join("k_interface%d %d\n" % (m, k)
                      for m, k in enumerate(kif, 1)))
    fail = _fails(tmp_path, deck)
    assert bool([f for f in fail if Y3 in f]) == want, fail
    # the rule is the ionosphere's: a neutral zoned deck is not bound
    fail = _fails(tmp_path, deck.replace("i_ionosphere 1", "i_ionosphere 0"),
                  "n.inp")
    assert not [f for f in fail if Y3 in f], fail
    text = _src()
    assert "Ny .gt. 1 .and. Ny/2**(n_count-1) .lt. 3" in text
    assert "'Ny >= 3 in the topmost zone', newline," in text


@pytest.mark.parametrize("key", ["", "w_amr_ion 4.8\n"])
@pytest.mark.parametrize("lmax", [0, 1])
def test_the_ion_vote_is_admitted_on_a_zoned_deck(tmp_path, key, lmax):
    fail = _fails(tmp_path, _deck(lmax, ind=4,
                                  extra=key + "amr_ion_ahi 1.0e-2\n"))
    assert not [f for f in fail if VOTE in f or "zoned deck" in f], fail


def test_an_unzoned_forest_and_a_neutral_zoned_forest_are_not_bound(
        tmp_path):
    fail = _fails(tmp_path, _deck(2, kif=()), "u.inp")
    assert not [f for f in fail if LVL_RETIRED in f or VOTE in f], fail
    fail = _fails(tmp_path, _deck(1, iono=0), "z.inp")
    assert not [f for f in fail if LVL_RETIRED in f], fail


def test_the_solver_admits_subcycling_under_the_leaf_plasma():
    text = _src()
    assert "'i_amr_subcycle=1: neutral level '," not in text
    assert "c   *** subcycling is admitted: the ion macro step is the coarse step" in text


@pytest.mark.parametrize("kif", [(64,), ()])
def test_subcycling_under_the_leaf_plasma_is_admitted(tmp_path, kif):
    fail = _fails(tmp_path, _deck(0, kif, extra="w_amr_ion 4.8\n"
                                  "i_amr_subcycle 1\n"))
    assert not [f for f in fail if "zoned deck" in f
                or "i_amr_subcycle" in f], fail


# Issue #558 item 3: a non-periodic neutral x with the periodic ion x on a
# zoned ion forest.  The deck check's answer is a refusal: with the
# ionosphere the neutral x closure is periodic on every class, or open
# characteristic on the unzoned plain-Cartesian class alone, where it
# requires the open ion x (which the forest refuses under the ionosphere).
OPENX = ("open neutral x laterals (iubc_x1/x2 = 8) with i_ionosphere >= 1 "
         "are certified for the unzoned plain-Cartesian class only")
OPENX_ION = ("open neutral x laterals (iubc_x1/x2 = 8) require the open ion "
             "x transport closure")
PERX = "i_ionosphere admits periodic neutral x BCs (iubc_x1/x2 = 5)"


@pytest.mark.parametrize("key", ["", "w_amr_ion 4.8\n"])
def test_a_non_periodic_neutral_x_is_refused_on_a_zoned_ion_forest(tmp_path,
                                                                   key):
    fail = _fails(tmp_path, _deck(0, extra=key + "iubc_x1 8\niubc_x2 8\n"
                                  "itbc_x1 8\nitbc_x2 8\n"))
    assert [f for f in fail if OPENX in f], fail
    assert [f for f in fail if OPENX_ION in f], fail
    fail = _fails(tmp_path, _deck(0, extra=key + "iubc_x1 0\niubc_x2 0\n"
                                  "itbc_x1 0\nitbc_x2 0\n"), "z.inp")
    assert [f for f in fail if PERX in f], fail
    text = _src()
    assert "'(iubc_x1/x2 = 8) with i_ionosphere >= 1 are'," in text
    assert "'ERROR: i_ionosphere admits periodic NEUTRAL x '," in text


# The zone y rule of the zoned forest at Ny > 1 (issue #640): a zone
# interface is a (2,2,1) step there, x and y halved as on the zone engine, and
# the y block rule binds the coarsest zone's plane count nyz = Ny // 2**n: a
# multiple of n_pencil_y with at least two planes per y block, and at least
# three at one block.  The retired refusal of Ny > 1 on a zoned forest is gone.
ZY = "i_amr=1 on a zoned deck at Ny>1: the coarsest zone's y count"
ZY_RETIRED = "i_amr=1 on a zoned deck (k_interface) requires Ny=1"


def _zdeck(ny, kif, npy, amr=1):
    return ("i_amr %d\nNx 64\nNy %d\nNz 128\nn_pencil_y %d\n"
            "amr_bx 8\namr_bz 8\niubc_y1 5\niubc_y2 5\n" % (amr, ny, npy)
            + "".join("k_interface%d %d\n" % (m, k)
                      for m, k in enumerate(kif, 1)))


def test_the_solver_states_the_zone_y_rule_and_retires_the_ny_one_rule():
    text = _src()
    assert "'requires Ny=1: zones coarsen y', newline," not in text
    assert "'three-dimensional zoned forest is '," not in text
    assert ("            nyz_amr = Ny/2**nif_amr\n"
            "            if( Ny .gt. 1 .and. n_pencil_y .ge. 1 .and.\n"
            "     &          ( mod( nyz_amr, n_pencil_y ) .ne. 0 .or.\n"
            "     &            nyz_amr .lt. max( 3, 2*n_pencil_y ) ) ) then\n"
            "               print *, 'ERROR: i_amr=1 on a zoned deck at "
            "Ny>1: ',\n"
            "     &                  'the coarsest zone''s y count', "
            "newline,\n") in text
    rows = [r for r in B.CROSS_FIELD
            if r.get("message", "").startswith(ZY[:40])]
    assert len(rows) == 1, rows
    assert "Ny > 1 and n_pencil_y >= 1" in rows[0]["when"]
    assert not [r for r in B.CROSS_FIELD
                if r.get("message", "").startswith(ZY_RETIRED)]


@pytest.mark.parametrize("ny,kif,npy,want", [
    (24, (32,), 1, False),       # nyz 12 at one block
    (24, (32,), 2, False),       # nyz 12, six planes per block
    (24, (32,), 6, False),       # nyz 12, two planes per block
    (24, (32, 64), 3, False),    # nyz 6, two planes per block
    (24, (32, 64), 4, True),     # nyz 6 is not a multiple of 4
    (24, (32, 64), 6, True),     # nyz 6, one plane per block
    (12, (32, 64), 1, False),    # nyz 3 at one block
    (8, (32, 64), 1, True),      # nyz 2 at one block
    (16, (32, 64), 2, False),    # nyz 4, two planes per block
    (4, (64,), 1, True),         # nyz 2 at one block
    (4, (64,), 2, True),         # nyz 2, one plane per block
])
def test_the_zone_y_rule_is_mirrored(tmp_path, ny, kif, npy, want):
    fail = _fails(tmp_path, _zdeck(ny, kif, npy))
    hits = [f for f in fail if ZY in f]
    assert bool(hits) == want, fail
    assert not [f for f in fail if ZY_RETIRED in f], fail


@pytest.mark.parametrize("ny,kif,npy,amr", [
    (1, (64,), 1, 1),            # Ny = 1: the x-z zoned forest
    (24, (), 2, 1),              # no zones: the y block rule alone
    (8, (32, 64), 1, 0),         # the zone engine keeps its own rules
])
def test_the_zone_y_rule_binds_the_zoned_forest_at_ny_above_one(
        tmp_path, ny, kif, npy, amr):
    fail = _fails(tmp_path, _zdeck(ny, kif, npy, amr), "o.inp")
    assert not [f for f in fail if ZY in f or ZY_RETIRED in f], fail
