"""gen_batch.sh: the launch is a manifest decision, distinct from the allocation
(issue #350), and the rank count is checked against the DECK.

Before this, the slurm/moab/pbs arms of gen_batch.sh launched exactly
nodes*ntasks_per_node ranks and REFUSED any manifest whose `resources.ranks`
said otherwise, so the production recipe of the ALO2D/NZ2D paired suites -- 96
core-bound ranks on an exclusive 192-core node -- was not expressible and the
sixteen batch scripts were maintained by hand. The tests below pin the emitted
launch line and the directive block as a CLI contract, which is how
submit_chain.sh and an operator consume the tool:

  * the moab arm reproduces the load-bearing lines of the hand-written
    production script byte for byte from manifest keys alone;
  * a rank count the solver STOPS on, and one that exceeds the allocation, are
    refused naming the reason, while a rank count that merely splits UNEVENLY
    warns -- a `# WARNING:` comment in the script, which is still written,
    because the solver distributes the remainder one plane per rank;
  * a zoned deck (or i_pencil_ion 1) is accepted with the informational note,
    because the solver's own split -- the exact ion-band partitioner at
    i_pencil_ion 1, the per-zone greedy split at i_pencil_ion 0 on a zoned
    deck, never an Nz divisibility rule -- places the z pencils there, and
    fewer ranks than zones are refused (check_inputs.f, num_procs >= zones);
  * a fault in the checker itself never blocks generation;
  * with none of the new keys present the output is the HISTORICAL script,
    line for line (the golden text below was captured from the unmodified
    script), so submit_chain.sh users see no change, apart from the MPI check
    an mpirun or mpiexec launch carries after the gate (#1120);
  * that check (mpi_check.sh, the one preflight.sh runs) is emitted before the
    launch on the word the launch line starts with, and not for srun.

The decomposition rule itself lives in stages/run/scripts/launch_check.py and is
unit-tested here through its `check()` entry, including select_pencils(), the
model of the solver's own factorization choice (set_pencil_dims.f's ghost
metric): the pair the solver SELECTS is what the module judges, because that
metric penalizes an uneven split without excluding it.

Self-contained: every manifest and deck is written under tmp_path; nothing in the
tree is modified and no fixture data is committed.

Run from the repository root:
    python3 -m pytest skill/stages/run/tests/test_gen_batch.py -q
"""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
RUN_SCRIPTS = os.path.join(SKILL, "stages", "run", "scripts")
GEN = os.path.join(RUN_SCRIPTS, "gen_batch.sh")
GATE = os.path.join(RUN_SCRIPTS, "spec_gate.sh")
MPICHECK = os.path.join(RUN_SCRIPTS, "mpi_check.sh")
MPICHECK_COMMENT = ("# MPI: refuse a launcher of another MPI than the one ./warmx "
                    "links (mpi_check.sh).")

pytestmark = pytest.mark.skipif(not os.path.isfile(GEN),
                                reason="gen_batch.sh is absent")

sys.path.insert(0, RUN_SCRIPTS)

# The MPI environment block of the production scripts in their form (the
# prefixes are placeholders: the tool copies the manifest's prologue verbatim).
PROLOGUE = [
    "OMPI=/opt/site/openmpi-5.0.2",
    "GCCRT=/opt/site/gcc-13.2.0/lib64",
    "export PATH=$OMPI/bin:$PATH",
    "export LD_LIBRARY_PATH=$OMPI/lib:$GCCRT",
]

# The production deck class of the suites: zoned (three interfaces) with the
# ion-band cost-model partitioner armed (i_pencil_ion 1 arms it on an
# ionosphere deck only).
ZONED_DECK = """Nx               1544
Ny               1
Nz               432
k_interface1     286
k_interface2     375
k_interface3     403
i_ionosphere     1
i_pencil_ion     1
"""

# An unzoned 2-D deck at the historical layout: the z slab, where the rank count
# must divide Nz.
SLAB_DECK = """Nx               1544
Ny               1
Nz               432
"""

# The HISTORICAL single-mode output, captured from gen_batch.sh before the launch
# keys were honoured, for a 2 x 48 allocation at walltime 04:00:00 on partition
# `normal`, with the MPI check an mpirun launch has carried since #1120.
# {GATE} and {MPICHECK} are the absolute paths of spec_gate.sh and mpi_check.sh
# the tool bakes in.
GOLDEN_SINGLE = {
    "slurm": """#!/bin/bash
#SBATCH --job-name=warmx
#SBATCH --partition=normal
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=48
#SBATCH --time=04:00:00
#SBATCH --output=warmx-%j.out

ulimit -s unlimited 2>/dev/null || true
echo "stack limit (ulimit -s, KiB): soft $(ulimit -s), hard $(ulimit -Hs)"
cd $SLURM_SUBMIT_DIR

# GATE: refuse to launch without a CONFIRMED, audit-clean case-spec.json
# (the intake CONFIRM gate, enforced in code). See warmx/SKILL.md.
bash "{GATE}" "$PWD" || exit 1

srun ./warmx > run.log 2>&1
""",
    "moab": """#!/bin/bash
#PBS -S /bin/bash
#PBS -N warmx
#PBS -q normal
#PBS -l nodes=2:ppn=48
#PBS -l walltime=04:00:00
#PBS -j oe

ulimit -s unlimited 2>/dev/null || true
echo "stack limit (ulimit -s, KiB): soft $(ulimit -s), hard $(ulimit -Hs)"
cd $PBS_O_WORKDIR

# GATE: refuse to launch without a CONFIRMED, audit-clean case-spec.json
# (the intake CONFIRM gate, enforced in code). See warmx/SKILL.md.
bash "{GATE}" "$PWD" || exit 1
# MPI: refuse a launcher of another MPI than the one ./warmx links (mpi_check.sh).
bash "{MPICHECK}" mpirun || exit 1

mpirun -np $PBS_NP ./warmx > run.log 2>&1
""",
    "lsf": """#!/bin/bash
#BSUB -J warmx
#BSUB -q normal
#BSUB -n 96
#BSUB -R "span[ptile=48]"
#BSUB -W 04:00
#BSUB -o warmx.%J.out
#BSUB -e warmx.%J.err

ulimit -s unlimited 2>/dev/null || true
echo "stack limit (ulimit -s, KiB): soft $(ulimit -s), hard $(ulimit -Hs)"
cd $LS_SUBCWD

# GATE: refuse to launch without a CONFIRMED, audit-clean case-spec.json
# (the intake CONFIRM gate, enforced in code). See warmx/SKILL.md.
bash "{GATE}" "$PWD" || exit 1
# MPI: refuse a launcher of another MPI than the one ./warmx links (mpi_check.sh).
bash "{MPICHECK}" mpirun || exit 1

mpirun ./warmx > run.log 2>&1
""",
}

# The line after the attempt to raise the stack limit: the limits the job holds,
# written to the job's log (a PBS job's hard limit refuses the attempt).
STACK_RECORD = 'echo "stack limit (ulimit -s, KiB): soft $(ulimit -s), hard $(ulimit -Hs)"'

# The historical launch line of the seg mode, per dialect.
GOLDEN_SEG_LAUNCH = {"slurm": 'srun ./warmx > "$LEGLOG" 2>&1',
                     "moab": 'mpirun -np $PBS_NP ./warmx > "$LEGLOG" 2>&1',
                     "pbs": 'mpirun -np $PBS_NP ./warmx > "$LEGLOG" 2>&1',
                     "lsf": 'mpirun ./warmx > "$LEGLOG" 2>&1'}


def write_manifest(d, **over):
    """A minimal valid manifest in directory `d`; `over` is applied as dotted
    keys (resources.ranks=96, job_name='X', ...)."""
    m = {"schema_version": 1, "scheduler": "moab", "account": None,
         "partition": "longq", "run_dir": str(d),
         "inputs": {"warmx_inp": "warmx.inp"},
         "outputs": {"stdout": "run.log"},
         "resources": {"nodes": 1, "ntasks_per_node": 192, "ranks": None,
                       "per_segment_walltime": "18:00:00"},
         "chain": {"segment_index": 1, "max_segments": 1}}
    for k, v in over.items():
        cur = m
        parts = k.split(".")
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = v
    path = os.path.join(str(d), "run.manifest.json")
    with open(path, "w") as fh:
        json.dump(m, fh, indent=2)
    return path


