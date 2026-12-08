"""The lateral boundary classes the implicit Krylov diffusion solve admits
(issue #326), as the CURRENT solver defines them.

Expectation column = measured solver behaviour (check_inputs.f, the
i_dycore=1 block; imex_krylov_diffusion.f imex_krylov_alloc mirrors it as
the runtime guard):

  * ONE rule covers every grid class -- plain-Cartesian, terrain and the other
    full-background classes, zoned, and the forest.  It replaced three
    periodic-only refusals (the full-background one, the zoned x and zoned-y
    ones, and the AMR restatement), so no schema rule may still require fully
    periodic laterals for the solve.
  * The admitted codes are the increment-image classes the krylov_verify rungs
    certify: velocity 0, 5 and 8, temperature 0, 1, 5 and 8.  The
    extrapolation code 6 stays outside the set (its image 2u1-u2 breaks the
    exact self-adjointness of the increment operator), and temperature 4 is
    outside it as unreachable (the pairing rules force iubc=4 beside it, and 4
    is outside the velocity set).
  * The rule NARROWS the plain-Cartesian single-zone class, which previously
    carried no lateral restriction for the solve; such a deck now takes the
    explicit core, or a krylov_verify run under the verify-only override
    kry_lat_verify.
  * The rule is gated on the solve itself (i_dycore == 1),
    so an explicit-core deck carries no lateral restriction from it.
"""
import schema_io


def _cross_field():
    return schema_io.load_schema()["cross_field_constraints"]


def _lateral_rows():
    return [r for r in _cross_field()
            if r.get("when") == "i_dycore == 1"
            and "iubc_x1" in r.get("assert", "")]


def test_one_lateral_rule_gated_on_the_krylov_solve():
    rows = _lateral_rows()
    assert len(rows) == 1, rows


def test_the_admitted_code_sets():
    a = _lateral_rows()[0]["assert"]
    for face in ("x1", "x2", "y1", "y2"):
        assert "iubc_%s in (0, 5, 8)" % face in a, a
        assert "itbc_%s in (0, 1, 5, 8)" % face in a, a


def test_the_message_names_both_sets_and_the_certifying_rungs():
    m = _lateral_rows()[0]["message"]
    assert "{0, 5, 8}" in m and "{0, 1, 5, 8}" in m, m
    assert "krylov_verify" in m, m


def test_no_rule_requires_fully_periodic_laterals_for_the_solve():
    """The three lifted refusals may not return in any form."""
    stale = [r for r in _cross_field()
             if "i_dycore" in (r.get("when", "") + r.get("assert", ""))
             and "iubc_x1 == 5" in r.get("assert", "")]
    assert not stale, stale
