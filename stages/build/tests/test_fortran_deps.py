"""Tests for config/fortran_deps.py, the engine behind `make depend`
(get_dependencies) and call_tree.

Four arms.  The IDENTITY GATE reads the checked-out src/ tree and asserts
that the engine reproduces the committed src/dependencies.make byte for byte
over the Makefile's own program lists -- the invariant every landing
certifies as "make depend leaves dependencies.make unchanged".  The LAYOUT
arm spreads the fixture over directories one and two levels down, runs a
copy of the Makefile on such trees (dry, and with stub compilers that
require the base name inside the source's directory), plants every case the
build refuses, and pins the engine's walk to the shared locator and to the
index of git.  The FIXTURE
arm builds a small synthetic tree under tmp_path whose expected strings were
derived BY HAND from the rules the engine's header states (issue #440), one
fixture feature per rule: the token-exact module and function references
(the prefix traps of the former text heuristics are present and must not
fire), typed functions, calls after an if and after a ;, a continued call, a
call in a comment line, in a trailing comment and in a character literal,
an external declaration, an interface body and an abstract interface, an
include file spliced into the includer (tab-indented, with a nested
include), the library and intrinsic names, the module rules with the
module's own object excluded and the case-insensitive use, the INFO and
summary lines, the breadth-first closure and the tree file.  The UNIT arm
pins the lexer and the classifiers on one-statement inputs, the error
paths and the command-line entry points.
"""
import ast
import io
import os
import re
import shutil
import subprocess
import sys

import pytest

import fortran_deps as fd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
SRC = os.path.join(REPO, "src")


# --------------------------------------------------------------------------
# Identity gate on the real tree.

def makefile_programs(path):
    """MPI_PROGRAMS and SERIAL_PROGRAMS of src/Makefile, in Makefile order."""
    text = open(path).read()
    progs = []
    for var in ("MPI_PROGRAMS", "SERIAL_PROGRAMS"):
        m = re.search(r"^%s\s*=\s*((?:[^\n]*\\\n)*[^\n]*)" % var, text, re.M)
        assert m, var
        progs.extend(m.group(1).replace("\\\n", " ").split())
    return progs


def test_identity_with_committed_dependencies_make():
    progs = makefile_programs(os.path.join(SRC, "Makefile"))
    assert "warmx" in progs and "grid_generation" in progs
    out = io.StringIO()
    text = fd.SourceTree(SRC).dependencies(progs, out=out)
    committed = open(os.path.join(SRC, "dependencies.make")).read()
    if text != committed:
        got, want = text.split("\n"), committed.split("\n")
        for i, (g, w) in enumerate(zip(got, want)):
            if g != w:
                break
        else:
            i = min(len(got), len(want))
        pytest.fail("dependencies.make is stale (first difference at line %d):\n"
                    "  committed: %s\n  generated: %s\n"
                    "run `make depend` in src/ and commit the result"
                    % (i + 1, want[i] if i < len(want) else "<end>",
                       got[i] if i < len(got) else "<end>"))
    diag = out.getvalue().split("\n")
    # every undefined name of the tree is a known library or intrinsic one
    assert not [l for l in diag if l.startswith("NOTE")], diag
    assert diag[-2].startswith("dependencies.make: %d program(s)" % len(progs))
    assert all(l.startswith(("INFO: file ", "dependencies.make: ")) or l == ""
               for l in diag)