def gen(mani, mode="single"):
    """Run gen_batch.sh to stdout. Returns (rc, text)."""
    p = subprocess.run(["bash", GEN, str(mani), mode, "-o", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout


def comment_text(text):
    """The launch commentary as one line, the wrap undone, so a citation split
    across two comment lines is still one token."""
    return " ".join(l[4:] for l in text.splitlines() if l.startswith("#   "))


def load_bearing(text):
    """The emitted lines that carry behaviour: everything but the launch
    commentary (the '# Launch:' line and its wrapped continuation)."""
    return [l for l in text.splitlines()
            if not (l.startswith("# Launch:") or l.startswith("#   "))]


# ==========================================================================
# 1. the production script, reproduced from manifest keys
# ==========================================================================

def test_production_script_reproduced(tmp_path):
    """The moab arm reproduces the load-bearing lines of the hand-written
    batch_single.sh of the NZ2D W2_20250613 TwoWay/DiffusionIMEX production
    run from manifest keys.

    The deck is the production one (zoned, i_pencil_ion 1), so the emitted note
    names the exact partitioner rather than a divisibility rule -- 96 is in fact
    NOT a divisor of Nz = 432, which is why the hand-written comment's claim
    "96 divides Nz = 432" was wrong and the check belongs in the tool.
    """
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    mani = write_manifest(tmp_path, job_name="W2_TwWay_DI", prologue=PROLOGUE,
                          **{"resources.ranks": 96,
                             "resources.launcher": "$OMPI/bin/mpirun",
                             "resources.launch_flags":
                                 "--map-by core --bind-to core"})
    rc, out = gen(mani)
    assert rc == 0, out
    assert load_bearing(out) == [
        "#!/bin/bash",
        "#PBS -S /bin/bash",
        "#PBS -N W2_TwWay_DI",
        "#PBS -q longq",
        "#PBS -l nodes=1:ppn=192",
        "#PBS -l walltime=18:00:00",
        "#PBS -j oe",
        "",
    ] + PROLOGUE + [
        "ulimit -s unlimited 2>/dev/null || true",
        STACK_RECORD,
        "cd $PBS_O_WORKDIR",
        "",
        "# GATE: refuse to launch without a CONFIRMED, audit-clean case-spec.json",
        "# (the intake CONFIRM gate, enforced in code). See warmx/SKILL.md.",
        'bash "%s" "$PWD" || exit 1' % GATE,
        MPICHECK_COMMENT,
        'bash "%s" $OMPI/bin/mpirun || exit 1' % MPICHECK,
        "",
        "$OMPI/bin/mpirun -np 96 --map-by core --bind-to core ./warmx "
        "> run.log 2>&1",
    ]


def test_launch_comment_states_both_counts(tmp_path):
    """The launch comment names the launched count AND the allocation."""
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    mani = write_manifest(tmp_path, **{"resources.ranks": 96})
    rc, out = gen(mani)
    assert rc == 0, out
    assert "# Launch: 96 MPI ranks on the 1 x 192 allocation" in out


# ==========================================================================
# 2-3. refusals
# ==========================================================================

def test_ranks_not_dividing_nz_warns(tmp_path):
    """100 ranks on an unzoned Nz = 432 deck: the z slab splits unevenly, which
    range() in set_proc_ranges.f distributes one plane per rank -- a performance
    property, not a stop, so the script is written with a WARNING comment."""
    (tmp_path / "warmx.inp").write_text(SLAB_DECK)
    mani = write_manifest(tmp_path, **{"resources.ranks": 100})
    rc, out = gen(mani)
    assert rc == 0, out
    assert "# WARNING: 100 launched ranks do not divide Nz=432" in out
    assert "load-imbalance" in out
    assert "divisors of Nz:" in out
    # the script itself is complete: the launch line is still emitted
    assert "mpirun -np 100 ./warmx > run.log 2>&1" in out.splitlines()
    # and the warning is also reported on stderr (gen() merges the streams)
    assert "gen_batch.sh: WARNING - 100 launched ranks" in out


def test_ranks_above_nz_refused(tmp_path):
    """100 ranks on an unzoned Nz = 96 deck: set_range.f stops the run (nzp < 1),
    so this one IS a refusal."""
    (tmp_path / "warmx.inp").write_text("Nx 64\nNy 1\nNz 96\n")
    mani = write_manifest(tmp_path, **{"resources.ranks": 100})
    rc, out = gen(mani)
    assert rc == 2, out
    assert "exceed Nz=96" in out
    assert "set_range.f stops the run" in out


def test_pinned_ion_floor_refused(tmp_path):
    """A pinned one-row-per-rank y layout under the ionosphere: check_inputs.f
    refuses it on every rank at startup, so gen_batch.sh refuses before the
    allocation is charged."""
    (tmp_path / "warmx.inp").write_text(
        "Nx 256\nNy 8\nNz 96\ni_decomp 2\nn_pencil_y 8\n"
        "i_ionosphere 1\n")
    mani = write_manifest(tmp_path, **{"resources.ranks": 96})
    rc, out = gen(mani)
    assert rc == 2, out
    assert "Ny >= 2*n_pencil_y" in out


def test_ranks_above_allocation_refused(tmp_path):
    """200 ranks on a 1 x 192 allocation: refused before the deck is read."""
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    mani = write_manifest(tmp_path, **{"resources.ranks": 200})
    rc, out = gen(mani)
    assert rc == 2, out
    assert "exceeds the allocation" in out
    assert "192" in out


def test_ranks_not_an_integer_refused(tmp_path):
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    for bad in ("0", "-4", "ninety-six"):
        mani = write_manifest(tmp_path, **{"resources.ranks": bad})
        rc, out = gen(mani)
        assert rc == 2, (bad, out)
        assert "resources.ranks" in out


# ==========================================================================
# 4. the zoned / cost-model class carries the informational note, not a rule
# ==========================================================================

def test_zoned_deck_informational(tmp_path):
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    mani = write_manifest(tmp_path, **{"resources.ranks": 96})
    rc, out = gen(mani)
    assert rc == 0, out
    said = comment_text(out)
    assert "set_pencil_dims.f set_pencil_dims()" in said
    assert "no Nz divisibility rule applies" in said
    assert "check_decomp.py zones" in said
    # the same count only WARNS once the deck is NOT zoned (96 does not divide
    # Nz = 432, but the solver runs the uneven slab)
    (tmp_path / "warmx.inp").write_text(SLAB_DECK)
    rc, out = gen(mani)
    assert rc == 0, out
    assert "# WARNING: 96 launched ranks do not divide Nz=432" in out


def test_zoned_deck_names_the_split_of_its_regime(tmp_path):
    """The note names the split set_pencil_dims.f takes: the exact ion-band
    partitioner at i_pencil_ion 1 on an ionosphere deck, the per-zone greedy
    split on a zoned deck at i_pencil_ion 0 (and on a neutral deck, where
    i_pencil_ion 1 does not arm the partitioner)."""
    import launch_check
    d = _deck(tmp_path, ZONED_DECK)
    lines, bad = launch_check.check(d, 72)
    said = " ".join(l[4:] for l in lines)
    assert bad is None, bad
    assert "exact ion-band partitioner" in said and "greedy" not in said
    for text in (ZONED_DECK.replace("i_pencil_ion     1", "i_pencil_ion     0"),
                 ZONED_DECK.replace("i_ionosphere     1\n", "")):
        lines, bad = launch_check.check(_deck(tmp_path, text), 72)
        said = " ".join(l[4:] for l in lines)
        assert bad is None, bad
        assert "per-zone greedy split" in said, said
        assert "partitioner" not in said, said
        assert "i_pencil_ion 0" in said, said


@pytest.mark.parametrize("ion", [0, 1])
def test_fewer_ranks_than_zones_refused(tmp_path, ion):
    """check_inputs.f refuses a zoned deck with fewer ranks than zones
    (num_procs >= zones, ierr 9) in either split regime; one rank per zone
    is admitted where the split places it (the exact partitioner places
    four ranks on this deck only above its default f_pencil_ncap, see
    test_zoned_partitioner_refuses_what_the_solver_refuses)."""
    import launch_check
    d = _deck(tmp_path, ZONED_DECK.replace("i_pencil_ion     1",
                                           "i_pencil_ion     %d" % ion)
              + "f_pencil_ncap    8.0\n")
    _, bad = launch_check.check(d, 3)
    assert bad and bad.status == launch_check.REFUSE, bad
    assert "4 zones" in bad.text and "num_procs >= zones" in bad.text
    _, bad = launch_check.check(d, 4)
    assert bad is None, bad
    # the zoned forest at Ny > 1 is refused by the same rule first
    zf = _deck(tmp_path, "Nx 64\nNy 16\nNz 40\ni_amr 1\nk_interface1 20\n"
                         "k_interface2 30\n", name="zf.inp")
    _, bad = launch_check.check(zf, 2)
    assert bad and bad.status == launch_check.REFUSE
    assert "num_procs >= zones" in bad.text
    # through gen_batch.sh the refusal blocks the script
    mani = write_manifest(tmp_path, **{"resources.ranks": 3})
    rc, out = gen(mani)
    assert rc != 0 and "num_procs >= zones" in out, out


def test_zoned_slab_at_ny1_above_nz_refused(tmp_path):
    """At Ny = 1 the zoned factorization is n_pencil_y = 1 alone and
    set_pencil_dims.f's per-zone greedy split gives each zone at most one z
    pencil per level (n_pzs(n) < n_limit), so it places at most Nz ranks:
    one more finds no layout and set_range.f stops the run.  Nz ranks are
    admitted; the forest at Ny = 1 takes the same split; the exact ion-band
    partitioner at i_pencil_ion 1 refuses the count by its own rule; at
    Ny > 1 the greedy split refuses it when no factorization places it."""
    import launch_check
    deck = ("Nx 64\nNy 1\nNz 12\nk_interface1 4\nk_interface2 8\n"
            "i_ionosphere 1\ni_pencil_ion 0\n")
    d = _deck(tmp_path, deck)
    _, bad = launch_check.check(d, 13)
    assert bad and bad.status == launch_check.REFUSE, bad
    assert "exceed Nz=12" in bad.text and "greedy" in bad.text, bad.text
    _, bad = launch_check.check(d, 12)
    assert bad is None, bad
    _, bad = launch_check.check(_deck(tmp_path, deck + "i_amr 1\n",
                                      name="f.inp"), 13)
    assert bad and bad.status == launch_check.REFUSE, bad
    _, bad = launch_check.check(_deck(tmp_path, deck.replace(
        "i_pencil_ion 0", "i_pencil_ion 1"), name="c.inp"), 13)
    assert bad and bad.status == launch_check.REFUSE, bad
    assert "greedy" not in bad.text and "cannot place 13 ranks" in bad.text
    # Ny > 1: 13 ranks factor as 1 x 13 (13 z pencils on 12 levels) or
    # 13 x 1 (13 not dividing the zones' y counts 8, 4, 2): no layout
    _, bad = launch_check.check(_deck(tmp_path, deck.replace("Ny 1", "Ny 8"),
                                      name="y.inp"), 13)
    assert bad and bad.status == launch_check.REFUSE, bad
    assert "greedy" in bad.text and "Ny/2**(n-1)" in bad.text, bad.text
    # through gen_batch.sh the refusal blocks the script
    (tmp_path / "warmx.inp").write_text(deck)
    mani = write_manifest(tmp_path, **{"resources.ranks": 13,
                                       "resources.ntasks_per_node": 16})
    rc, out = gen(mani)
    assert rc != 0 and "exceed Nz=12" in out, out


# --------------------------------------------------------------------------
# the zoned and partitioned placements, judged by the grid stage's mirror
# --------------------------------------------------------------------------
W3_1536_ZONED = """Nx               1536
Ny               1
Nz               432
i_grid           2
k_interface1     288
k_interface2     376
k_interface3     400
i_ionosphere     1
i_pencil_ion     1
i_decomp         2
z_iono_bot       80000.0
"""


def _lc_main(tmp_path, text, ranks, name="warmx.inp"):
    _deck(tmp_path, text, name=name)
    p = subprocess.run([sys.executable, os.path.join(RUN_SCRIPTS,
                                                     "launch_check.py"),
                        str(tmp_path), name, str(ranks)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout


def test_zoned_partitioner_refuses_what_the_solver_refuses(tmp_path):
    """The W3-1536 zoned deck at i_pencil_ion 1: the solver stops at 4 ranks
    ('the ion-band cost model cannot place 4 ranks on this deck'; a 288-level
    zone 1 on one pencil exceeds f_pencil_ncap 2.5 times the balanced cell
    count) and runs 5, 6, 8 and 12 (measured on program 63053689, issue
    #896); the gates read the verdict by the exit status (3 refuses, 0
    admits) and the reason line."""
    import launch_check as lc
    rc, out = _lc_main(tmp_path, W3_1536_ZONED, 4)
    assert rc == lc.REFUSE == 3, out
    assert "cannot place 4 ranks on this deck" in out
    assert "f_pencil_ncap=2.5" in out and "n_pencil_zmin=2" in out
    for n in (5, 6, 8, 12, 96):
        rc, out = _lc_main(tmp_path, W3_1536_ZONED, n)
        assert rc == 0, (n, out)
        said = " ".join(l[4:] for l in out.splitlines())
        assert "places the 1 x %d pencil grid (y x z)" % n in said, said
        assert "NOT DECIDED" not in said and "greedy" not in said
    rc, out = _lc_main(tmp_path, W3_1536_ZONED, 3)
    assert rc == 3 and "num_procs >= zones" in out, out
    # the stated bound moves the verdict as it moves the solver's
    rc, out = _lc_main(tmp_path, W3_1536_ZONED + "f_pencil_ncap 4.0\n", 4)
    assert rc == 0, out
    # the forest on the same zoned deck takes the same zoned placement
    rc, out = _lc_main(tmp_path, W3_1536_ZONED + "i_amr 1\n", 4, "f.inp")
    assert rc == 3 and "cannot place 4 ranks" in out, out
    rc, out = _lc_main(tmp_path, W3_1536_ZONED + "i_amr 1\n", 5, "f.inp")
    assert rc == 0, out


def test_zoned_partitioner_names_what_it_does_not_decide(tmp_path):
    """A verdict whose input the deck does not hold is NOT DECIDED, never
    stated as admissible: a zoned deck at i_pencil_ion 1 without Nx (the
    per-zone plane counts Nx/2**(n-1)) and a bound that does not parse; the
    status stays 0 (the module's could-not-check contract)."""
    import launch_check as lc
    v = lc.values_of({"Ny": 1, "Nz": 432, "k_interface1": 288,
                      "k_interface2": 376, "k_interface3": 400,
                      "i_ionosphere": 1, "i_pencil_ion": 1})
    lines, bad = lc.check_values(v, 4, "the spec")
    said = " ".join(l[4:] for l in lines)
    assert bad is None
    assert said.startswith("NOT DECIDED:") and "no positive integer Nx" in said
    assert "not decided" in said and "places the" not in said
    rc, out = _lc_main(tmp_path, W3_1536_ZONED.replace(
        "Nz               432", "Nz               432\nf_pencil_ncap    x"), 4)
    assert rc == 0 and "NOT DECIDED" in out and "f_pencil_ncap" in out, out
    # the greedy split needs no Nx: decided without it
    v["i_pencil_ion"] = "0"
    lines, bad = lc.check_values(v, 96, "the spec")
    said = " ".join(l[4:] for l in lines)
    assert bad is None and "NOT DECIDED" not in said
    assert "per-zone greedy split places the 1 x 96 pencil grid" in said


def test_zoned_y_pencils_judged_per_factorization(tmp_path):
    """At Ny > 1 the zoned branch tries every factorization whose
    n_pencil_y divides each zone's y count: the note lists the accepted
    ones and states the selection among them as not decided; a stated
    count that leaves fewer z pencils than zones is refused; at
    i_pencil_ion 1 a factorization the partitioner places no layout for
    is not accepted."""
    import launch_check as lc
    deck = ("Nx 64\nNy 16\nNz 12\nk_interface1 4\nk_interface2 8\n"
            "i_ionosphere 1\ni_pencil_ion 0\n")
    # the zones' y counts are 16, 8 and 4: n_pencil_y 1, 2 or 4 (not 3, 6
    # or 12)
    lines, bad = lc.check(_deck(tmp_path, deck), 12)
    said = " ".join(l[4:] for l in lines)
    assert bad is None, bad
    assert "pencil grids (y x z) 1 x 12, 2 x 6, 4 x 3" in said, said
    assert "not decided here" in said
    _, bad = lc.check(_deck(tmp_path, deck + "n_pencil_y 2\n", "p.inp"), 4)
    assert bad and bad.status == lc.REFUSE, bad
    assert "fewer than 3 z pencils" in bad.text
    lines, bad = lc.check(_deck(tmp_path, deck + "n_pencil_y 2\n", "q.inp"),
                          12)
    said = " ".join(l[4:] for l in lines)
    assert bad is None and "the 2 x 6 pencil grid" in said, said
    _, bad = lc.check(_deck(tmp_path, deck + "n_pencil_y 2\n"
                            "n_pencil_z 5\n", "r.inp"), 12)
    assert bad and bad.status == lc.REFUSE and "multiply to 10" in bad.text
    # i_pencil_ion 1: 12 levels at n_pencil_zmin 2 hold at most 6 pencils of
    # 2 levels (zones of 4, 4 and 4 levels: 2 each), so 1 x 12 is not placed
    lines, bad = lc.check(_deck(tmp_path, deck.replace("i_pencil_ion 0",
                                                       "i_pencil_ion 1"),
                                "s.inp"), 12)
    said = " ".join(l[4:] for l in lines)
    assert bad is None and "2 x 6, 4 x 3" in said and "1 x 12" not in said


def test_unzoned_partitioner_judges_the_selected_pencils(tmp_path):
    """On an unzoned deck at i_pencil_ion 1 the exact partition cuts the z
    pencils of the factorization the slab, a pinned pair or the ghost metric
    gives (set_pencil_dims.f): a pinned 2 x 24 grid on Nz 40 asks 24
    pencils of n_pencil_zmin 2 levels (48 > 40) and the solver stops; the
    pinned rules before it (the ion y-row floor) still apply."""
    import launch_check as lc
    deck = ("Nx 64\nNy 32\nNz 40\ni_ionosphere 1\ni_pencil_ion 1\n"
            "n_pencil_y 2\n")
    _, bad = lc.check(_deck(tmp_path, deck), 48)
    assert bad and bad.status == lc.REFUSE, bad
    assert "cannot place 48 ranks" in bad.text and "24 z pencils" in bad.text
    lines, bad = lc.check(_deck(tmp_path, deck, "b.inp"), 40)
    said = " ".join(l[4:] for l in lines)
    assert bad is None and "exact ion-band partitioner places" in said
    _, bad = lc.check(_deck(tmp_path, deck.replace("Ny 32", "Ny 3"),
                            "c.inp"), 8)
    assert bad and bad.status == lc.REFUSE and "Ny >= 2*n_pencil_y" in bad.text
    # the patch forest's y blocks: 2 blocks of 24 z-slab ranks, same bound
    _, bad = lc.check(_deck(tmp_path, deck + "i_amr 1\n", "f.inp"), 48)
    assert bad and bad.status == lc.REFUSE and "cannot place" in bad.text


def test_partition_bounds_outside_check_inputs_ranges_refused(tmp_path):
    """check_inputs.f range-checks f_pencil_ncap and n_pencil_zmin on every
    deck ([1, 8] each) and stops the run at startup, so a stated value
    outside the range is refused at any rank count, never judged as a
    placement (n_pencil_zmin 0 divided the mirror's level count by zero)."""
    unz = "Nx 64\nNy 1\nNz 40\ni_ionosphere 1\ni_pencil_ion 1\n"
    for text, n in ((W3_1536_ZONED + "n_pencil_zmin 0\n", 12),
                    (unz + "n_pencil_zmin 0\n", 8),
                    (W3_1536_ZONED + "n_pencil_zmin 9\n", 8),
                    (W3_1536_ZONED + "f_pencil_ncap 9\n", 4),
                    (W3_1536_ZONED.replace("i_pencil_ion     1",
                                           "i_pencil_ion     0")
                     + "f_pencil_ncap 0.5\n", 12)):
        rc, out = _lc_main(tmp_path, text, n)
        assert rc == 3, (text[-24:], n, out)
        assert "outside [1, 8]" in out and "check_inputs.f" in out, out
    # the range's own ends are judged as placements
    rc, out = _lc_main(tmp_path, W3_1536_ZONED + "f_pencil_ncap 8\n", 4)
    assert rc == 0, out


def test_partition_uneven_y_split_warned(tmp_path):
    """At i_pencil_ion 1 on an unzoned deck the partition places the z
    pencils, and a y split that does not divide Ny still warns: the pinned
    n_pencil_y 4 on Ny 10, and the 4 x 4 grid the ghost metric selects on
    Ny 30 and Nz 30 at 16 ranks."""
    import launch_check as lc
    deck = "Nx 64\nNy 10\nNz 40\ni_ionosphere 1\ni_pencil_ion 1\n"
    _, bad = lc.check(_deck(tmp_path, deck + "n_pencil_y 4\n"), 16)
    assert bad and bad.status == lc.WARN, bad
    assert "n_pencil_y=4 does not divide Ny=10" in bad.text
    deck = "Nx 64\nNy 30\nNz 30\ni_ionosphere 1\ni_pencil_ion 1\n"
    _, bad = lc.check(_deck(tmp_path, deck, "s.inp"), 16)
    assert bad and bad.status == lc.WARN, bad
    assert "selects 4 x 4" in bad.text and "Ny=30 unevenly" in bad.text


def test_zoned_slab_under_i_decomp_1_tries_one_factorization(tmp_path):
    """A zoned deck at Ny > 1 under i_decomp 1 (no forest) runs the z slab:
    the zoned branch tries n_pencil_y 1 alone, so 12 ranks on two zones of
    4 levels are refused by the per-zone greedy split (at most 8 pencils),
    where the y split would place 2 x 6; under i_decomp 2 they are placed.
    A pinned count's refusal names the one factorization it fixes."""
    import launch_check as lc
    deck = ("Nx 64\nNy 16\nNz 8\nk_interface1 4\ni_ionosphere 1\n"
            "i_pencil_ion 0\n")
    _, bad = lc.check(_deck(tmp_path, deck + "i_decomp 1\n"), 12)
    assert bad and bad.status == lc.REFUSE, bad
    assert "on the z slab of i_decomp 1" in bad.text, bad.text
    lines, bad = lc.check(_deck(tmp_path, deck + "i_decomp 2\n", "b.inp"),
                          12)
    said = " ".join(l[4:] for l in lines)
    assert bad is None and "2 x 6" in said, (bad, said)
    _, bad = lc.check(_deck(tmp_path, deck + "n_pencil_y 1\n", "c.inp"), 12)
    assert bad and bad.status == lc.REFUSE, bad
    assert "the one factorization the stated pencil count fixes" in bad.text
    assert "over the factorizations" not in bad.text


def test_missing_deck_is_a_note_not_a_refusal(tmp_path):
    """A manifest generated away from its run dir still emits."""
    mani = write_manifest(tmp_path, **{"resources.ranks": 96,
                                       "run_dir": "/nonexistent/run"})
    rc, out = gen(mani)
    assert rc == 0, out
    assert "rank count unchecked" in out


# ==========================================================================
# 5. the dialects
# ==========================================================================

@pytest.mark.parametrize("sched,expect", [
    ("slurm", "srun -n 96 ./warmx > run.log 2>&1"),
    ("moab", "mpirun -np 96 ./warmx > run.log 2>&1"),
    ("pbs", "mpirun -np 96 ./warmx > run.log 2>&1"),
    ("lsf", "mpirun ./warmx > run.log 2>&1"),
])
def test_rank_count_on_every_dialect(tmp_path, sched, expect):
    """resources.ranks reaches the launch line on every dialect; on LSF the
    slot directive carries it (#BSUB -n) and the launch line does not."""
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    mani = write_manifest(tmp_path, scheduler=sched,
                          **{"resources.ranks": 96})
    rc, out = gen(mani)
    assert rc == 0, out
    assert expect in out.splitlines()
    if sched == "lsf":
        assert "#BSUB -n 96" in out


def test_launch_note_is_dialect_aware(tmp_path):
    """On lsf resources.ranks IS the -n slot directive, so the note states a
    slot allocation instead of a smaller launch inside a larger allocation --
    the exclusive-node posture is not expressible on that dialect."""
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    mani = write_manifest(tmp_path, scheduler="lsf",
                          **{"resources.ranks": 96})
    rc, out = gen(mani)
    assert rc == 0, out
    assert ("# Launch: 96 MPI ranks from a 96-slot LSF allocation "
            "(span[ptile=192]); on lsf resources.ranks sizes the -n slot "
            "allocation") in out
    assert "#BSUB -n 96" in out
    # the other dialects keep the allocation wording
    mani = write_manifest(tmp_path, scheduler="pbs",
                          **{"resources.ranks": 96})
    rc, out = gen(mani)
    assert rc == 0, out
    assert "# Launch: 96 MPI ranks on the 1 x 192 allocation" in out


def test_job_name_suffixes(tmp_path):
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    mani = write_manifest(tmp_path, job_name="W2_TwWay_DI",
                          **{"resources.ranks": 96})
    assert "#PBS -N W2_TwWay_DI" in gen(mani, "single")[1]
    assert "#PBS -N W2_TwWay_DI_seg" in gen(mani, "seg")[1]
    assert "#PBS -N W2_TwWay_DI_collect" in gen(mani, "collect")[1]


# ==========================================================================
# 6. with none of the new keys, the historical script
# ==========================================================================

@pytest.mark.parametrize("sched", sorted(GOLDEN_SINGLE))
def test_historical_output_unchanged(tmp_path, sched):
    """No new key and no deck present -> the pre-#350 script, line for line
    (the launch commentary aside, which is the one line that changed)."""
    mani = write_manifest(tmp_path, scheduler=sched, partition="normal",
                          **{"resources.nodes": 2,
                             "resources.ntasks_per_node": 48,
                             "resources.per_segment_walltime": "04:00:00"})
    rc, out = gen(mani)
    assert rc == 0, out
    want = GOLDEN_SINGLE[sched].replace("{GATE}", GATE).replace(
        "{MPICHECK}", MPICHECK)
    assert "\n".join(load_bearing(out)) + "\n" == want


@pytest.mark.parametrize("mode", ["single", "seg"])
@pytest.mark.parametrize("sched", sorted(GOLDEN_SEG_LAUNCH))
def test_stack_limit_recorded_in_the_job_log(tmp_path, sched, mode):
    """Every dialect and mode keeps the attempt to raise the stack limit and
    then writes the limits the job holds to its log: under a hard limit the
    attempt fails silently (a PBS job on the site of record holds 12 288 KiB), so the record
    is what tells a later reading the stack the ranks ran under.  The two
    emitted lines, run under a lowered hard limit, print that limit."""
    mani = write_manifest(tmp_path, scheduler=sched,
                          **{"resources.nodes": 2,
                             "resources.ntasks_per_node": 48})
    rc, out = gen(mani, mode)
    assert rc == 0, out
    lines = out.splitlines()
    i = lines.index("ulimit -s unlimited 2>/dev/null || true")
    assert lines[i + 1] == STACK_RECORD
    p = subprocess.run(["bash", "-c", "ulimit -s 8192; ulimit -Hs 8192; "
                        + lines[i] + "; " + lines[i + 1]],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    assert p.returncode == 0, p.stdout
    assert p.stdout.strip() == "stack limit (ulimit -s, KiB): soft 8192, hard 8192"


@pytest.mark.parametrize("sched", sorted(GOLDEN_SEG_LAUNCH))
def test_historical_seg_launch_unchanged(tmp_path, sched):
    mani = write_manifest(tmp_path, scheduler=sched,
                          **{"resources.nodes": 2,
                             "resources.ntasks_per_node": 48})
    rc, out = gen(mani, "seg")
    assert rc == 0, out
    assert GOLDEN_SEG_LAUNCH[sched] in out.splitlines()
    assert "#PBS -N warmx_seg" in out or "warmx_seg" in out


def test_each_leg_records_its_own_log_before_its_launch(tmp_path):
    """A segment writes its solver output to run.seg<K>.log and records it as the
    manifest's outputs.stdout, the first log the run state reads, after `decide` and
    before the launch: a later segment that HALTs in `decide` launches nothing and
    leaves the record on the leg that ran, so collect reads that leg's log, not the
    newer job file of the halted segment.  The collect job's advisory check reads the
    log the manifest records."""
    mani = write_manifest(tmp_path)
    rc, out = gen(mani, "seg")
    assert rc == 0, out
    lines = out.splitlines()
    rec = 'python3 "$MPY" set "$MANI" outputs.stdout "$LEGLOG" >/dev/null'
    assert 'LEGLOG="run.seg$K.log"' in lines and rec in lines
    decide = lines.index('bash "$CS" decide "$MANI" "$K" "$PREV" || exit 0')
    launch = lines.index(GOLDEN_SEG_LAUNCH["moab"])
    assert decide < lines.index('LEGLOG="run.seg$K.log"') < lines.index(rec) < launch
    rc, out = gen(mani, "collect")
    assert rc == 0, out
    co = [l for l in out.splitlines() if l.startswith("python3 ") and "check_outputs.py" in l]
    assert len(co) == 1 and co[0].endswith(
        '/check-run/scripts/check_outputs.py" "$PWD" --manifest "$MANI" || true'), co


# ==========================================================================
# the MPI check of an mpirun or mpiexec launch (#1120)
# ==========================================================================

def _check_and_launch(out, launch):
    """(index of the MPI check line, index of the launch line) in a script."""
    lines = out.splitlines()
    checks = [i for i, l in enumerate(lines) if l.startswith('bash "%s"' % MPICHECK)]
    return checks, lines.index(launch)


@pytest.mark.parametrize("mode,launch", [
    ("single", "mpirun -np 96 ./warmx > run.log 2>&1"),
    ("seg", 'mpirun -np 96 ./warmx > "$LEGLOG" 2>&1'),
])
def test_an_mpirun_launch_is_checked_after_the_gate_before_the_launch(tmp_path, mode, launch):
    (tmp_path / "warmx.inp").write_text(ZONED_DECK)
    mani = write_manifest(tmp_path, **{"resources.ranks": 96})
    rc, out = gen(mani, mode)
    assert rc == 0, out
    checks, at = _check_and_launch(out, launch)
    lines = out.splitlines()
    gate = [i for i, l in enumerate(lines)
            if l.startswith(('bash "%s"' % GATE, 'bash "$GATE"'))]
    assert checks and lines[checks[0]] == 'bash "%s" mpirun || exit 1' % MPICHECK
    assert len(checks) == 1 and gate[0] < checks[0] < at
    assert lines[checks[0] - 1] == MPICHECK_COMMENT


@pytest.mark.parametrize("launcher,word", [
    ("$OMPI/bin/mpirun", "$OMPI/bin/mpirun"),
    ("/opt/site/mpich/bin/mpiexec.hydra", "/opt/site/mpich/bin/mpiexec.hydra"),
    ("mpiexec --verbose", "mpiexec"),
])
def test_the_check_takes_the_launch_line_command(tmp_path, launcher, word):
    """The word checked is the command of the launch line, verbatim (a prologue
    variable expands when the job runs), not the mpirun PATH names."""
    mani = write_manifest(tmp_path, prologue=PROLOGUE,
                          **{"resources.ranks": 96, "resources.launcher": launcher})
    rc, out = gen(mani)
    assert rc == 0, out
    checks, at = _check_and_launch(out, "%s -np 96 ./warmx > run.log 2>&1" % launcher)
    assert [out.splitlines()[i] for i in checks] == [
        'bash "%s" %s || exit 1' % (MPICHECK, word)]
    assert checks[0] < at


@pytest.mark.parametrize("launcher,line", [
    ("OMPI_MCA_btl=^openib mpirun", 'OMPI_MCA_btl=^openib bash "{c}" mpirun || exit 1'),
    ("env OMPI_MCA_x=1 mpirun", 'env OMPI_MCA_x=1 bash "{c}" mpirun || exit 1'),
    ("env -u OMPI_MCA_x PATH=$OMPI/bin:$PATH mpiexec --verbose",
     'env -u OMPI_MCA_x PATH=$OMPI/bin:$PATH bash "{c}" mpiexec || exit 1'),
    ("env aprun", None),
    ("$MPIRUN", None),
])
def test_the_check_runs_behind_the_launch_line_environment_words(tmp_path, launcher, line):
    """Leading NAME=value words and a leading env (its options and NAME=value
    words) precede the command; the check runs behind the same words, so it
    resolves the command as the launch does."""
    mani = write_manifest(tmp_path, prologue=PROLOGUE,
                          **{"resources.ranks": 96, "resources.launcher": launcher})
    rc, out = gen(mani)
    assert rc == 0, out
    lines = out.splitlines()
    at = lines.index("%s -np 96 ./warmx > run.log 2>&1" % launcher)
    checks = [i for i, l in enumerate(lines) if 'bash "%s"' % MPICHECK in l]
    if line is None:
        assert checks == []
        return
    assert [lines[i] for i in checks] == [line.format(c=MPICHECK)]
    assert checks[0] < at


@pytest.mark.parametrize("mode", ["single", "seg", "collect"])
def test_an_srun_launch_and_the_collect_job_carry_no_check(tmp_path, mode):
    mani = write_manifest(tmp_path, scheduler="slurm")
    rc, out = gen(mani, mode)
    assert rc == 0, out
    assert "mpi_check.sh" not in out
    mani = write_manifest(tmp_path, scheduler="moab",
                          **{"resources.launcher": "aprun"})
    rc, out = gen(mani, mode)
    assert rc == 0, out
    assert "mpi_check.sh" not in out


# ==========================================================================
# the decomposition rule itself (launch_check.check)
# ==========================================================================

def _deck(tmp_path, text, name="warmx.inp"):
    p = tmp_path / name
    p.write_text(text)
    return str(p)


def test_launch_check_slab(tmp_path):
    import launch_check
    d = _deck(tmp_path, SLAB_DECK)
    lines, bad = launch_check.check(d, 48)
    assert bad is None and "z slab" in " ".join(lines)
    lines, bad = launch_check.check(d, 96)          # uneven, but the run goes
    assert bad and bad.status == launch_check.WARN
    assert "do not divide Nz=432" in bad.text
    lines, bad = launch_check.check(d, 500)         # nzp < 1: the solver stops
    assert bad and bad.status == launch_check.REFUSE
    assert "exceed Nz=432" in bad.text


def test_launch_check_pinned_pencils(tmp_path):
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 32\nNz 120\nn_pencil_y 4\n")
    lines, bad = launch_check.check(d, 96)          # 4 x 24, 24 | 120
    assert bad is None, bad
    assert "pinned 4 x 24" in " ".join(lines)
    _, bad = launch_check.check(d, 100)            # 4 x 25, 25 does not
    assert bad and bad.status == launch_check.WARN
    assert "do not divide Nz=120" in bad.text
    _, bad = launch_check.check(d, 6)              # 4 does not divide 6
    assert bad and bad.status == launch_check.REFUSE
    assert "does not divide the 6 launched ranks" in bad.text
    d2 = _deck(tmp_path, "Nx 64\nNy 30\nNz 120\nn_pencil_y 4\n", "b.inp")
    _, bad = launch_check.check(d2, 96)            # 4 does not divide Ny=30
    assert bad and bad.status == launch_check.WARN
    assert "does not divide Ny=30" in bad.text


def test_launch_check_pinned_pair_product(tmp_path):
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 32\nNz 120\nn_pencil_y 4\nn_pencil_z 20\n")
    _, bad = launch_check.check(d, 96)
    assert bad and bad.status == launch_check.REFUSE
    assert "multiply to 80" in bad.text


def test_launch_check_zoned_forest_zone_y_rule(tmp_path):
    """The zoned forest at Ny > 1 (issue #640): the advisory mirrors the
    zone y rule of check_inputs.f (amr_depth.f dep_yrule() codes 5-7) and
    the zoned forest's pencil product; a layout the rule admits passes to
    the zoned note."""
    import launch_check
    z = "Nx 64\nNz 160\ni_amr 1\nk_interface1 24\n"
    lines, bad = launch_check.check(_deck(tmp_path, z + "Ny 24\n"
                                          "n_pencil_y 4\n"), 8)
    assert bad is None, bad
    for ny, npy, code in ((12, 4, 5), (8, 4, 6), (4, 1, 7)):
        d = _deck(tmp_path, z + "Ny %d\nn_pencil_y %d\n" % (ny, npy),
                  "z%d.inp" % code)
        _, bad = launch_check.check(d, 4 * npy)
        assert bad and bad.status == launch_check.REFUSE, (ny, npy)
        assert "code %d" % code in bad.text
    d = _deck(tmp_path, z + "Ny 24\nn_pencil_y 2\nn_pencil_z 3\n", "p.inp")
    _, bad = launch_check.check(d, 8)
    assert bad and bad.status == launch_check.REFUSE
    assert "multiply to 6" in bad.text


def test_launch_check_unzoned_forest_recomputes_pencil_z(tmp_path):
    """An unzoned forest recomputes n_pencil_z = ranks/n_pencil_y under its
    i_decomp 1 (set_pencil_dims.f), so a stated n_pencil_z is no refusal."""
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 32\nNz 128\ni_amr 1\nn_pencil_y 4\n"
                        "n_pencil_z 20\n")
    _, bad = launch_check.check(d, 96)
    assert bad is None or bad.status != launch_check.REFUSE, bad


def test_launch_check_pinned_counts_exceed_the_mesh(tmp_path):
    """set_range.f stops the run when a rank owns no interior y row or no
    plane (nyp / nzp < 1) -- both are refusals, not warnings."""
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 4\nNz 120\nn_pencil_y 8\n")
    _, bad = launch_check.check(d, 8)
    assert bad and bad.status == launch_check.REFUSE
    assert "exceeds Ny=4" in bad.text and "nyp < 1" in bad.text
    d2 = _deck(tmp_path, "Nx 64\nNy 8\nNz 40\nn_pencil_y 2\n", "b.inp")
    _, bad = launch_check.check(d2, 96)            # 48 z pencils over Nz = 40
    assert bad and bad.status == launch_check.REFUSE
    assert "exceed Nz=40" in bad.text and "nzp < 1" in bad.text


def test_launch_check_ion_y_row_floor(tmp_path):
    """check_inputs.f refuses n_pencil_y > 1 with Ny < 2*n_pencil_y under the
    ionosphere (2-deep ion y halos), on the PINNED value -- and the y count is
    pinned equally by n_pencil_z, where it is a function of the rank count and
    no deck check can see it."""
    import launch_check
    d = _deck(tmp_path, "Nx 256\nNy 8\nNz 96\ni_decomp 2\nn_pencil_y 8\n"
                        "i_ionosphere 1\n")
    _, bad = launch_check.check(d, 96)
    assert bad and bad.status == launch_check.REFUSE
    assert "Ny >= 2*n_pencil_y" in bad.text and "i_ionosphere=1" in bad.text
    # the same layout reached through a pinned n_pencil_z (npy = ranks/npz)
    d2 = _deck(tmp_path, "Nx 256\nNy 8\nNz 96\ni_decomp 2\nn_pencil_z 12\n"
                         "i_ionosphere 1\n", "b.inp")
    _, bad = launch_check.check(d2, 96)
    assert bad and bad.status == launch_check.REFUSE
    assert "Ny >= 2*n_pencil_y" in bad.text
    # two interior rows per rank is admissible
    d3 = _deck(tmp_path, "Nx 256\nNy 8\nNz 96\ni_decomp 2\nn_pencil_y 4\n"
                         "i_ionosphere 1\n", "c.inp")
    lines, bad = launch_check.check(d3, 96)
    assert bad is None, bad
    assert "pinned 4 x 24" in " ".join(lines)
    # with the ionosphere off the floor does not apply
    d4 = _deck(tmp_path, "Nx 256\nNy 8\nNz 96\ni_decomp 2\nn_pencil_y 8\n",
               "d.inp")
    lines, bad = launch_check.check(d4, 96)
    assert bad is None, bad


def test_launch_check_slc_dev_single_pencil(tmp_path):
    """i_slc_dev 1 requires n_pencil_y 1 (check_inputs.f): the multi-pencil
    horizontal-mean reduction is not wired."""
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 8\nNz 96\ni_slc_dev 1\nn_pencil_y 2\n")
    _, bad = launch_check.check(d, 96)
    assert bad and bad.status == launch_check.REFUSE
    assert "i_slc_dev=1 needs n_pencil_y=1" in bad.text


def test_select_pencils_models_the_ghost_metric():
    """select_pencils() is the model of set_pencil_dims.f's choice: the strict
    argmin over the divisors of the rank count of
    (Ny*n_pz + Nz*n_py)*fac_y*fac_z, fac = 1 + n_p/N on an indivisible count.

    On Ny 8 / Nz 100 at 8 ranks the four scores are 177.12 (1x8), 232 (2x4),
    416 (4x2) and 808 (8x1), so the solver selects 1x8 -- which is NOT one of
    the clean factorizations, the whole reason the module judges the selected
    pair instead of the set of clean ones.
    """
    from fractions import Fraction
    import launch_check
    assert launch_check.select_pencils(8, 8, 100) == (1, 8)
    assert launch_check.factorizations(8, 8, 100) == [(2, 4), (4, 2), (8, 1)]
    scores = {}
    for py in (1, 2, 4, 8):
        pz = 8 // py
        fy = 1 if 8 % py == 0 else Fraction(8 + py, 8)
        fz = 1 if 100 % pz == 0 else Fraction(100 + pz, 100)
        scores[py] = (8 * pz + 100 * py) * fy * fz
    assert scores[1] == Fraction(4428, 25)         # 177.12
    assert (scores[2], scores[4], scores[8]) == (232, 416, 808)
    assert min(scores, key=lambda k: scores[k]) == 1
    # a thin-y / deep-z strip is the normal case, not an exotic one
    assert launch_check.select_pencils(32, 8, 500) == (1, 32)
    # the Fortran tie-break: ascending divisors with a strict comparison, so
    # the smallest n_pencil_y wins (Ny 8 / Nz 96 at 96 ranks scores 576 twice)
    assert launch_check.select_pencils(96, 8, 96) == (2, 48)


def test_launch_check_solver_selects(tmp_path):
    """With neither pencil count pinned the module judges the pair the solver's
    ghost metric SELECTS, and names the n_pencil_y to pin when it is uneven."""
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 32\nNz 120\n")
    lines, bad = launch_check.check(d, 96)          # argmin 4x24, both clean
    assert bad is None, bad
    said = " ".join(l[4:] for l in lines)          # the wrap undone
    assert "4 x 24 pencil grid" in said
    assert "selected by the solver's ghost metric" in said
    # the selection the existence test blessed: 1x8 splits Nz = 100 unevenly
    d2 = _deck(tmp_path, "Nx 64\nNy 8\nNz 100\n", "b.inp")
    _, bad = launch_check.check(d2, 8)
    assert bad and bad.status == launch_check.WARN
    assert "selects 1 x 8" in bad.text and "Nz=100" in bad.text
    assert "pin n_pencil_y 2" in bad.text
    # the same shape at a production-sized count
    d3 = _deck(tmp_path, "Nx 64\nNy 8\nNz 500\n", "c.inp")
    _, bad = launch_check.check(d3, 32)
    assert bad and bad.status == launch_check.WARN
    assert "selects 1 x 32" in bad.text and "pin n_pencil_y 8" in bad.text
    # a selected pair whose n_pencil_y exceeds Ny stops the run outright
    d4 = _deck(tmp_path, "Nx 64\nNy 7\nNz 11\n", "d.inp")
    _, bad = launch_check.check(d4, 96)             # the metric selects 8 x 12
    assert bad and bad.status == launch_check.REFUSE
    assert "exceeds Ny=7" in bad.text
    # no clean pair exists at all: the hint says so instead of naming one
    d5 = _deck(tmp_path, "Nx 64\nNy 8\nNz 100\n", "e.inp")
    _, bad = launch_check.check(d5, 3)
    assert bad and bad.status == launch_check.WARN
    assert "no admissible factorization of 3 ranks" in bad.text


def test_launch_check_pin_hint_is_ion_legal(tmp_path):
    """The n_pencil_y the warning tells the operator to pin must itself be a
    layout check_inputs.f admits: at i_ionosphere 1 the 2-row y floor filters
    the candidates, so the hint never names a layout the run would refuse."""
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 8\nNz 100\ni_ionosphere 1\n")
    _, bad = launch_check.check(d, 8)
    assert bad and bad.status == launch_check.WARN
    assert "pin n_pencil_y 2" in bad.text          # 4 and 8 are ion-illegal
    d2 = _deck(tmp_path, "Nx 64\nNy 4\nNz 100\ni_ionosphere 1\n", "b.inp")
    _, bad = launch_check.check(d2, 8)             # only 4x2 and 2x4 are clean
    assert bad and bad.status == launch_check.WARN
    assert "pin n_pencil_y 2" in bad.text


def test_launch_check_amr_and_ny1_are_slabs(tmp_path):
    """check_inputs.f reverts i_decomp to the z slab for Ny = 1 and for the
    patch forest, so a pinned n_pencil_y is not the rule there, but on the
    forest a stated n_pencil_y > 1 is its y block count."""
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 1\nNz 120\ni_decomp 2\nn_pencil_y 4\n")
    lines, bad = launch_check.check(d, 60)
    assert bad is None and "z slab" in " ".join(lines)
    d2 = _deck(tmp_path, "Nx 64\nNy 9\nNz 120\ni_amr 1\nn_pencil_y 1\n", "b.inp")
    lines, bad = launch_check.check(d2, 60)
    assert bad is None and "z slab" in " ".join(lines)
    d3 = _deck(tmp_path, "Nx 64\nNy 9\nNz 120\ni_amr 1\n", "c.inp")
    lines, bad = launch_check.check(d3, 60)
    assert bad is None and "z slab" in " ".join(lines)


def test_launch_check_amr_y_blocks(tmp_path):
    """The patch forest at Ny > 1 takes a stated n_pencil_y as its y block
    count under the i_decomp 1 it resolves to (issue #640): blocks of Ny/n_pencil_y planes,
    each on a z slab of ranks/n_pencil_y ranks; the block rule of
    check_inputs.f and set_range.f is refused here."""
    import launch_check
    for dec in ("", "i_decomp 1\n", "i_decomp 2\n"):
        d = _deck(tmp_path, "Nx 64\nNy 9\nNz 120\ni_amr 1\nn_pencil_y 3\n"
                  + dec, "a.inp")
        lines, bad = launch_check.check(d, 60)
        assert bad is None, bad
        text = " ".join(ln[4:] for ln in lines)     # the "#   " prefix
        assert "y blocks: 3 block(s) of 3 plane(s)" in text
        assert "z slab of 20 rank(s) of 6 plane(s)" in text
    # Ny not a multiple of the block count, and one plane per block
    for ny, npy in ((9, 2), (4, 4)):
        d = _deck(tmp_path, "Nx 64\nNy %d\nNz 120\ni_amr 1\nn_pencil_y %d\n"
                  % (ny, npy), "b.inp")
        lines, bad = launch_check.check(d, 60)
        assert bad is not None and bad.status == launch_check.REFUSE
        assert "at least two planes per block" in bad.text
    # a block count that does not divide the rank count (y-fast rank map)
    d = _deck(tmp_path, "Nx 64\nNy 8\nNz 120\ni_amr 1\nn_pencil_y 4\n", "c.inp")
    lines, bad = launch_check.check(d, 30)
    assert bad is not None and bad.status == launch_check.REFUSE
    assert "y-fast" in bad.text
    # a 2-D forest holds one block
    d = _deck(tmp_path, "Nx 64\nNy 1\nNz 120\ni_amr 1\nn_pencil_y 2\n", "d.inp")
    lines, bad = launch_check.check(d, 60)
    assert bad is not None and bad.status == launch_check.REFUSE
    assert "one y block" in bad.text


def test_launch_check_magnitude_grammar(tmp_path):
    """param_reader's trailing c/k/m multiplies the value, in the deck parser
    too: Nz 1k is 1000 planes, not an unparseable token."""
    import launch_check
    d = _deck(tmp_path, "Nx 64\nNy 1\nNz 1k\n")
    lines, bad = launch_check.check(d, 50)
    assert bad is None, bad
    assert "divides Nz = 1000" in " ".join(lines)
    _, bad = launch_check.check(d, 48)
    assert bad and bad.status == launch_check.WARN
    assert "Nz=1000" in bad.text


def test_launch_check_unreadable_deck_is_a_note(tmp_path):
    """A fault in the checker is never a gate: a deck it cannot decode degrades
    to the exit-0 'unchecked' note, so generation proceeds."""
    import launch_check
    p = tmp_path / "bad.inp"
    p.write_bytes(b"Nx 64\nNy 1\nNz \xff432\n")
    lines, bad = launch_check.check(str(p), 96)
    assert bad is None
    assert "rank count unchecked" in " ".join(lines)


def test_gen_batch_survives_a_checker_fault(tmp_path):
    """Any exit status other than 0 / 3 / 4 is a fault in the advisory itself:
    gen_batch.sh notes it in the script and still writes it."""
    import shutil
    scripts = tmp_path / "scripts"
    shutil.copytree(RUN_SCRIPTS, str(scripts))
    (scripts / "launch_check.py").write_text(
        "import sys\nsys.stderr.write('boom\\n')\nsys.exit(1)\n")
    run = tmp_path / "run"
    run.mkdir()
    (run / "warmx.inp").write_text(SLAB_DECK)
    mani = write_manifest(run, **{"resources.ranks": 48})
    p = subprocess.run(["bash", str(scripts / "gen_batch.sh"), str(mani),
                        "single", "-o", "-"], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    assert p.returncode == 0, p.stdout
    assert "(rank count unchecked: launch_check.py failed)" in p.stdout
    assert "mpirun -np 48 ./warmx > run.log 2>&1" in p.stdout.splitlines()


def test_launch_check_values_and_layout_class(tmp_path):
    """The one rule is reachable without a deck file (the intake gate holds
    a spec), and names its regime for the post-run reading: the partitioner
    is armed by i_pencil_ion 1 on an ionosphere deck only (check_inputs.f
    refuses it on a neutral deck), and needs n_pencil_zmin levels a pencil."""
    import launch_check as lc
    v = lc.values_of({"Nx": 1536, "Ny": 1, "Nz": 432, "i_pencil_ion": 1,
                      "i_ionosphere": 1, "k_interface1": 0, "x": None})
    assert lc.layout_class(v) == "partitioner"
    lines, bad = lc.check_values(v, 96, "the spec")
    said = " ".join(l[4:] for l in lines)
    assert bad is None and "no Nz divisibility rule" in said
    _, bad = lc.check_values(v, 300, "the spec")     # 2 levels x 300 > 432
    assert bad and bad.status == lc.REFUSE and "n_pencil_zmin=2" in bad.text
    v = lc.values_of({"Nz": 432, "Ny": 1, "i_pencil_ion": 1})
    assert lc.layout_class(v) == "slab"
    _, bad = lc.check_values(v, 96)
    assert bad and bad.status == lc.WARN
    v = lc.values_of({"Nz": 432, "Ny": 1, "k_interface1": 288})
    assert lc.layout_class(v) == "partitioner"
    v = lc.values_of({"Nz": 432, "Ny": 1, "i_amr": 1})
    assert lc.layout_class(v) == "slab"
    _, bad = lc.check_values(v, 96)
    assert bad and bad.status == lc.WARN and "base slab" in bad.text
    assert lc.layout_class(lc.values_of({"Nz": 64, "Ny": 32})) == "pencils"


# ==========================================================================
# the site bindings of the collect job's report step
# ==========================================================================
# The report interpreter's candidates are report.python, WARMX_REPORT_PYTHON
# of the environment, then the site file's (skill/warmx/scripts/site_env.sh);
# a candidate, or the checkout, under a path compute nodes do not mount (the
# site's WARMX_COMPUTE_UNMOUNTED patterns) is never written into a job.  The
# tool names no site path of its own.

def _collect(tmp_path, site, **env):
    mani = write_manifest(tmp_path)
    e = dict(os.environ, WARMX_SITE_ENV=str(site))
    for k in ("WARMX_REPORT_PYTHON", "WARMX_COMPUTE_UNMOUNTED"):
        e.pop(k, None)
    e.update(env)
    p = subprocess.run(["bash", GEN, str(mani), "collect", "-o", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, env=e)
    return p.returncode, p.stdout, p.stderr


def _stub(path):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(str(path), 0o755)
    return str(path)


def test_the_report_interpreter_comes_from_the_site_file(tmp_path):
    ok = _stub(tmp_path / "ok" / "python3")
    site = tmp_path / "site-test.env"
    site.write_text("WARMX_REPORT_PYTHON=%s\n" % ok)
    rc, out, err = _collect(tmp_path, site)
    assert rc == 0, err
    assert "report interpreter %s (from site)" % ok in err, err
    assert '"%s" -I' % ok in out
    # no site file and no environment: no candidate, the step is skipped
    rc, out, err = _collect(tmp_path, "")
    assert rc == 0 and "no interpreter imports numpy and jinja2" in err, err


def test_a_path_compute_nodes_do_not_mount_is_never_written(tmp_path):
    ok = _stub(tmp_path / "ok" / "python3")
    far = _stub(tmp_path / "unmounted" / "python3")
    site = tmp_path / "site-test.env"
    site.write_text("WARMX_REPORT_PYTHON=%s\nWARMX_COMPUTE_UNMOUNTED='%s/*'\n"
                    % (ok, tmp_path / "unmounted"))
    rc, out, err = _collect(tmp_path, site, WARMX_REPORT_PYTHON=far)
    assert rc == 0, err
    assert far not in out and "(from site)" in err, err
    # the checkout itself under such a path: no report step is emitted
    rc, out, err = _collect(tmp_path, site,
                            WARMX_COMPUTE_UNMOUNTED=SKILL + "/*")
    assert "report: not emitted" in err and "WARMX_COMPUTE_UNMOUNTED" in err
    assert "warmx_report.py" not in out