def _make_n(*args):
    """`make -n` in src/ (nothing is built); None when the tree has no
    compiler.spec (a clone that was never configured)."""
    if not os.path.exists(os.path.join(SRC, "compiler.spec")):
        return None
    r = subprocess.run(["make", "-n"] + list(args), cwd=SRC,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.stdout.decode()


def test_the_makefile_links_the_exact_closure():
    """What make links is the closure dependencies.make states -- no
    header-gate object prepended -- and the header is a generated
    prerequisite: the globals.f rule and the headercheck guard."""
    makefile = open(os.path.join(SRC, "Makefile")).read()
    assert ".DEFAULT_GOAL := warmx" in makefile
    assert "globals.f: set_labels.f syncHeader" in makefile
    assert "headercheck: globals.f" in makefile
    assert "globals.o: | headercheck" in makefile
    assert "rm -f *.o *.i *.mod *.call_tree %s.tmp* build_flags.h.tmp" % fd.DEPFILE in makefile
    assert re.search(r"^\.PHONY:.*\bclean\b.*\bdepend\b", makefile, re.M | re.S)
    # sources are found through vpath over the directories found, and the
    # generated header is remade where it lies; no object is searched for
    assert "vpath %.f $(SRCDIRS)" in makefile and "vpath %.h $(HDRDIRS)" in makefile
    assert "GPATH :=" in makefile
    assert not re.search(r"^\s*VPATH\b", makefile, re.M)
    assert not re.search(r"^\s*vpath\s+%\.(o|mod)\b", makefile, re.M)
    paths = fd.source_paths(SRC)
    deps = {}
    for line in open(os.path.join(SRC, "dependencies.make")):
        if ":" in line and ":=" not in line and not line.startswith(("#", " ")):
            lhs, rhs = line.split(":", 1)
            if " " not in lhs.strip():
                deps[lhs.strip()] = rhs.split()
    assert "set_labels.o" not in deps["tridiag_verify"]
    assert "set_labels.o" in deps["warmx"]
    # behaviour: the link line of a program is exactly its closure (-W
    # takes the path make finds the source under)
    for prog in ("tridiag_verify", "warmx"):
        out = _make_n("-W", paths[prog + ".f"], prog)
        if out is None:
            pytest.skip("src/compiler.spec absent: the tree is not configured")
        link = [l for l in out.split("\n") if l.rstrip().endswith("-o " + prog)]
        assert len(link) == 1, out[-2000:]
        objects = [t for t in link[0].split() if t.endswith(".o")]
        assert objects == deps[prog], (objects, deps[prog])


def test_the_makefile_takes_the_object_classes_from_the_generated_file():
    """The compile driver of a source is decided by the include statements
    the engine lexes and written into dependencies.make; the Makefile only
    filters its two scoped-rule files out, and no text search runs at make
    time (a mention of mpif.h in a comment classifies nothing)."""
    makefile = open(os.path.join(SRC, "Makefile")).read()
    assert "grep" not in makefile.split("MPI_OBJECTS    :=")[1].split("\n")[0]
    assert "SCOPED_OBJECTS := imex_krylov_diffusion.o ipot_band_kernels.o" in makefile
    assert "MPI_OBJECTS    := $(filter-out $(SCOPED_OBJECTS),$(MPI_OBJECTS_ALL))" in makefile
    assert "SERIAL_OBJECTS := $(filter-out $(SCOPED_OBJECTS),$(SERIAL_OBJECTS_ALL))" in makefile
    # the two scoped recipes are the only compile-driver decisions outside
    # the class lists: pinned here to the wrapper they must use
    assert re.search(r"^imex_krylov_diffusion\.o:.*\n\tcd \$\(<D\) && \$\(MPIFC\) ",
                     makefile, re.M)
    assert re.search(r"^ipot_band_kernels\.o:.*\n\tcd \$\(<D\) && \$\(FC\) ",
                     makefile, re.M)
    # every compile runs in the source's directory on its base name
    assert makefile.count("-c $(<F) $(INCDIR) -o $(SRCTOP)/$@") == 4
    assert "-c $<" not in makefile
    tree = fd.SourceTree(SRC)
    engine_mpi = set(tree.files[n].object for n in tree.sources
                     if "mpif.h" in [i.lower() for i in tree.include_closure(tree.files[n])])
    deps = open(os.path.join(SRC, "dependencies.make")).read()
    m = re.search(r"^MPI_OBJECTS_ALL := (.*)$", deps, re.M)
    n = re.search(r"^SERIAL_OBJECTS_ALL := (.*)$", deps, re.M)
    assert m and n
    assert set(m.group(1).split()) == engine_mpi
    assert set(n.group(1).split()) == set(tree.files[x].object for x in tree.sources) - engine_mpi
    for name in ("iono_cond_yzt.o", "iono_zcond.o", "census_amp.o",
                 "mesh_blocks.o", "slice_request.o"):
        assert name not in engine_mpi           # a comment mentions the name
    out = _make_n("-p", "-q")
    if out is None:
        pytest.skip("src/compiler.spec absent: the tree is not configured")
    mk = re.search(r"^MPI_OBJECTS := (.*)$", out, re.M)
    sk = re.search(r"^SERIAL_OBJECTS := (.*)$", out, re.M)
    scoped = {"imex_krylov_diffusion.o", "ipot_band_kernels.o"}
    assert set(mk.group(1).split()) == engine_mpi - scoped
    assert set(sk.group(1).split()) == (set(tree.files[x].object for x in tree.sources)
                                        - engine_mpi - scoped)


def test_a_source_in_neither_class_stops_the_build(tmp_path):
    """A source make depend has not seen falls to the catch-all rule."""
    if shutil.which("make") is None:
        pytest.skip("make is not available")
    shutil.copy(os.path.join(SRC, "Makefile"), str(tmp_path / "Makefile"))
    write_tree(tmp_path, {
        "compiler.spec": "FC      = gfortran\nMPIFC   = mpif90\nFFLAGS  = -O1\nLDFLAGS = \n",
        "compiler.opt": "FC      = gfortran\nMPIFC   = mpif90\nFFLAGS  = -O1\nLDFLAGS = \n",
        "compiler.debug": "FFLAGS = -g -D DEBUG\n",
        "dependencies.make": "MPI_OBJECTS_ALL := known.o ipot_band_kernels.o\n"
                            "SERIAL_OBJECTS_ALL := other.o imex_krylov_diffusion.o\n\nwarmx: known.o\n\n",
        "known.f": "      subroutine known\n      end\n",
        "other.f": "      subroutine other\n      end\n",
        "fresh.f": "      subroutine fresh\n      end\n",
    })
    r = subprocess.run(["make", "-n", "known.o", "other.o"], cwd=str(tmp_path),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert "mpif90 -O1 -c known.f" in r.stdout.decode()
    assert "gfortran -O1 -c other.f" in r.stdout.decode()
    # a scoped file keeps its own recipe whatever class the engine put it in,
    # with no duplicate-recipe warning
    write_tree(tmp_path, {"ipot_band_kernels.f": "      subroutine k\n      end\n",
                          "imex_krylov_diffusion.f": "      subroutine d\n      end\n"})
    r = subprocess.run(["make", "-n", "ipot_band_kernels.o", "imex_krylov_diffusion.o"],
                       cwd=str(tmp_path), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert "overriding recipe" not in r.stderr.decode()
    assert "gfortran -O3" in r.stdout.decode() and "mpif90 -O3" in r.stdout.decode()
    r = subprocess.run(["make", "fresh.o"], cwd=str(tmp_path),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode != 0
    assert "fresh.f is in neither object class of dependencies.make" in r.stderr.decode()
    # ... and every invocation, a dry run included, announces it at parse time
    r = subprocess.run(["make", "-n", "known.o"], cwd=str(tmp_path),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert "UNCLASSIFIED SOURCE(S): fresh.o" in r.stderr.decode()


def test_tree_of_warmx_is_a_breadth_first_file_closure():
    tree = fd.SourceTree(SRC)
    order, undefined = tree.call_tree("warmx")
    assert order[0] == "warmx.f"
    assert len(order) == len(set(order))
    assert "set_labels.f" in order and "globals.f" in order
    assert undefined["mpi_init"] == "call"          # a library name
    # typed functions are on the function set and referenced across files
    assert "bak_geopot" in tree.function_names
    assert "set_atmos.f" in order


# --------------------------------------------------------------------------
# The synthetic fixture (expected strings derived from the stated rules).

FIXTURE = {
    "prog.f": """\
      program prog
      use modm, only: mval
      use layout_calib_meter
      include 'hdr.h'
      include 'mpif.h'
      real x, y, z, sqx(3), volx(3), target
      external ext_fn
      abstract interface
        subroutine cb( x )
        real x
        end subroutine
      end interface
      call mpi_init( ierr )
      call alpha( x )
      if ( x .gt. 0 ) call beta( y )
      call gamma( 1 ); call delta( 2 )
      call system_clock( c )
      call local_sub( )
      call omega(
     &            1 )
c     call ghost( 1 )
*     call ghost2( 2 )
      x = sq( 2.0 )           ! call ghost2( 2 )
      y = area( 1.0 ) + 2.0*ivol( 3 ) + ext_fn( 1 )
      z = sqx( 1 ) + volx( 2 )
      print *, 'call ghost3( 3 )'
      write(6,'(a,
     &   a)') 'call ghost( 4 )', cube( 2.0 )
      target = 1.0 + halve( z )
      end
      subroutine local_sub( )
      end
""",
    "hdr.h": """\
\tinterface
      subroutine ibody( x )
      use modm
      real x
      end subroutine
      end interface
      include 'inner.h'
""",
    "inner.h": """\
      use spliced
      real hdr_var
""",
    "alpha.f": """\
      subroutine alpha( x )
c     see hdr.h for the layout
      call gamma( z )
      end
""",
    "multi.f": """\
      subroutine gamma( z )
      call rec( 3 )
      end
      subroutine beta( y )
      end
      subroutine delta( i )
      end
      recursive subroutine rec( n )
      if ( n .gt. 0 ) call rec( n-1 )
      end
""",
    "sq.f": """\
      function sq( x )
      sq = x*x
      end
""",
    "area.f": """\
      real function area( r )
      area = 3.0*r*r
      end
""",
    "ivol.f": """\
      integer function ivol( n )
      ivol = n*n*n
      end
""",
    "vol.f": """\
      function vol( r )
      vol = r*r*r
      end
""",
    "cube.f": """\
      real function cube( x )
      cube = x*x*x
      end
""",
    "halve.f": """\
      real function halve( x )
      halve = 0.5*x
      end
""",
    "omega.f": """\
      subroutine omega( i )
      end
""",
    "ibody.f": """\
      subroutine ibody( x )
      real x
      end
""",
    "ext.f": """\
      function ext_fn( i )
      ext_fn = i
      end
""",
    "modm.f": """\
      module modm
      real mval
      end module modm
      subroutine mset( v )
      use modm
      mval = v
      end
""",
    "spliced.f": """\
      module spliced
      integer sv
      end module spliced
""",
    "layout_calib.f": """\
      module layout_calib
      integer lc
      end module layout_calib
""",
    "layout_calib_meter.f": """\
      module layout_calib_meter
      integer lcm
      end module layout_calib_meter
""",
    "ghost.f": """\
      subroutine ghost( i )
      end
      subroutine ghost2( i )
      end
      subroutine ghost3( i )
      end
""",
    "set_labels.f": """\
      subroutine set_labels( )
      end
""",
    "unused.f": """\
      subroutine unused( )
      end
""",
    "prog2.f": """\
      program prog2
      USE Modm
      CALL set_labels( )
      CALL Alpha( 1.0 )
      end
""",
    "lone.f": """\
      program lone
      use, intrinsic :: iso_c_binding, only: c_int
      integer(c_int) :: i
      i = 1
      end
""",
}

# get_dependencies prog prog2 lone.  prog links: alpha (call), area and
# ivol (typed function references), cube (a function reference after a
# character literal continued across a line), ext (external declaration),
# halve (a function reference on an assignment to a variable named
# target), ibody (the interface body spliced in from hdr.h),
# layout_calib_meter (exactly that module, not layout_calib), modm (use),
# multi (beta after an if, gamma and delta on one line, rec through gamma),
# omega (a continued call), spliced (the use statement of the nested
# include), sq (untyped function).  It does not link ghost (a comment
# line, a * comment line, a trailing comment and character literals, the
# continued one included), set_labels (unreferenced), vol (the local array
# volx is not a reference to it) or the local array sqx.  prog2 links
# set_labels (referenced) and modm (USE Modm).
EXPECTED_MAKE = """\
# Object classes from the include statements: a source whose statements
# (or a spliced include file's) include mpif.h compiles with the MPI wrapper.
MPI_OBJECTS_ALL := prog.o
SERIAL_OBJECTS_ALL := alpha.o area.o cube.o ext.o ghost.o halve.o ibody.o ivol.o layout_calib.o layout_calib_meter.o lone.o modm.o multi.o omega.o prog2.o set_labels.o spliced.o sq.o unused.o vol.o

prog: alpha.o area.o cube.o ext.o halve.o ibody.o ivol.o layout_calib_meter.o modm.o multi.o omega.o prog.o spliced.o sq.o

prog2: alpha.o modm.o multi.o prog2.o set_labels.o

lone: lone.o

prog.o: hdr.h

prog.o: inner.h

# modules layout_calib.mod layout_calib_meter.mod modm.mod spliced.mod
prog.o: layout_calib_meter.o

prog.o prog2.o: modm.o

prog.o: spliced.o

"""

EXPECTED_STDOUT = (
    "INFO: file ghost.f is not used for any program\n"
    "INFO: file layout_calib.f is not used for any program\n"
    "INFO: file unused.f is not used for any program\n"
    "INFO: file vol.f is not used for any program\n"
    "dependencies.make: 3 program(s), 21 source file(s) (1 MPI, 20 serial),"
    " 17 linked, 4 not linked by any program\n"
)

# The closure of prog in breadth-first order: the references of prog.f in
# name order (procedures, then modules), each new file once, then the next
# level (alpha -> multi, already present; multi -> itself).
EXPECTED_ORDER = ["prog.f", "alpha.f", "area.f", "multi.f", "cube.f",
                  "ext.f", "halve.f", "ibody.f", "ivol.f", "omega.f", "sq.f",
                  "layout_calib_meter.f", "modm.f", "spliced.f"]


def write_tree(root, files):
    for name, text in files.items():
        with open(os.path.join(str(root), name), "w") as fh:
            fh.write(text)


@pytest.fixture
def fixture_tree(tmp_path):
    write_tree(tmp_path, FIXTURE)
    return tmp_path


def test_fixture_dependencies(fixture_tree):
    out = io.StringIO()
    text = fd.SourceTree(str(fixture_tree)).dependencies(
        ["prog", "prog2", "lone"], out=out)
    assert text == EXPECTED_MAKE
    assert out.getvalue() == EXPECTED_STDOUT


def test_fixture_is_independent_of_the_program_order(fixture_tree):
    """Only the program lines follow the argument order; every rule block
    and the modules line are sorted."""
    a = fd.SourceTree(str(fixture_tree)).dependencies(
        ["prog", "prog2", "lone"], out=io.StringIO())
    b = fd.SourceTree(str(fixture_tree)).dependencies(
        ["lone", "prog2", "prog"], out=io.StringIO())
    assert sorted(a.split("\n\n")) == sorted(b.split("\n\n"))
    assert "\n\nlone: lone.o\n\nprog2: " in b


def test_fixture_references_and_resolution(fixture_tree):
    tree = fd.SourceTree(str(fixture_tree))
    assert tree.function_names == {"sq", "area", "ivol", "ext_fn", "vol",
                                   "cube", "halve"}
    assert sorted(tree.module_files) == ["layout_calib", "layout_calib_meter",
                                         "modm", "spliced"]
    prog = tree.files["prog.f"]
    assert prog.calls == ["mpi_init", "alpha", "beta", "gamma", "delta",
                          "system_clock", "local_sub", "omega"]
    assert prog.function_refs == ["area", "cube", "ext_fn", "halve", "ivol", "sq"]
    # the continued literal never reaches the code, and the code after it
    # is not a literal
    st = [x for x in prog.statements if x.code.startswith("write")][0]
    assert st.code == "write(6,'') '', cube( 2.0 )"
    assert st.literals == ["(a,   a)", "call ghost( 4 )"]
    assert prog.externals == ["ext_fn"]
    assert prog.interface_names == ["ibody", "cb"]   # hdr.h is spliced at line 4
    assert prog.uses == ["modm", "layout_calib_meter", "modm", "spliced"]
    assert prog.includes == ["hdr.h", "mpif.h"]
    assert tree.files["hdr.h"].includes == ["inner.h"]
    # the local arrays sqx and volx are declared, so sqx( and volx( are not
    # references: vol is referenced nowhere, so a prefix rule would link it
    assert "sqx" in prog.scopes[1] and "volx" in prog.scopes[1]
    assert "vol" not in prog.function_refs
    # an assignment to a variable named after a declaration keyword stays
    # on the executable path (target = ...): halve( counts and nothing on
    # that statement was taken for a declared variable
    assert "halve" not in prog.scopes[1] and "z" not in prog.scopes[1]
    # resolution: the referencing file first, then the one definer
    assert tree.resolve("local_sub", "prog.f", set()) == "prog.f"
    assert tree.resolve("rec", "alpha.f", set()) == "multi.f"
    assert tree.resolve("mpi_init", "prog.f", set()) is None
    order, undefined = tree.call_tree("prog")
    assert order == EXPECTED_ORDER
    assert undefined == {"mpi_init": "call", "system_clock": "call"}
    # the abstract interface's name is not a reference and not undefined
    assert "cb" not in undefined


def test_fixture_tree_file(fixture_tree, monkeypatch):
    monkeypatch.chdir(fixture_tree)
    tree = fd.SourceTree(".")
    tree.call_tree("prog", quiet=False, tree_path="prog.call_tree")
    text = open("prog.call_tree").read()
    lines = text.split("\n")
    assert lines[0] == "+ prog.f"
    assert "++ alpha.f" in lines and "++ spliced.f" in lines
    assert "    call      alpha                            alpha.f" in lines
    assert "    function  area                             area.f" in lines
    assert "    external  ext_fn                           ext.f" in lines
    assert "    interface ibody                            ibody.f" in lines
    assert "    use       spliced                          spliced.f" in lines
    assert "    call      mpi_init                         (no source defines it)" in lines
    assert lines[-2] == "names no source defines: mpi_init system_clock"
    # a quiet tree keeps an existing file
    tree.call_tree("prog", quiet=True)
    assert open("prog.call_tree").read() == text


def test_errors_and_notes(fixture_tree, monkeypatch, capsys):
    monkeypatch.chdir(fixture_tree)
    # a name no source defines that is not a library name: a NOTE, not an
    # error (the link step is the authority), and the file is written
    write_tree(fixture_tree, {"bad.f": "      program bad\n      call nowhere( 1 )\n      end\n"})
    assert fd.main(["get_dependencies", "bad"]) == 0
    out = capsys.readouterr().out
    assert "NOTE: no source defines nowhere (a library or intrinsic routine?)" in out
    assert "\n\nbad: bad.o\n" in open("dependencies.make").read()
    # a program with no source file is an error: exit 1, nothing written
    os.remove("dependencies.make")
    assert fd.main(["get_dependencies", "prog", "missing"]) == 1
    assert capsys.readouterr().out.startswith("ERROR no source file missing.f")
    assert not os.path.exists("dependencies.make")
    assert not [n for n in os.listdir(".") if n.startswith("dependencies.make.tmp")]
    # a name defined in two files, neither in the closure, is an ambiguity
    write_tree(fixture_tree, {
        "dup1.f": "      subroutine twice( )\n      end\n",
        "dup2.f": "      subroutine twice( )\n      end\n",
        "amb.f": "      program amb\n      call twice( )\n      end\n"})
    with pytest.raises(fd.DependencyError) as e:
        fd.SourceTree(".").call_tree("amb")
    assert "more than one file" in str(e.value)
    # ... resolved by the eponymous file when one of the definers is it
    write_tree(fixture_tree, {"twice.f": "      subroutine twice( )\n      end\n"})
    order, _ = fd.SourceTree(".").call_tree("amb")
    assert order == ["amb.f", "twice.f"]
    # ... and a program-local duplicate resolves to the referencing file
    write_tree(fixture_tree, {
        "loc1.f": "      program loc1\n      call helper( )\n      end\n"
                  "      subroutine helper( )\n      end\n",
        "loc2.f": "      program loc2\n      call helper( )\n      end\n"
                  "      subroutine helper( )\n      end\n"})
    text = fd.SourceTree(".").dependencies(["loc1", "loc2"], out=io.StringIO())
    assert "\n\nloc1: loc1.o\n\nloc2: loc2.o\n" in text
    # a module defined twice is an error at scan time
    write_tree(fixture_tree, {"modm2.f": "      module modm\n      end module\n"})
    with pytest.raises(fd.DependencyError) as e:
        fd.SourceTree(".")
    assert "module modm is defined in" in str(e.value)


def test_command_line_entry_points(fixture_tree, monkeypatch, capsys):
    monkeypatch.chdir(fixture_tree)
    assert fd.main(["get_dependencies", "prog", "prog2", "lone"]) == 0
    assert open("dependencies.make").read() == EXPECTED_MAKE
    assert capsys.readouterr().out == EXPECTED_STDOUT
    # the .f extension is stripped; the quiet tree prints the file closure
    assert fd.main(["call_tree", "-q", "prog.f"]) == 0
    assert capsys.readouterr().out.split() == EXPECTED_ORDER
    assert fd.main(["fortran_deps.py", "tree", "-q", "prog2"]) == 0
    assert capsys.readouterr().out.split() == ["prog2.f", "alpha.f",
                                               "set_labels.f", "modm.f", "multi.f"]
    assert fd.main(["call_tree", "prog2"]) == 0
    assert os.path.exists("prog2.call_tree")


def test_command_line_failures(fixture_tree, monkeypatch, capsys):
    monkeypatch.chdir(fixture_tree)
    assert fd.main(["call_tree", "-x", "prog"]) == 1
    assert fd.main(["call_tree", "a", "b", "c"]) == 1
    assert fd.main(["call_tree"]) == 1
    assert fd.main(["fortran_deps.py"]) == 1
    assert fd.main(["get_dependencies"]) == 1
    capsys.readouterr()
    # an OS error is an ERROR line and exit 1, not a traceback
    os.mkdir("dependencies.make")                   # the target cannot be replaced
    assert fd.main(["get_dependencies", "lone"]) == 1
    last = capsys.readouterr().out.rstrip("\n").split("\n")[-1]
    assert last.startswith("ERROR ") and "dependencies.make" in last
    # ... and in tree mode on stderr, when the tree file cannot be written
    os.mkdir("lone.call_tree")
    assert fd.main(["call_tree", "lone"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("ERROR ") and "lone.call_tree" in err
    assert not [n for n in os.listdir(".") if n.startswith("dependencies.make.tmp")]


# --------------------------------------------------------------------------
# Unit arm: the lexer and the classifiers on small inputs.

def codes(text):
    return [s.code for s in fd.lex(text)]


def test_lexer_comments_literals_continuations_and_separators():
    text = ("c comment line\n"
            "C another\n"
            "* star comment\n"
            "! bang comment\n"
            "#ifdef DEBUG\n"
            "      CALL Foo( A, ! trailing comment with call bar(\n"
            "     &          B )\n"
            "      x = 'it''s a ! not a comment' // \"call baz(\"\n"
            "      call a( 1 ); call b( 2 )\n"
            "  100 continue\n"
            "\tcall tabbed( 1 )\n"
            "\t1 , 2 )\n"
            "      y = 1                                                             call ghost( 1 )\n"
            "\n")
    st = fd.lex(text)
    assert [s.code for s in st] == [
        "call foo( a, b )", "x = '' // ''", "call a( 1 )", "call b( 2 )",
        "continue", "call tabbed( 1 ) , 2 )", "y = 1"]
    assert st[1].literals == ["it''s a ! not a comment", "call baz("]
    assert st[0].line == 6 and st[2].line == 9 and st[3].line == 9
    # column-72 truncation, as the compiler applies it
    assert "ghost" not in st[-1].code


def test_lexer_include_and_blank_normalization():
    st = fd.lex("      include   'globals.f'\n      USE   Globals ,  only:  x\n")
    assert st[0].code == "include ''" and st[0].literals == ["globals.f"]
    assert st[1].code == "use globals , only: x"


@pytest.mark.parametrize("stmt, expect", [
    ("subroutine s( x )", ("subroutine", "s")),
    ("function f( x )", ("function", "f")),
    ("real function f( x )", ("function", "f")),
    ("integer(8) function f( )", ("function", "f")),
    ("integer*4 function f( )", ("function", "f")),
    ("character*20 function f( i )", ("function", "f")),
    ("character(24) function f( i )", ("function", "f")),
    ("character(*) function f( i )", ("function", "f")),
    ("character(len=*) function f( i )", ("function", "f")),
    ("elemental real function f( z )", ("function", "f")),
    ("recursive subroutine s( n )", ("subroutine", "s")),
    ("pure integer function f( n )", ("function", "f")),
    ("double precision function f( n )", ("function", "f")),
    ("type(cell) function f( n )", ("function", "f")),
    ("integer function f( n ) result( b )", ("function", "f")),
    ("end function f", None),
    ("end subroutine s", None),
    ("module procedure f", None),
    ("integer function_count", None),
    ("real subroutine_var( 3 )", None),
    ("x = f( 1 )", None),
])
def test_procedure_definition(stmt, expect):
    assert fd.procedure_definition(stmt) == expect


@pytest.mark.parametrize("stmt, kind, ents", [
    ("real x, y(10), z = 1.0", "plain", [("x", False), ("y", True), ("z", True)]),
    ("real :: x, y(10), z = 1.0", "plain", [("x", False), ("y", True), ("z", True)]),
    ("real, dimension(10) :: a, b", "variable", [("a", False), ("b", False)]),
    ("real, allocatable :: a(:)", "variable", [("a", True)]),
    ("integer, intent(in) :: n", "variable", [("n", False)]),
    ("real, external :: bak_geopot", "external", [("bak_geopot", False)]),
    ("character*8 name", "plain", [("name", False)]),
    ("type(cell), pointer :: p => null()", "variable", [("p", True)]),
])
def test_declared_entities(stmt, kind, ents):
    assert fd.declared_entities(stmt) == (kind, ents)


def test_function_references_and_scopes(tmp_path):
    """The reference rule on one file: a known function name followed by (
    counts unless the unit declares it as a variable; a module's variables
    are visible in its procedures; a component and a call are never
    function references; entry names in a function unit are functions."""
    write_tree(tmp_path, {
        "f1.f": "      function f1( x )\n      f1 = x\n      end\n",
        "f2.f": "      real function f2( x )\n      f2 = x\n      entry f3( y )\n      f3 = y\n      end\n",
        "f4.f": "      function f4( x )\n      f4 = x\n      end\n",
        "f5.f": "      function f5( x )\n      f5 = x\n      end\n",
        "m.f": ("      module m\n"
                "      real f4(3)\n"
                "      contains\n"
                "      subroutine s( p )\n"
                "      real, dimension(2) :: f5\n"
                "      type(cell) p\n"
                "      x = f1( 1.0 ) + f2( 2.0 ) + f3( 3.0 )\n"
                "      y = f4( 1 ) + f5( 2 ) + p%f1( 3 )\n"
                "      call f6( f1 )\n"
                "      end subroutine s\n"
                "      end module m\n"),
        "f6.f": "      subroutine f6( g )\n      end\n",
    })
    tree = fd.SourceTree(str(tmp_path))
    assert tree.function_names == {"f1", "f2", "f3", "f4", "f5"}
    m = tree.files["m.f"]
    assert m.function_refs == ["f1", "f2", "f3"]     # f4: module array; f5: local array
    assert m.calls == ["f6"]
    assert m.uses == [] and m.externals == []
    # scope 1 is the module, scope 2 the procedure with the module's
    # variables inherited
    assert "f4" in m.scopes[1] and "f4" in m.scopes[2] and "f5" in m.scopes[2]
    assert "f5" not in m.scopes[1]


def test_calls_use_and_external_forms(tmp_path):
    write_tree(tmp_path, {
        "p.f": ("      program p\n"
                "      use, intrinsic :: ieee_exceptions\n"
                "      use , non_intrinsic :: mymod\n"
                "      use other, only: a => b\n"
                "      external one, two\n"
                "      call obj%method( 1 )\n"
                "      if ( x ) call three\n"
                "      call date_and_time( d )\n"
                "      end\n"),
        "mymod.f": "      module mymod\n      end module\n",
        "other.f": "      module other\n      end module\n",
        "one.f": "      subroutine one( )\n      end\n",
        "two.f": "      subroutine two( )\n      end\n",
        "three.f": "      subroutine three\n      end\n",
    })
    tree = fd.SourceTree(str(tmp_path))
    p = tree.files["p.f"]
    assert p.uses == ["mymod", "other"]              # the intrinsic module is dropped
    assert p.externals == ["one", "two"]
    assert p.calls == ["three", "date_and_time"]     # a type-bound call names no external
    out = io.StringIO()
    text = tree.dependencies(["p"], out=out)
    assert "\n\np: mymod.o one.o other.o p.o three.o two.o\n" in text
    assert "NOTE" not in out.getvalue()              # date_and_time is intrinsic


def test_dummy_procedure_arguments_reference_nothing(tmp_path):
    """A procedure passed in as a dummy argument is the caller's reference:
    inside the unit its call, its external declaration and its function
    reference name no source (issue #449: gt_fam_xchg calls its packer and
    applier arguments), even when the tree defines a routine of that name."""
    write_tree(tmp_path, {
        "p.f": ("      program p\n"
                "      external one, lenf\n"
                "      call drive( one, lenf )\n"
                "      end\n"),
        "drive.f": ("      subroutine drive( packf, lenf )\n"
                    "      external packf\n"
                    "      integer lenf\n"
                    "      integer, external :: lenf\n"
                    "      n = lenf( 1 )\n"
                    "      call packf( n )\n"
                    "      call two\n"
                    "      end\n"),
        "one.f": "      subroutine one( n )\n      end\n",
        "two.f": "      subroutine two\n      end\n",
        "lenf.f": "      integer function lenf( m )\n      lenf = m\n      end\n",
    })
    tree = fd.SourceTree(str(tmp_path))
    d = tree.files["drive.f"]
    assert fd.dummy_names("subroutine drive( packf, lenf )") == {"packf", "lenf"}
    assert fd.dummy_names("subroutine s( a, * )") == {"a"}
    assert fd.dummy_names("integer function f( )") == set()
    assert d.calls == ["two"]                       # packf is a dummy
    assert d.externals == []                        # both external forms
    assert d.function_refs == []                    # lenf shadows lenf.f
    out = io.StringIO()
    text = tree.dependencies(["p"], out=out)
    assert "\n\np: drive.o lenf.o one.o p.o two.o\n" in text   # lenf.f: the caller's reference
    assert "NOTE" not in out.getvalue()


def test_include_rules_are_transitive_and_external_includes_are_dropped(tmp_path):
    write_tree(tmp_path, {
        "p.f": "      program p\n      include 'a.h'\n      include 'mpif.h'\n      end\n",
        "q.f": "      subroutine q\n      include 'b.h'\n      end\n",
        "a.h": "      include 'b.h'\n",
        "b.h": "      integer nb\n",
    })
    text = fd.SourceTree(str(tmp_path)).dependencies(["p"], out=io.StringIO())
    assert text.endswith("\n\np: p.o\n\np.o: a.h\n\np.o q.o: b.h\n\n")
    # the include of mpif.h in p classifies p as an MPI object; q, which
    # only mentions the name, is serial
    assert "MPI_OBJECTS_ALL := p.o\nSERIAL_OBJECTS_ALL := q.o\n" in text


def test_object_classes_come_from_statements_not_text(tmp_path):
    """A comment, a trailing comment, a character literal and a
    look-alike name never classify; a spliced include file does."""
    write_tree(tmp_path, {
        "real.f": "      subroutine real_one\n      include 'mpif.h'\n      end\n",
        "viah.f": "      subroutine via_h\n      include 'par.h'\n      end\n",
        "par.h": "      include 'mpif.h'\n",
        "cmt.f": ("      subroutine cmt\n"
                  "c     include 'mpif.h'\n"
                  "      x = 1 ! include 'mpif.h'\n"
                  "      print *, \"include 'mpif.h'\"\n"
                  "      include 'mympif.h'\n"
                  "      end\n"),
        "mympif.h": "      integer mine\n",
        "upper.f": "      subroutine upper\n      INCLUDE \"MPIF.H\"\n      end\n",
        "cpp.f": "      subroutine cpp_form\n#include \"mpif.h\"\n      end\n",
        "cppc.f": "      subroutine cpp_comment\n#ifdef DEBUG\n#endif\n      end\n",
        "cppb.f": "      x = a +\n  #include <mpif.h>\n     &    b\n",
        "iface.f": ("      subroutine in_iface\n      interface\n      subroutine q( comm )\n"
                    "      include 'mpif.h'\n      end subroutine\n      end interface\n      end\n"),
        "named.f": "      character*8 includes\n      includes = 'mpif.h'\n      end\n",
    })
    tree = fd.SourceTree(str(tmp_path))
    text = tree.dependencies(["real"], out=io.StringIO())
    assert "MPI_OBJECTS_ALL := cpp.o cppb.o iface.o real.o upper.o viah.o\n" \
           "SERIAL_OBJECTS_ALL := cmt.o cppc.o named.o\n" in text
    # the cpp directive with leading blanks is a directive, not a continuation
    assert [x.code for x in tree.files["cppb.f"].statements] == ["x = a +", "include ''", "b"]


def test_sorting_is_codepoint_order_under_any_locale(monkeypatch):
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    assert sorted(["ion_potential.o", "iono_band.o"]) == ["ion_potential.o", "iono_band.o"]
    assert sorted(["layout_calib.o", "layout_calib_meter.o"]) == \
        ["layout_calib.o", "layout_calib_meter.o"]
    assert not hasattr(fd, "init_collation")


def test_lexer_literal_continued_across_lines():
    text = ("      write(6,'(a,i1,a,\n"
            "     &         1pe10.3)') 'x', n, f( 1 )\n"
            "      s = 'abc\n"
            "     &def' // g( 2 )\n"
            "      t = \"q\"\"r\" ! comment\n")
    st = fd.lex(text)
    assert [x.code for x in st] == ["write(6,'') '', n, f( 1 )", "s = '' // g( 2 )",
                                    "t = ''"]
    assert st[0].literals == ["(a,i1,a,         1pe10.3)", "x"]
    assert st[1].literals == ["abcdef"]
    assert st[2].literals == ['q""r']


@pytest.mark.parametrize("stmt, expect", [
    ("target = f( 1 )", True),
    ("value(i+j-1) = 0.0", True),
    ("end = max_rec", True),
    ("p%data(1) = 2", True),
    ("s(2:3) = ''", True),
    ("x = y == z", True),
    ("real :: x = 1.0", False),
    ("parameter( n = 10 )", False),
    ("data x /1/", False),
    ("do i = 1, n", False),
    ("if ( x ) y = 1", False),
    ("pointer ( p, a(n) )", False),
    ("a => b", False),
    ("integer function_count", False),
])
def test_is_assignment(stmt, expect):
    assert fd.is_assignment(stmt) is expect


def test_keyword_named_variables_keep_their_references(tmp_path):
    write_tree(tmp_path, {
        "p.f": ("      program p\n"
                "      real target, q, value(3), wfun\n"
                "      target = wfun( 1 )\n"
                "      value(2) = wfun( 2 )\n"
                "      end = wfun( 3 )\n"
                "      q = wfun( 4 )\n"
                "      end\n"),
        "wfun.f": "      real function wfun( i )\n      wfun = i\n      end\n",
    })
    tree = fd.SourceTree(str(tmp_path))
    assert tree.files["p.f"].function_refs == ["wfun"]
    assert "wfun" not in tree.files["p.f"].scopes[1]
    order, _ = tree.call_tree("p")
    assert order == ["p.f", "wfun.f"]


def test_include_is_spliced_at_every_include_statement(tmp_path):
    """A header included by two units of one source declares its arrays in
    both; the cycle guard is per include chain, not per file."""
    write_tree(tmp_path, {
        "p.f": ("      program p\n      include 'decl.h'\n      wk(1) = 1.0\n      end\n"
                "      subroutine s\n      include 'decl.h'\n      wk(2) = 2.0\n      end\n"),
        "decl.h": "      real wk(10)\n      common /w/ wk\n",
        "wk.f": "      real function wk( i )\n      wk = i\n      end\n",
        "loop.h": "      include 'loop.h'\n      integer looped(2)\n",
        "q.f": "      program q\n      include 'loop.h'\n      looped(1) = 1\n      end\n",
    })
    tree = fd.SourceTree(str(tmp_path))
    assert tree.files["p.f"].function_refs == []
    text = tree.dependencies(["p", "q"], out=io.StringIO())
    assert "\n\np: p.o\n\nq: q.o\n" in text
    assert "p.o: decl.h" in text and "q.o: loop.h" in text


def test_a_stray_end_in_an_include_cannot_desynchronize_the_scopes(tmp_path):
    write_tree(tmp_path, {
        "p.f": "      program p\n      include 'bad.h'\n      x = f( 1 )\n      end\n",
        "bad.h": "      end\n      end\n",
        "f.f": "      function f( i )\n      f = i\n      end\n",
    })
    tree = fd.SourceTree(str(tmp_path))
    assert tree.files["p.f"].function_refs == ["f"]


def test_library_lists_name_only_what_the_installation_provides():
    assert fd.LIBRARY_PREFIXES == ("mpi_", "random_", "ieee_")
    assert "decomp_2d" not in fd.LIBRARY_MODULES


# --------------------------------------------------------------------------
# Sources in directories: the engine and the Makefile read a tree whose
# sources lie one or two levels below its top exactly as the flat tree.

# FIXTURE spread over directories at depth 1 and 2 (hdr.h and inner.h in
# separate directories, multi.f two levels down).
LAYERED = {"prog.f": "a", "hdr.h": "h", "inner.h": "b/c", "multi.f": "b/c",
           "alpha.f": "a", "spliced.f": "b"}


def layered_tree(root, files, where):
    """FILES written under ROOT, each in the directory WHERE names ('b'
    for any name WHERE does not list)."""
    for name, text in files.items():
        d = os.path.join(str(root), where.get(name, "b"))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w") as fh:
            fh.write(text)


def test_a_tree_in_directories_gives_the_flat_output(tmp_path):
    layered_tree(tmp_path, FIXTURE, LAYERED)
    out = io.StringIO()
    tree = fd.SourceTree(str(tmp_path))
    assert tree.dependencies(["prog", "prog2", "lone"], out=out) == EXPECTED_MAKE
    assert out.getvalue() == EXPECTED_STDOUT
    assert tree.call_tree("prog")[0] == EXPECTED_ORDER
    assert tree.paths["multi.f"] == "b/c/multi.f"
    assert tree.paths["prog.f"] == "a/prog.f" and tree.paths["hdr.h"] == "h/hdr.h"
    assert fd.source_paths(str(tmp_path)) == tree.paths


def _layout_error(tmp_path, paths):
    for p in paths:
        full = os.path.join(str(tmp_path), p)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write("      subroutine s\n      end\n")
    with pytest.raises(fd.DependencyError) as e:
        fd.SourceTree(str(tmp_path))
    return str(e.value)


@pytest.mark.parametrize("paths, words", [
    (["a/x.f", "b/x.f"], ["base name present twice", "a/x.f", "b/x.f"]),
    (["a/X.f", "b/c/x.f"], ["base name present twice", "a/X.f", "b/c/x.f"]),
    (["a/y.f", "z.f"], ["at the top of src/", "z.f", "git mv"]),
    (["a/y.f", "z.h"], ["at the top of src/", "z.h"]),
    (["a/y.f", "a/build_flags.h"], ["generated file in a source directory",
                                    "a/build_flags.h"]),
    (["a/y.f", "a/y.o"], ["build product(s) in a source directory", "a/y.o"]),
    (["a/b/y.f", "a/b/m.mod"], ["build product(s) in a source directory",
                                "a/b/m.mod"]),
])
def test_the_engine_refuses_an_ambiguous_layout(tmp_path, paths, words):
    msg = _layout_error(tmp_path, paths)
    for w in words:
        assert w in msg, msg


def test_the_engine_admits_what_the_build_admits(tmp_path):
    """The generated build_flags.h at the top of a tree in directories, a
    product in a directory that holds no source, a flat tree with its
    products, and the files the walk does not reach."""
    for p in ("a/y.f", "build_flags.h", "R/i385/out.o", ".hidden/q.f",
              "__pycache__/q.f", "a/b/c/q.f"):
        full = os.path.join(str(tmp_path), p)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write("      subroutine %s\n      end\n" % os.path.basename(p)[0])
    os.symlink("a", str(tmp_path / "link"))
    assert fd.source_paths(str(tmp_path)) == {"y.f": "a/y.f",
                                              "build_flags.h": "build_flags.h"}
    flat = tmp_path / "flat"
    flat.mkdir()
    write_tree(flat, {"x.f": "      end\n", "x.o": "", "x.mod": ""})
    assert fd.source_paths(str(flat)) == {"x.f": "x.f"}


# The Makefile on a copied tree: stub compilers that require the source
# named after -c in the directory they run in and write the file named
# after -o, so a recipe that compiles anything but the base name inside
# the source's directory, or writes anywhere but the top, fails here.
STUB_COMPILER = """\
#!/bin/sh
src=; out=; prev=
for a in "$@"; do
  case "$prev" in -c) src=$a;; -o) out=$a;; esac
  prev=$a
done
[ -f "$src" ] || { echo "stub: no $src in $(pwd)" >&2; exit 1; }
echo "$(basename "$0") $(pwd) $src $out" >> "%s"
touch "$out"
"""


def make_tree(root, deps, files, stubs=False):
    """A copy of the Makefile in ROOT with DEPS as dependencies.make and
    FILES (path -> text) below it; with STUBS, gfortran and mpif90 are stub
    compilers that log to ROOT/LOG.  Returns the environment for make."""
    root = str(root)
    shutil.copy(os.path.join(SRC, "Makefile"), os.path.join(root, "Makefile"))
    fc, mpifc = "gfortran", "mpif90"
    if stubs:
        bindir = os.path.join(root, ".bin")
        os.makedirs(bindir)
        for name in ("gfortran", "mpif90"):
            p = os.path.join(bindir, name)
            with open(p, "w") as fh:
                fh.write(STUB_COMPILER % os.path.join(root, "LOG"))
            os.chmod(p, 0o755)
        fc, mpifc = os.path.join(bindir, "gfortran"), os.path.join(bindir, "mpif90")
    spec = ("FC      = %s\nMPIFC   = %s\nFFLAGS  = -O1\nLDFLAGS = \n" % (fc, mpifc))
    files = dict(files)
    files.update({"compiler.spec": spec, "compiler.opt": spec,
                  "compiler.debug": "FFLAGS = -g -D DEBUG\n",
                  "dependencies.make": deps})
    for p, text in files.items():
        full = os.path.join(root, p)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(text)
    return dict(os.environ)


def run_make(root, *args):
    r = subprocess.run(["make"] + list(args), cwd=str(root),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stdout.decode(), r.stderr.decode()


LAYERED_DEPS = ("MPI_OBJECTS_ALL := known.o ipot_band_kernels.o\n"
                "SERIAL_OBJECTS_ALL := other.o imex_krylov_diffusion.o\n\n"
                "known.o: hdr.h\n\n")
LAYERED_FILES = {"a/known.f": "      subroutine known\n      end\n",
                 "b/sub/other.f": "      subroutine other\n      end\n",
                 "h/hdr.h": "      real x\n",
                 "a/ipot_band_kernels.f": "      subroutine k\n      end\n",
                 "b/sub/imex_krylov_diffusion.f": "      subroutine d\n      end\n"}


def test_a_tree_in_directories_compiles_each_source_in_its_directory(tmp_path):
    if shutil.which("make") is None:
        pytest.skip("make is not available")
    dry, real = tmp_path / "dry", tmp_path / "real"
    dry.mkdir()
    real.mkdir()
    make_tree(dry, LAYERED_DEPS, LAYERED_FILES)
    rc, out, err = run_make(dry, "-n", "known.o", "other.o")
    assert rc == 0, err
    assert out.split("\n")[:2] == [
        "cd a && mpif90 -O1 -c known.f -I.. -I../h -J.. -o ../known.o",
        "cd b/sub && gfortran -O1 -c other.f -I../.. -I../../h -J../.. -o ../../other.o"]
    rc, out, err = run_make(dry, "-n", "ipot_band_kernels.o", "imex_krylov_diffusion.o")
    assert rc == 0 and "overriding recipe" not in err, err
    assert "cd a && gfortran -O3 " in out and "cd b/sub && mpif90 -O3 " in out
    assert "-c ipot_band_kernels.f -I.. -I../h -J.. -o ../ipot_band_kernels.o" in out
    # a real make with stub compilers: each object lands at the top and
    # nothing is written in a source directory
    make_tree(real, LAYERED_DEPS, LAYERED_FILES, stubs=True)
    rc, out, err = run_make(real, "known.o", "other.o", "ipot_band_kernels.o",
                            "imex_krylov_diffusion.o")
    assert rc == 0, out + err
    log = open(str(real / "LOG")).read().split("\n")
    assert "mpif90 %s known.f ../known.o" % (real / "a") in log
    assert "gfortran %s other.f ../../other.o" % (real / "b" / "sub") in log
    for o in ("known.o", "other.o", "ipot_band_kernels.o", "imex_krylov_diffusion.o"):
        assert (real / o).exists()
    assert [f for d in ("a", "b", "b/sub", "h") for f in os.listdir(str(real / d))
            if not f.endswith((".f", ".h")) and f != "sub"] == []


@pytest.mark.parametrize("plant, words", [
    ({"b/known.f": "      end\n"}, ["BASE NAME PRESENT TWICE: a/known.f b/known.f"]),
    ({"b/Known.f": "      end\n"}, ["BASE NAME PRESENT TWICE: a/known.f b/Known.f"]),
    ({"zz.f": "      end\n"}, ["SOURCE(S) AT THE TOP OF src/: zz.f", "git mv"]),
    ({"a/known.o": ""}, ["BUILD PRODUCT(S) IN A SOURCE DIRECTORY: a/known.o"]),
    ({"b/sub/other.mod": ""}, ["BUILD PRODUCT(S) IN A SOURCE DIRECTORY: b/sub/other.mod"]),
    ({"h/build_flags.h": ""}, ["GENERATED FILE IN A SOURCE DIRECTORY: h/build_flags.h"]),
])
def test_the_layout_guards_stop_the_parse(tmp_path, plant, words):
    """Every goal stops at parse time, `make clean` included, naming the
    file; the remedy is in the message."""
    if shutil.which("make") is None:
        pytest.skip("make is not available")
    files = dict(LAYERED_FILES)
    files.update(plant)
    make_tree(tmp_path, LAYERED_DEPS, files)
    for goal in ("known.o", "clean"):
        rc, _out, err = run_make(tmp_path, "-n", goal)
        assert rc != 0
        for w in words:
            assert w in err, err


def test_the_layout_guards_pass_the_admitted_files(tmp_path):
    """The generated build_flags.h and the products at the top of a tree in
    directories parse; so does a flat tree with no directory, whose
    sources compile at the top by the same recipe."""
    if shutil.which("make") is None:
        pytest.skip("make is not available")
    layered, flat = tmp_path / "layered", tmp_path / "flat"
    layered.mkdir()
    flat.mkdir()
    files = dict(LAYERED_FILES)
    files.update({"build_flags.h": "", "known.o": "", "known.mod": ""})
    make_tree(layered, LAYERED_DEPS, files)
    rc, _out, err = run_make(layered, "-n", "other.o")
    assert rc == 0, err
    make_tree(flat, "MPI_OBJECTS_ALL := known.o\nSERIAL_OBJECTS_ALL := other.o\n\n"
                    "known.o: hdr.h\n\n",
              {"known.f": "      subroutine known\n      end\n",
               "other.f": "      subroutine other\n      end\n",
               "hdr.h": "      real x\n", "build_flags.h": ""})
    rc, out, err = run_make(flat, "-n", "known.o", "other.o")
    assert rc == 0, err
    for word in ("AT THE TOP", "PRESENT TWICE", "IN A SOURCE DIRECTORY"):
        assert word not in err, err
    lines = [" ".join(l.split()) for l in out.split("\n")[:2]]
    assert lines == ["cd . && mpif90 -O1 -c known.f -I. -J. -o ./known.o",
                     "cd . && gfortran -O1 -c other.f -I. -J. -o ./other.o"]


def test_the_module_directory_option_follows_the_compiler(tmp_path):
    """The option that names the directory of the module files is -J<dir>
    for gfortran and '-module <dir>' for the Intel and PGI compilers, read
    from the serial compiler of compiler.spec; MODDIR on the command line
    takes its place."""
    if shutil.which("make") is None:
        pytest.skip("make is not available")
    make_tree(tmp_path, LAYERED_DEPS, LAYERED_FILES)
    rc, out, err = run_make(tmp_path, "-n", "known.o", "other.o")
    assert rc == 0, err
    assert "-I.. -I../h -J.. -o ../known.o" in out
    for fc in ("ifort", "pgif90"):
        spec = "FC      = %s\nMPIFC   = mpif90\nFFLAGS  = -O1\nLDFLAGS = \n" % fc
        for name in ("compiler.spec", "compiler.opt"):
            with open(str(tmp_path / name), "w") as fh:
                fh.write(spec)
        rc, out, err = run_make(tmp_path, "-n", "known.o", "other.o")
        assert rc == 0, err
        assert out.split("\n")[:2] == [
            "cd a && mpif90 -O1 -c known.f -I.. -I../h -module .. -o ../known.o",
            "cd b/sub && %s -O1 -c other.f -I../.. -I../../h -module ../.. -o ../../other.o"
            % fc]
        rc, out, err = run_make(tmp_path, "-n", "MODDIR=-J", "other.o")
        assert rc == 0, err
        assert "-I../../h -J../.. -o ../../other.o" in out


def test_the_generated_header_is_rebuilt_where_it_lies(tmp_path):
    """A label table newer than the header runs syncHeader, the header in
    its directory is the file remade (GPATH), and the module's users
    recompile in the same make; no globals.f appears at the top."""
    if shutil.which("make") is None:
        pytest.skip("make is not available")
    deps = ("MPI_OBJECTS_ALL := \nSERIAL_OBJECTS_ALL := globals.o set_labels.o u.o\n\n"
            "u.o: globals.o\n\n")
    make_tree(tmp_path, deps, {
        "core/globals.f": "      module globals\n      end module globals\n",
        "core/set_labels.f": "      subroutine set_labels\n      end\n",
        "a/u.f": "      subroutine u\n      use globals\n      end\n",
        "syncHeader": "#!/bin/sh\n[ \"$1\" = --check ] && exit 0\n"
                      "echo 'c     regenerated' >> core/globals.f\n"}, stubs=True)
    os.chmod(str(tmp_path / "syncHeader"), 0o755)
    past = os.path.getmtime(str(tmp_path / "Makefile")) - 1000
    for p in ("core/set_labels.f", "syncHeader", "core/globals.f", "a/u.f",
              "Makefile", "compiler.spec", "dependencies.make"):
        os.utime(str(tmp_path / p), (past, past))
    rc, out, err = run_make(tmp_path, "u.o")
    assert rc == 0, out + err
    assert "./syncHeader\n" not in out
    for o in ("globals.o", "u.o"):
        os.utime(str(tmp_path / o), (past + 100, past + 100))
    os.utime(str(tmp_path / "core/set_labels.f"), (past + 200, past + 200))
    os.remove(str(tmp_path / "LOG"))
    rc, out, err = run_make(tmp_path, "u.o")
    assert rc == 0, out + err
    lines = out.split("\n")
    assert lines[0] == "./syncHeader"
    assert any(l.startswith("cd core && ") and " -c globals.f " in l for l in lines)
    assert any(l.startswith("cd a && ") and " -c u.f " in l for l in lines)
    assert open(str(tmp_path / "core/globals.f")).read().endswith("c     regenerated\n")
    assert not (tmp_path / "globals.f").exists()
    log = open(str(tmp_path / "LOG")).read()
    assert "globals.f ../globals.o" in log and "u.f ../u.o" in log


def test_the_two_walkers_and_git_agree_on_the_tree():
    """The engine's walk, the shared locator of skill/warmx/scripts and the
    index of git name the same sources at the same paths (the generated
    build_flags.h aside), and the tree holds its sources in directories."""
    sys.path.insert(0, os.path.join(REPO, "skill", "warmx", "scripts"))
    try:
        import src_tree
    finally:
        sys.path.pop(0)
    engine = dict(fd.source_paths(SRC))
    engine.pop("build_flags.h", None)
    locator = dict((n, os.path.relpath(p, SRC).replace(os.sep, "/"))
                   for n, p in src_tree.index(SRC, refresh=True).items()
                   if n != "build_flags.h")
    assert engine == locator
    ls = subprocess.run(["git", "ls-files", "--", "src/*.f", "src/*.h"], cwd=REPO,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if ls.returncode != 0 or not ls.stdout:
        pytest.skip("not a git checkout")
    tracked = [p[len("src/"):] for p in ls.stdout.decode().split()]
    assert sorted(tracked) == sorted(engine.values())
    assert len(set(os.path.basename(p).lower() for p in tracked)) == len(tracked)
    assert all("/" in p for p in tracked)
    assert {"globals.f", "set_labels.f", "warmx.f", "grid_hdr.h",
            "interface.h"} <= set(engine)


# --------------------------------------------------------------------------
# The interpreter floor and the ignore contract.

TOOLS = ("fortran_deps.py", "configure", "syncHeader")


def test_the_tools_parse_under_the_python_36_grammar():
    """The compute nodes carry the operating-system python 3.6; every tool
    must parse under that grammar (no walrus, no positional-only markers,
    no f-string debugging forms)."""
    for tool in TOOLS:
        src = open(os.path.join(REPO, "config", tool)).read()
        ast.parse(src, filename=tool, feature_version=(3, 6))


def test_the_engine_agrees_with_the_path_python3_when_it_is_another_interpreter():
    """When the python3 of the PATH is not the one running pytest (the
    site's OS 3.6.8 against the venv's 3.11), the closure it computes for
    warmx must equal this process's."""
    other = shutil.which("python3")
    if other is None or os.path.realpath(other) == os.path.realpath(sys.executable):
        pytest.skip("no second python3 on the PATH")
    r = subprocess.run([other, os.path.join(REPO, "config", "fortran_deps.py"),
                        "tree", "-q", "warmx"], cwd=SRC,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stderr.decode()
    order, _ = fd.SourceTree(SRC).call_tree("warmx")
    assert r.stdout.decode().split() == order


def test_no_tracked_file_is_ignored():
    """The src/ whitelist of .gitignore admits every tracked kind of file:
    the ignore rules and the index never disagree about a path."""
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    ls = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, stdout=subprocess.PIPE)
    if ls.returncode != 0 or not ls.stdout:
        pytest.skip("not a git checkout")
    r = subprocess.run(["git", "check-ignore", "--no-index", "--stdin", "-z"],
                       cwd=REPO, input=ls.stdout, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    ignored = [p for p in r.stdout.decode().split("\0") if p]
    assert ignored == [], ignored
