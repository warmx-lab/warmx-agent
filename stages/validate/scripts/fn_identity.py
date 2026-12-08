#!/usr/bin/env python3
"""fn_identity.py -- static arm-provenance and function-identity decider.

Settles "OLD and NEW differ in code I did not touch" from the linked
binaries in seconds, without ordering a run (the issue #58 close-out
tool; see skill/stages/validate/SKILL.md, "Arm provenance and reading a
difference").

Modes
-----
  fn_identity.py [--only NAME[,NAME...]] A.bin B.bin [NAME ...]
      Lists every function whose object text differs between the two
      programs in a way that can change what it computes: another callee,
      another immediate or displacement, another absolute, indexed or
      rip-relative address, another referenced constant, or another
      initial value of an initialized object it names.  An address that
      moved only because the link placed an unchanged callee, global or
      constant elsewhere reads equal by its symbol.  Extra NAMEs print
      the differing instructions of those functions and, for a function
      of the neighbour list (below), each instruction that passes a
      constant whose 8 bytes differ with the next call.  --only reads the
      named functions alone, each disassembled over its symbol (seconds,
      on a login node); its anonymous constants are bounded by the
      references of those functions alone, so a constant can read longer
      than in the whole reading (the whole reading is the record).

      The reading.  A function extends from its ELF symbol over the
      symbol's size (issue #1037, item 5); a symbol of size 0 extends to
      the next label less the run of no-operations after its last ret or
      jmp, the alignment of the next function (strip_trailing_padding).
      An annotation marker (a label named .annobin_*, which the annobin
      compiler plugin leaves in some hosts' start-up objects) is no
      function and no object: it is left out of the symbol tables and of
      the disassembly's block headers, so the bytes it labels stay with
      the function before it, and a program reads the same whether or not
      its host objects carry markers.
      The compiler's numbering of local symbols (hc.44, f_.constprop.0,
      an internal procedure) is read as '.#', so a renumbering is no
      difference; functions that share a name so read are paired by
      equal bodies.  Each instruction compares its mnemonic and registers
      as text, and reads every number in it as follows.
        * A direct call or jump target: the function entered and the
          offset (SELF+offset inside the function itself; a PLT entry by
          its imported name).
        * An address in .data or .bss (a non-PIE absolute or indexed
          address, a rip-relative target): the symbol whose extent holds
          it and the offset; for an indexed, arithmetic or address-taking
          use also the next symbol less the distance and the previous
          symbol's end plus the distance (an array's base or end address
          outside the array), equal when one reading is equal.  A named
          initialized object's content is compared as well.  An indexed
          operand (one with an index or base register) also serves every
          object after its address that it lies before by no more than
          that object's size: gfortran addresses a(i) of a static array
          from the array less the offset of its first element (one element
          for a 1-based vector), which lands in a gap, inside the object
          before, at the start of a scalar laid just before the array, or
          before two small objects; the content of each object it serves
          is compared as well (served()).
        * An address in .rodata: a named object by name, offset and
          content, with the objects an indexed operand serves as above; an
          anonymous constant by its content alone (and the content of the
          objects an indexed operand serves): the bytes
          the instruction loads (the width of its mnemonic and register);
          else a text (four or more printable bytes before a NUL), equal
          when it reads equal to its NUL, or to the first address inside
          it that an operand names directly (an immediate, a rip-relative
          target, a direct memory operand) or a data word references,
          where both programs have such an address; an index base starts
          no constant.  A C string ends at its NUL,
          and the linker merges a shorter string into its tail; a Fortran
          character constant has its length in the instruction, and
          gfortran 8 lays such constants end to end with no NUL;
          else (an address taken, an indexed table) the bytes up to the
          next address an instruction or a data word references or the
          next symbol, at most 4096, trailing zero bytes left out.  An
          aligned word of a content that is an address is equal by its
          symbol or by its value.  A constant whose address is taken,
          other than a text, at an address aligned at 4 (a 4-byte integer
          or real constant), that extends 4 bytes or more to the next
          bound also keeps the 8 bytes at that address (WIDE_READ, read
          below), unless its consumer reads no wider (narrow_uses(): an
          address stored with its length 8 bytes above it, libgfortran's
          format and format_len; an argument register that a libgfortran
          routine is the next call to receive); a shorter extent is a
          constant of one to three bytes.
        * An immediate equal to the start of a function: that function;
          a .got slot: the symbol it relocates.
        * Any other number (an immediate, a displacement from a register,
          a shift count, every number of a PIE image that is not
          rip-relative): its value.
      Initialized objects (.data, .rodata, .tdata) that one name denotes
      in both programs are compared by content (an address word equal by
      its symbol or its value) and listed when they differ, with the
      functions that name them; objects of shared local names (A.#, n.#)
      are compared where a function names them.

      Listed apart from the differing functions: a function whose only
      differences are source line numbers (the line of an I/O statement,
      the immediate stored 8 bytes above the stored source file name in
      libgfortran's st_parameter_common, the name stored by an immediate
      or from a register an immediate or a lea loaded with it and that no
      instruction or call has changed since, and "line N" in a run-time
      message string), which move with any edit above them in the file;
      and the C run-time glue and the linker's PLT stubs, which are not
      compiled from the source.  Listed apart as well, and not counted
      as identical: a function that reads equal while the 8 bytes at a
      constant whose address it takes differ (a 4-byte integer literal
      beside a constant that changed).  Through an implicit interface,
      which the build's -fallow-argument-mismatch admits, a callee whose
      dummy is 8 bytes wide (integer(8), a real under -fdefault-real-8)
      reads the neighbour, a value that changed; with an explicit
      interface, or a dummy as wide as the constant, only the layout
      changed.  The reader reads the callee's dummy at each call that
      passes such a constant.  Each differing function carries its
      reasons, read over the common prefix and suffix of the two bodies:
      code (the instruction sequence, an insertion, or a branch inside
      the function), callee, address, operand (an immediate or
      displacement value), constant, data, line, and neighbour (it also
      holds such a constant).

      Listed as changed (what a landing's reach, a closure or a deletion
      reading is held to): the differing functions, and a function of the
      neighbour list whose callee's dummy, at the call its detail shows,
      is wider than the constant.  The line-number list is not: an edit
      above a routine in its file moves the routine's line numbers, so a
      routine outside the edited files does not belong in it.  The
      functions that name a changed data object are in the differing
      list.

      Residual false positives (listed though nothing that runs changed):
      an integer immediate or displacement that falls inside a data, bss
      or rodata object, or equals a function's start, when the layout
      there moves; an array base address two or more objects outside its
      array when an object between them changes; an indexed operand when
      an object its base can serve, other than the array it reads,
      changes: the object in or at whose start the base lies (or the
      bytes from the base of an anonymous constant there), or an object
      after the base no farther from it than its own size (every such
      object is read, since a base inside or at the start of an array
      serves it under a lower bound of 0 or less or a folded index
      constant); an anonymous constant
      read to the next reference (an address taken, or a text whose
      reading to its NUL differs) when an object after it that no
      instruction read references changes; under --only, any anonymous
      constant read past an object that only other functions reference;
      a PIE image's jump tables and the address words of its initialized
      data (read by value).  The neighbour list holds, besides the
      callees that read wider, an address word after the constant whose
      target moved (its bytes are compared as bytes), and a character
      constant of one to three characters with its NUL at an address
      aligned at 4 passed to a program routine (whose length is a call
      argument the tool does not pair).  Residual false
      negatives (a
      change not listed): an address that names another object which the
      new link places exactly where the old one lay relative to the
      neighbour symbols, and a word of a constant or object equal by
      value that names another object after such a move; the content of
      an anonymous object in a writable section (gfortran gives its
      static data symbols), of an anonymous constant past 4096 bytes or
      past a NUL that ends four or more printable bytes, and of data
      reached only through a pointer stored in data; an array whose index
      base lies before it by more than its size (a lower bound above its
      extent, as a(5:6); a folded index constant), or is loaded into a
      register by an immediate or a lea and indexed through it (gfortran
      folds a non-PIE base into the indexed operand, and a PIE program
      loads the array's start); a change of a text after an address
      inside it that another instruction names directly in the other
      program (a merged tail that changed alike): it is listed
      under the function that names that address only (under --only,
      not at all when that function is not read); a callee that reads
      more than 8 bytes at a constant passed by address, or past the end
      of a named constant object (a complex(8) or array dummy, a longer
      character), or wider than a 1- or 2-byte integer constant (read as
      a short character constant); two local statics of
      one name in one file (both read as name.#); an immediate stored to
      the frame slot of an I/O statement's line (read as a line number);
      a section no instruction reads as code or data (.eh_frame,
      .init_array order).

      Output: 'only in A/B: N [names]', '== differing functions (N) =='
      with one line per function ('name  n=a->b  diffcount=k  [reasons]',
      diffcount the count of differing positions, which also counts the
      shift after an insertion), then the line-number list, the data
      objects, the run-time glue and stubs, the neighbour list ('== equal
      but for the 8 bytes at a constant passed by address (N) =='), and
      last '== fully identical (...): N =='; under --only, first the
      names read and the names of --only neither program holds.  Exit 0
      when the reading completes (a name of --only that one program holds
      is listed under only in A/B), 2 when a program cannot be read or
      --only names no function of either.  The readings made before this form (immediates
      and displacements masked, call targets and absolute addresses not
      read) are reproduced by the tool of master ee75ae961.

  fn_identity.py --posture bin [bin ...]
      One-line build-posture probe per binary: .text size, libmvec
      _ZGV undefined-reference count, packed FP instruction count,
      %ymm reference count, sha1 prefix, mtime.  The DECIDER is
      zgv: the production -O1 posture reads zgv=0, while an
      -O3 build carries libmvec _ZGV references and a
      much larger .text (issue #146 mechanism / issue #58
      confound).  Since issue #245 configure emits -O1, so an -O3
      arm means a tree configured before that change, a hand-edited
      compiler.spec, or a deliberate measurement arm -- the probe
      says which posture, never why.  packed/ymm are CONTEXT and are expected nonzero
      on production binaries too -- the two deliberately scoped
      -O3 translation units contribute a stable count (327/46 at
      the 462eea1 milestone).

  fn_identity.py --bss A.bin B.bin
      Static-layout neighbor analysis: which .bss objects changed
      their predecessor/successor between the images -- the only
      layout relation an out-of-bounds read can observe (the issue
      #74 defect class).  Reports the changed set and the count
      outside the ion modules.

Read-only; stdlib only; runs under the OS python3 (3.6.8: no
subprocess capture_output); needs objdump, nm and readelf.
"""
import bisect, collections, hashlib, os, re, struct, subprocess, sys, time


def sh(cmd):
    return subprocess.run(cmd, stdout=subprocess.PIPE,
                          universal_newlines=True).stdout


def sections(binpath):
    secs = []
    for line in sh(['objdump', '-h', binpath]).splitlines():
        m = re.match(r'\s*\d+\s+(\S+)\s+([0-9a-f]+)\s+([0-9a-f]+)'
                     r'\s+([0-9a-f]+)\s+([0-9a-f]+)', line)
        if m:
            secs.append((m.group(1), int(m.group(3), 16),
                         int(m.group(2), 16), int(m.group(5), 16)))
    return secs


# the instruction prefixes objdump prints as words of their own before the
# mnemonic they modify (repz retq, bnd jmpq, data16 cs nopw ...)
PREFIXES = ('data16', 'cs', 'ds', 'es', 'ss', 'rep', 'repz', 'repnz',
            'bnd', 'notrack', 'lock')


def split_insn(mn, ops):
    """(prefix words, mnemonic, operand text) of one parsed instruction."""
    words = [mn] + ops.split()
    i = 0
    while i < len(words) - 1 and words[i] in PREFIXES:
        i += 1
    return words[:i], words[i], ' '.join(words[i + 1:])


def core_insn(mn, ops):
    """The mnemonic and operand text of one parsed instruction with its
    prefix words removed."""
    return split_insn(mn, ops)[1:]


def is_padding(mn, ops):
    """A no-operation form the assembler emits as alignment padding: the
    nop family (nop, nopl, nopw, ...) and the two-byte xchg %ax,%ax."""
    core, rest = core_insn(mn, ops)
    return core.startswith('nop') or (core == 'xchg'
                                      and rest == '%ax,%ax')


def is_final_transfer(mn, ops):
    """A control transfer after which the function's code does not fall
    through: a return or an unconditional jump."""
    core, _ = core_insn(mn, ops)
    return core in ('ret', 'retq', 'retl', 'jmp', 'jmpq')


def strip_trailing_padding(insns):
    """The function's instructions (tuples whose first two items are the
    mnemonic and the operand text) without the alignment padding after its
    last return or unconditional jump: the run is dropped only when every
    instruction after that transfer is a no-operation form; otherwise, and
    for a function with no such transfer, the list is returned whole.
    Applied to a symbol of size 0 (a sized symbol is bounded by its size)."""
    last = None
    for i, ins in enumerate(insns):
        if is_final_transfer(ins[0], ins[1]):
            last = i
    if last is None:
        return list(insns)
    tail = insns[last + 1:]
    if tail and all(is_padding(x[0], x[1]) for x in tail):
        return list(insns[:last + 1])
    return list(insns)


# ---------------------------------------------------------------- the image
CODE_SECS = ('.init', '.fini', '.text')
# the C run-time's start-up and tear-down glue, linked from the host's crt
# objects, not compiled from the source (#948 comment 7088099511)
CRT = frozenset(('_start', '_dl_relocate_static_pie', '__libc_csu_init',
                 '__libc_csu_fini', 'deregister_tm_clones',
                 'register_tm_clones', '__do_global_dtors_aux',
                 'frame_dummy', '_init', '_fini'))
# the name prefix of the annotation markers the annobin compiler plugin leaves
# in a host's objects (local labels with no type and size 0): no code, no data
MARKER = '.annobin_'
FUNC_TYPES = 'TtWwi'
OBJ_TYPES = 'DdRrBbVvGgSsu'
LOCALNUM = re.compile(r'\.\d+\b')
FNRE = re.compile(r'^([0-9a-f]+) <([^>]+)>:')
INSRE = re.compile(r'^\s+([0-9a-f]+):\s+(\S+)\s*(.*)$')
SECRE = re.compile(r'^Disassembly of section (\S+):')
BRANCH = re.compile(r'^([0-9a-f]+) <([^>]*)>$')
NUM = re.compile(r'(\$?)(-?)0x([0-9a-f]+)(\([^)]*\))?')
CMT = re.compile(r'(?:0x)?([0-9a-f]+)')
MEMOP = re.compile(r'^(-?0x[0-9a-f]+)?\((%[a-z0-9]+)\)$')
ADDRMOV = ('mov', 'movq', 'movl', 'movabs', 'lea', 'push', 'pushq')
FORTRAN_FILE = re.compile(br'\.(f|f90|f95|f03|f08|for|ftn|F|F90|F95|F03|F08)$')
LINE_TEXT = re.compile(br'line \d+')
ANON_CAP = 4096
# the widest scalar a dummy argument of the build reads at an address it is
# passed: integer(8), and real by -fdefault-real-8
WIDE_READ = 8
# the address-taking uses of an immediate or rip-relative operand
ADDR_TAKEN = ('imm_mov', 'rip_lea')
# the uses whose value can lie outside the object it addresses (an array's base
# or end): an indexed operand, address arithmetic, an address loaded or taken
BASE_USES = ('mem_indexed', 'imm_arith', 'imm_mov', 'rip_lea')
# a 4-byte integer or real constant is aligned at 4 (the x86-64 ABI)
NUMERIC_ALIGN = 4
# the general registers by family: those a call may change (System V AMD64), and
# those that pass the first six integer arguments
CALL_CLOBBERED = ('ax', 'cx', 'dx', 'si', 'di', 'r8', 'r9', 'r10', 'r11')
ARG_REGS = frozenset(('di', 'si', 'dx', 'cx', 'r8', 'r9'))
# instructions that write general registers they do not name
IMPLICIT_WRITES = {'cltq': ('ax',), 'cwtl': ('ax',), 'cbtw': ('ax',),
                   'cqto': ('dx',), 'cltd': ('dx',), 'cwtd': ('dx',),
                   'cpuid': ('ax', 'bx', 'cx', 'dx'), 'rdtsc': ('ax', 'dx'),
                   'syscall': ('ax', 'cx', 'r11')}
STRING_OPS = ('movsb', 'movsw', 'movsl', 'movsq', 'stos', 'lods', 'scas', 'cmps')


def norm(name):
    """A symbol name with the compiler's numbering of locals read as .#."""
    return LOCALNUM.sub('.#', name)


def is_marker(name):
    """name is an annotation marker (MARKER), a label that is no function and
    no object."""
    return name.startswith(MARKER)


def is_text(b):
    return all(32 <= c < 127 or c in (9, 10) for c in b)


def sec_kind(name):
    if name in CODE_SECS or name.startswith('.text') or name.startswith('.plt'):
        return 'code'
    if name.startswith('.rodata'):
        return 'rodata'
    if name.startswith('.bss') or name == '.tbss':
        return 'bss'
    if (name.startswith('.data') or name == '.tdata' or name in
            ('.got', '.got.plt', '.init_array', '.fini_array', '.dynamic')):
        return 'data'
    return None


def split_ops(s):
    """The operands of an operand text, split at the commas outside ()."""
    out, depth, cur = [], 0, ''
    for c in s:
        depth += (c == '(') - (c == ')')
        if c == ',' and depth == 0:
            out.append(cur)
            cur = ''
        else:
            cur += c
    if cur:
        out.append(cur)
    return out


# general registers: name -> (width in bytes, family)
GPR = {}
for _r in ('ax', 'bx', 'cx', 'dx', 'si', 'di', 'bp', 'sp'):
    GPR['r' + _r], GPR['e' + _r], GPR[_r] = (8, _r), (4, _r), (2, _r)
for _r in ('al', 'bl', 'cl', 'dl', 'ah', 'bh', 'ch', 'dh'):
    GPR[_r] = (1, _r[0] + 'x')
for _r in ('sil', 'dil', 'bpl', 'spl'):
    GPR[_r] = (1, _r[:2])
for _n in range(8, 16):
    _r = 'r%d' % _n
    GPR[_r], GPR[_r + 'd'], GPR[_r + 'w'] = (8, _r), (4, _r), (2, _r)
    GPR[_r + 'b'] = GPR[_r + 'l'] = (1, _r)
PACKED = ('movdqa', 'movdqu', 'lddqu', 'pxor', 'por', 'pand', 'pandn')


def access_width(core, args):
    """The bytes an instruction reads at its memory operand, from its
    mnemonic and its register operands (outside the address), or None."""
    regs = re.findall(r'%([a-z0-9]+)', re.sub(r'\([^)]*\)', '', args))
    vec = [r for r in regs if r[1:3] == 'mm' and r[0] in 'xyz']
    c = core[1:] if core.startswith('v') and len(core) > 4 else core
    if c.startswith('movz') or (c.startswith('movs') and len(c) == 6):
        return {'b': 1, 'w': 2, 'l': 4}.get(c[4])
    if c.startswith('cvtsi2'):
        return {'l': 4, 'q': 8}.get(c[-1])
    if c.startswith('cvtss2') or c.startswith('cvttss2'):
        return 4
    if c.startswith('cvtsd2') or c.startswith('cvttsd2'):
        return 8
    if c[:1] == 'f' and c[1:3] in ('ld', 'st', 'ad', 'mu', 'su', 'di',
                                   'co', 'il', 'is'):
        if c.startswith('fi'):
            return 8 if c.endswith('ll') else {'s': 2, 'l': 4}.get(c[-1])
        return {'s': 4, 'l': 8, 't': 10}.get(c[-1])
    if c in ('movq', 'movd') and vec:
        return 8 if c == 'movq' else 4
    if c in ('movhps', 'movlps', 'movhpd', 'movlpd', 'movddup'):
        return 8
    if c.endswith('ss'):
        return 4
    if c.endswith('sd') and (c != 'movsd' or vec):
        return 8
    if vec and (c.endswith('ps') or c.endswith('pd') or c in PACKED
                or c.startswith('p')):
        return {'x': 16, 'y': 32, 'z': 64}[vec[-1][0]]
    gp = [GPR[r][0] for r in regs if r in GPR]
    if gp:
        return gp[-1]
    if c[-1:] in ('b', 'w', 'l', 'q') and len(c) > 2:
        return {'b': 1, 'w': 2, 'l': 4, 'q': 8}[c[-1]]
    return None


class Image(object):
    """One linked program: its sections, symbols and .got relocations, and
    the reading of its functions (read())."""

    def __init__(self, path):
        self.path = path
        with open(path, 'rb') as f:
            self.data = f.read()
        if self.data[:4] != b'\x7fELF':
            raise ValueError('%s is not an ELF file' % path)
        self.exe = struct.unpack('<H', self.data[16:18])[0] == 2
        self.secs = sorted((v, v + s, n, o, sec_kind(n))
                           for n, v, s, o in sections(path)
                           if v and s and sec_kind(n))
        self.sstart = [t[0] for t in self.secs]
        self.symbols(sh(['nm', '-S', '-n', '--defined-only', path]))
        self.got = {}
        for ln in sh(['readelf', '-rW', path]).splitlines():
            p = ln.split()
            if len(p) >= 5 and re.match(r'^[0-9a-f]{6,}$', p[0]) \
                    and p[2].startswith('R_'):
                self.got[int(p[0], 16)] = p[4].split('@')[0]
        self.bounds, self.tbounds = [], []
        self.funcs_read = collections.OrderedDict()
        self.start_name = {}
        self.refs = collections.defaultdict(set)
        self._ckey = {}
        self._fname = {}

    def symbols(self, listing):
        """Form the function and object tables from an nm -S -n listing: a
        symbol of a type in FUNC_TYPES is a function, one of OBJ_TYPES and of
        size above 0 an object, one per address (_first_per_address()); an
        annotation marker (is_marker()) is neither."""
        fn, ob = [], []
        for ln in listing.splitlines():
            p = ln.split()
            try:
                if len(p) == 4:
                    a, z, t, n = int(p[0], 16), int(p[1], 16), p[2], p[3]
                elif len(p) == 3:
                    a, z, t, n = int(p[0], 16), 0, p[1], p[2]
                else:
                    continue
            except ValueError:
                continue
            if is_marker(n):
                continue
            if t in FUNC_TYPES:
                fn.append((a, z, n))
            elif t in OBJ_TYPES and z > 0:
                ob.append((a, z, n))
        self.funcs = self._first_per_address(fn)
        self.objs = self._first_per_address(ob)
        self.fstart = [t[0] for t in self.funcs]
        self.fstart_set = frozenset(self.fstart)
        self.ostart = [t[0] for t in self.objs]
        self.omax = max([t[1] for t in self.objs] or [0])
        self._served = {}

    @staticmethod
    def _first_per_address(syms):
        """One symbol per address, the largest (then the first by name)."""
        out = []
        for x in sorted(syms, key=lambda t: (t[0], -t[1], t[2])):
            if not out or out[-1][0] != x[0]:
                out.append(x)
        return out

    # ---- lookups
    def sec_at(self, v):
        i = bisect.bisect_right(self.sstart, v) - 1
        if i >= 0 and self.secs[i][0] <= v < self.secs[i][1]:
            return self.secs[i]
        return None

    def func_at(self, v):
        i = bisect.bisect_right(self.fstart, v) - 1
        if i >= 0:
            a, z, n = self.funcs[i]
            if a <= v < a + z or a == v:
                return self.funcs[i]
        return None

    def obj_at(self, v):
        i = bisect.bisect_right(self.ostart, v) - 1
        for j in range(i, max(i - 4, -1), -1):
            a, z, n = self.objs[j]
            if a <= v < a + z:
                return self.objs[j]
        return None

    def obj_next(self, v, sec):
        """The first object that starts after v in v's section."""
        i = bisect.bisect_right(self.ostart, v)
        if i < len(self.objs) and self.objs[i][0] < sec[1]:
            return self.objs[i]
        return None

    def obj_before(self, v, sec):
        """The last object of v's section that ends at or before v."""
        i = bisect.bisect_left(self.ostart, v) - 1
        for j in range(i, max(i - 4, -1), -1):
            a, z, n = self.objs[j]
            if a < sec[0]:
                break
            if a + z <= v:
                return self.objs[j]
        return None

    def served(self, v, use):
        """The objects an index base v serves besides the object that holds
        it, by address: for an indexed operand, every object that starts
        after v and that v lies before by no more than its size (gfortran
        addresses a(i) of a static array from a less the offset of its first
        element, one element for a 1-based vector, more under a lower bound
        above 1 or a folded index constant; the base can land at the start
        of a scalar laid just before the array, or before two small
        objects); else ().  An address loaded or taken is an object's start
        or a constant passed (gfortran folds a non-PIE base into the indexed
        operand)."""
        if use != 'mem_indexed':
            return ()
        r = self._served.get(v)
        if r is None:
            out, i = [], bisect.bisect_right(self.ostart, v)
            while i < len(self.objs) and self.objs[i][0] - v <= self.omax:
                if self.objs[i][0] - v <= self.objs[i][1]:
                    out.append(self.objs[i])
                i += 1
            r = self._served[v] = tuple(out)
        return r

    def serve(self, v, ns, cur):
        """The alternatives ('next', name, distance) and the content keys of
        the objects ns that an index base v serves, each named as read by the
        function at cur (data_diff() lists it among their readers)."""
        alts, keys = [], []
        for n in ns:
            alts.append(('next', norm(n[2]), n[0] - v))
            if cur is not None:
                self.refs[cur].add(norm(n[2]))
            k = self.okey(n)
            if k is not None:
                keys.append(k)
        return alts, keys

    def okey(self, o):
        """The content key of a named object in an initialized section, or
        None (.bss holds no content)."""
        s = self.sec_at(o[0])
        return self.ckey(o, s[4]) if s is not None and s[4] in ('data', 'rodata') \
            else None

    def raw(self, v, n, sec=None):
        sec = sec or self.sec_at(v)
        if sec is None or sec[4] == 'bss':
            return None
        o = sec[3] + (v - sec[0])
        return self.data[o: o + min(n, sec[1] - v)]

    def ckey(self, o, kind):
        """The content key of a named initialized object: its place, size,
        the digest of its bytes (equal digests: equal content) and kind."""
        k = self._ckey.get(o[0])
        if k is None:
            b = self.raw(o[0], o[1]) or b''
            k = (o[0], o[1], hashlib.md5(b).hexdigest(), kind)
            self._ckey[o[0]] = k
        return k

    def is_fname(self, v):
        """v is the address of a NUL-terminated Fortran source file name: a
        printable run that ends in a Fortran suffix at its NUL."""
        r = self._fname.get(v)
        if r is None:
            s = self.sec_at(v)
            b = self.raw(v, 512, s) if s and s[4] == 'rodata' else None
            t = b.split(b'\0')[0] if b and b'\0' in b else b''
            r = is_text(t) and bool(FORTRAN_FILE.search(t))
            self._fname[v] = r
        return r

    # ---- readings
    def content(self, v, width, depth):
        """The items of an anonymous constant at v: the bytes a load of the
        given width reads; else a text, ('T', to the next bound or None
        when no bound lies inside it, to its NUL); else the bytes to the
        next bound (at most ANON_CAP), trailing zero bytes left out."""
        sec = self.sec_at(v)
        if width:
            return (('B', self.raw(v, width, sec) or b''),)
        b = self.raw(v, ANON_CAP, sec) or b''
        z = b.find(b'\0')
        if z >= 4 and is_text(b[:z]):
            # to its NUL (a C string; an address inside it may be a tail the
            # linker merged) and to the address inside it that an operand
            # names directly (a Fortran character constant carries no NUL
            # under gfortran 8, which packs the next constant against it; an
            # index base inside a text starts no constant)
            lim = self.extent(v, sec, True)
            return (('T', b[:lim] if lim < z else None, b[:z]),)
        return self.items(v, b[:max(0, self.extent(v, sec))], depth)

    def extent(self, v, sec, text=False):
        """The bytes from v to the next bound (a referenced address, an
        object's start or end, the section's end); for a text, the next bound
        other than an index base."""
        bl = self.tbounds if text else self.bounds
        i = bisect.bisect_right(bl, v)
        return min(bl[i] if i < len(bl) else sec[1], sec[1]) - v

    def items(self, v, b, depth):
        """('S', text) for a text of four or more printable bytes (an address
        word of a non-PIE image below 16 MiB has three), else 8-byte words:
        ('B', bytes), or an aligned word that is an address read by its
        symbol or its value; trailing zero bytes (alignment) left out."""
        t = b.rstrip(b'\0')
        if len(t) >= 4 and is_text(t):
            return (('S', t),)
        out = []
        for i in range(0, len(b), 8):
            w = b[i:i + 8]
            if len(w) == 8 and (v + i) % 8 == 0 and self.exe:
                x = int.from_bytes(w, 'little')
                r = self.address(x, 'word', None, None, depth) \
                    if self.sec_at(x) is not None else None
                if r is not None:
                    out.append(r)
                    continue
            out.append(('B', w))
        while out and out[-1][0] == 'B' and not out[-1][1].strip(b'\0'):
            out.pop()
        if out and out[-1][0] == 'B':
            out[-1] = ('B', out[-1][1].rstrip(b'\0'))
        return tuple(out)

    def address(self, v, use, width, cur, depth=0, narrow=False):
        """The reading of a value v in the use 'branch', 'rip', 'rip_lea',
        'imm_mov', 'imm_arith', 'mem_direct', 'mem_indexed' or 'word'
        (a word of a constant or object), or None when v is read by its
        value.  cur is the start of the function being read (None for a
        word).  A named reading ('nm', names, keys) carries the content keys
        of the objects it can read: the one that holds v and those an index
        base serves (served()); narrow: the consumer of an address taken
        reads no wider than the constant (body())."""
        sec = self.sec_at(v)
        if sec is None:
            # a base below the first section is a small number, not an address
            ns = self.served(v, use) if self.sstart and v >= self.sstart[0] else ()
            if not ns:
                return None
            alts, keys = self.serve(v, ns, cur)
            return ('nm', frozenset(alts), tuple(keys) or None)
        kind = sec[4]
        word = [('val', v)] if use == 'word' else []
        if kind == 'code':
            if use in ('imm_mov', 'imm_arith', 'mem_direct', 'mem_indexed') \
                    and v not in self.fstart_set:
                return None
            f = self.func_at(v)
            if f is None:
                alt = ('code', sec[2], v - sec[0])
            elif cur is not None and f[0] == cur:
                alt = ('self', v - f[0])
            else:
                alt = ('code', norm(f[2]), v - f[0])
            return ('nm', frozenset([alt] + word), None)
        if kind in ('data', 'bss'):
            if v in self.got:
                return ('nm', frozenset([('got', self.got[v])] + word), None)
            alts = list(word)
            o = self.obj_at(v)
            if o is not None:
                alts.append(('sym', norm(o[2]), v - o[0]))
                if cur is not None:
                    self.refs[cur].add(norm(o[2]))
            if o is None or use in BASE_USES:
                nx = self.obj_next(v, sec)
                if nx is not None:
                    alts.append(('next', norm(nx[2]), nx[0] - v))
                p = self.obj_before(v, sec)
                if p is not None:
                    alts.append(('after', norm(p[2]), v - p[0] - p[1]))
            keys = []
            if o is not None and kind == 'data' and use != 'word':
                keys.append(self.ckey(o, kind))
            sa, sk = self.serve(v, self.served(v, use), cur)
            alts += sa
            keys += sk
            if not alts:
                alts.append(('sec', sec[2], v - sec[0]))
            return ('nm', frozenset(alts), tuple(keys) or None)
        o = self.obj_at(v)                                   # rodata
        ns = self.served(v, use)
        sa, sk = self.serve(v, ns, cur)
        if o is not None:
            if cur is not None:
                self.refs[cur].add(norm(o[2]))
            alts = [('sym', norm(o[2]), v - o[0])] + word + sa
            keys = None if use == 'word' else (self.ckey(o, 'rodata'),) + tuple(sk)
            return ('nm', frozenset(alts), keys or None)
        if depth > 0:
            return ('nm', frozenset(word + [('rod8', self.raw(v, 8, sec) or b'')]), None)
        ct = self.content(v, width, depth + 1)
        for n in ns:
            # an index base before a named array it serves: the array's
            # content as well as the bytes at the base
            k = self.okey(n)
            ct = ct + (('nm', frozenset([('sym', norm(n[2]), 0)]), (k,) if k else None),)
        if use in ADDR_TAKEN and not narrow and not (ct and ct[0][0] == 'T') \
                and v % NUMERIC_ALIGN == 0 and self.extent(v, sec) >= 4:
            # the bytes a dummy WIDE_READ wide reads (Comparison.wide): a
            # 4-byte integer or real constant is aligned at 4; a shorter
            # extent is a constant of one to three bytes
            return ('ct', ct, self.raw(v, WIDE_READ, sec) or b'')
        return ('ct', ct)

    def read(self, only=None):
        """Read objdump -d of the whole program (or of the named functions)
        into funcs_read: {normalized name: [(name, section, body, addresses)]},
        a body a list of (skeleton, readings)."""
        texts = []
        if only:
            for a, z, n in self.funcs:
                if (n in only or norm(n) in only) and z > 0:
                    texts.append(sh(['objdump', '-d', '--no-show-raw-insn',
                                     '--start-address=0x%x' % a,
                                     '--stop-address=0x%x' % (a + z), self.path]))
        else:
            texts.append(sh(['objdump', '-d', '--no-show-raw-insn', self.path]))
        rawf = collections.OrderedDict()
        refs, trefs = set(), set()           # every reference; those not index bases
        for text in texts:
            cur, sec = None, ''
            for line in text.splitlines():
                m = INSRE.match(line)
                if m:
                    a = int(m.group(1), 16)
                    f = self.func_at(a)
                    if f is not None and f[1] > 0 and a < f[0] + f[1]:
                        key = (f[0], f[2], (self.sec_at(f[0]) or (0, 0, '?'))[2], True)
                    elif cur is not None:
                        key = cur
                    else:
                        continue                 # padding past a sized symbol
                    mn, rest = m.group(2), m.group(3)
                    tgt = None
                    if '#' in rest:
                        rest, cmt = rest.split('#', 1)
                        mm = CMT.match(cmt.strip())
                        if mm and '(%rip)' in rest:
                            tgt = int(mm.group(1), 16)
                    rest = rest.strip()
                    rawf.setdefault(key, []).append((mn, rest, tgt, a))
                    for x in NUM.finditer(rest):
                        if not x.group(2):
                            refs.add(int(x.group(3), 16))
                            if not x.group(4):          # no register: named directly
                                trefs.add(int(x.group(3), 16))
                    if tgt is not None:
                        refs.add(tgt)
                        trefs.add(tgt)
                    continue
                m = FNRE.match(line)
                if m:
                    a, name = int(m.group(1), 16), m.group(2)
                    f = self.func_at(a)
                    if is_marker(name):
                        # a marker's block: the bytes of the function before
                        # it, or the function that starts at it
                        if f is None or f[0] != a:
                            continue
                        name = f[2]
                    cur = None if (f is not None and f[1] > 0) else \
                        (a, name, sec, False)
                    continue
                m = SECRE.match(line)
                if m:
                    sec, cur = m.group(1), None
        bounds = set()
        for a, z, n in self.objs:
            bounds.update((a, a + z))
        for lo, hi, n, o, k in self.secs:
            bounds.update((lo, hi))
            if k in ('data', 'rodata') and self.exe:
                d = self.data[o: o + (hi - lo)]
                for i in range(-lo % 8, len(d) - 7, 8):
                    s = self.sec_at(int.from_bytes(d[i:i + 8], 'little'))
                    if s is not None and s[4] == 'rodata':
                        bounds.add(int.from_bytes(d[i:i + 8], 'little'))

        def rodata(vs):
            return set(v for v in vs if (self.sec_at(v) or (0, 0, '', 0, None))[4] == 'rodata')
        self.bounds = sorted(bounds | rodata(refs))
        self.tbounds = sorted(bounds | rodata(trefs))
        for key in list(rawf):
            a, name, secname, sized = key
            ins = rawf.pop(key)
            if not sized:
                ins = strip_trailing_padding(ins)
            self.start_name[a] = norm(name)
            self.funcs_read.setdefault(norm(name), []).append(
                (name, secname, self.body(a, ins), [x[3] for x in ins]))
        return self

    def body(self, start, ins):
        """The readings of one function's instructions: first the frame
        slots that hold an I/O statement's line (8 bytes above a stored
        source file name: an immediate, or a register that an immediate or a
        lea loaded with it and nothing has written since, a call clearing the
        registers it may change) and the instructions whose address taken
        is read no wider than its constant (narrow_uses()), then each
        instruction."""
        slots, regs, dec = set(), {}, []
        for mn, ops, tgt, a in ins:
            pre, core, args = split_insn(mn, ops)
            ag = split_ops(args)
            dec.append((core, ag))
            if core.startswith('call'):
                for f in CALL_CLOBBERED:
                    regs.pop(f, None)
                continue
            if not (core.startswith('mov') or core.startswith('lea')) or len(ag) != 2 \
                    or core in STRING_OPS:
                for r in ag[-1:] + ag[:1] * (core.startswith('xchg')):
                    fam = GPR.get(r.lstrip('%'))
                    if fam is not None:
                        regs.pop(fam[1], None)
                imp = IMPLICIT_WRITES.get(core, ())
                if core.startswith(('mul', 'div', 'idiv', 'imul')) and len(ag) == 1:
                    imp = ('ax', 'dx')
                if core.startswith(STRING_OPS) or any(p.startswith('rep') for p in pre):
                    imp = ('ax', 'cx', 'si', 'di')
                for f in imp:
                    regs.pop(f, None)
                continue
            src, dst = ag
            sv = None
            if src.startswith('$0x'):
                sv = int(src[3:], 16)
            elif core.startswith('lea') and '(%rip)' in src and tgt is not None:
                sv = tgt                     # lea loads the address; mov loads the value
            sf = GPR.get(src.lstrip('%'))
            named = (sv is not None and self.is_fname(sv)) or \
                (sf is not None and regs.get(sf[1], False))
            fam = GPR.get(dst.lstrip('%'))
            if fam is not None:
                if named:
                    regs[fam[1]] = True
                else:
                    regs.pop(fam[1], None)
                continue
            md = MEMOP.match(dst)
            if md and md.group(2) != '%rip' and named:
                slots.add((md.group(2), int(md.group(1) or '0x0', 16) + 8))
        narrow = self.narrow_uses(ins, dec)
        return [self.instr(start, mn, ops, tgt, slots, k in narrow)
                for k, (mn, ops, tgt, a) in enumerate(ins)]

    def narrow_uses(self, ins, dec):
        """The positions of the instructions that take a constant's address
        for a consumer that reads no wider than the constant: an address
        stored to a frame slot with an immediate no larger than the
        constant's extent stored 8 bytes above it in the same block (an
        address and its length: libgfortran's format and format_len), and
        an address loaded into an argument register that a libgfortran
        routine is the next call to receive (a call the compiler generates,
        with its own widths)."""
        out = set()

        def ends_block(c):
            return c.startswith(('call', 'j', 'ret'))
        for k, (core, ag) in enumerate(dec):
            if len(ag) != 2:
                continue
            if core.startswith('mov') and ag[0].startswith('$0x'):
                v = int(ag[0][3:], 16)
            elif core.startswith('lea') and ag[0].endswith('(%rip)') and ins[k][2] is not None:
                v = ins[k][2]
            else:
                continue
            s = self.sec_at(v)
            if s is None or s[4] != 'rodata':
                continue
            fam = GPR.get(ag[1].lstrip('%'))
            if fam is not None:                     # a register: its next consumer
                if fam[1] not in ARG_REGS:
                    continue
                for cj, gj in dec[k + 1:]:
                    if cj.startswith('call'):
                        lab = BRANCH.match(' '.join(gj))
                        if lab and lab.group(2).startswith('_gfortran_') \
                                and '@plt' in lab.group(2):
                            out.add(k)
                        break
                    if ends_block(cj) or any((GPR.get(r.lstrip('%')) or (0, ''))[1] == fam[1]
                                             for r in gj[-1:]):
                        break
                continue
            md = MEMOP.match(ag[1])                 # a frame slot: its length 8 bytes above
            if not md or md.group(2) == '%rip':
                continue
            want = (md.group(2), int(md.group(1) or '0x0', 16) + 8)
            near = []
            for step in (1, -1):
                j = k + step
                while 0 <= j < len(dec) and abs(j - k) <= 8 and not ends_block(dec[j][0]):
                    near.append(dec[j])
                    j += step
            for cj, gj in near:
                mj = MEMOP.match(gj[1]) if cj.startswith('mov') and len(gj) == 2 \
                    and gj[0].startswith('$0x') else None
                if mj and (mj.group(2), int(mj.group(1) or '0x0', 16)) == want and \
                        0 < int(gj[0][3:], 16) <= self.extent(v, s):
                    out.add(k)
                    break
        return out

    def instr(self, cur, mn, ops, tgt, slots, narrow=False):
        pre, core, args = split_insn(mn, ops)
        head = ' '.join(pre + [core])
        mb = BRANCH.match(args)
        if mb:
            t = int(mb.group(1), 16)
            s = self.sec_at(t)
            if s is not None and s[2].startswith('.plt'):
                lab = re.split(r'[+-]0x', mb.group(2))[0]
                r = ('nm', frozenset([('code', norm(lab), 0)]), None)
            else:
                r = self.address(t, 'branch', None, cur) or ('lit', t)
            return (sys.intern(head + ' #'), (r,))
        width = access_width(core, args) if core != 'lea' else None
        line_dst = False
        if slots and core.startswith('mov'):
            ag = split_ops(args)
            md = MEMOP.match(ag[1]) if len(ag) == 2 else None
            line_dst = bool(md and ag[0].startswith('$') and (
                md.group(2), int(md.group(1) or '0x0', 16)) in slots)
        rd = []

        def tok(m):
            imm, neg, v, paren = m.group(1), m.group(2), int(m.group(3), 16), m.group(4)
            r = None
            if paren == '(%rip)':
                if tgt is not None:
                    r = self.address(tgt, 'rip_lea' if core == 'lea' else 'rip', width, cur,
                                     narrow=narrow)
                    v = tgt
            elif neg:
                v = -v
            elif imm and line_dst and not rd:
                r = ('line', v)
            elif self.exe:
                if imm:
                    use = 'imm_mov' if core in ADDRMOV else 'imm_arith'
                else:
                    use = 'mem_indexed' if paren else 'mem_direct'
                r = self.address(v, use, width if use == 'mem_direct' else None, cur,
                                 narrow=narrow)
            rd.append(r or ('lit', v))
            return imm + '#' + (paren or '')
        skel = NUM.sub(tok, args)
        return (sys.intern(head + (' ' + skel if skel else '')), tuple(rd))


# ------------------------------------------------------------ the comparison
class Comparison(object):
    """Equality of the readings of two images: two values are equal when
    their literal values are equal, or when they share a symbolic reading
    and, where that reading names initialized data, the content is equal;
    masked, source line numbers compare equal."""

    def __init__(self, A, B):
        self.A, self.B = A, B
        self.memo = {}

    def obj_equal(self, ka, kb, masked):
        if ka is None or kb is None:
            return ka is kb
        if ka[1] != kb[1]:
            return False
        if ka[2] == kb[2]:
            return True
        key = (ka[0], kb[0], masked)
        r = self.memo.get(key)
        if r is None:
            self.memo[key] = True                 # a cycle of pointers reads equal
            r = self.items_equal(self.A.items(ka[0], self.A.raw(ka[0], ka[1]) or b'', 1),
                                 self.B.items(kb[0], self.B.raw(kb[0], kb[1]) or b'', 1),
                                 masked)
            self.memo[key] = r
        return r

    def keys_equal(self, ka, kb, masked):
        """The content keys of two named readings (a tuple, or None) are
        equal one by one."""
        if ka is None or kb is None:
            return ka is kb
        return len(ka) == len(kb) and all(self.obj_equal(x, y, masked)
                                          for x, y in zip(ka, kb))

    def items_equal(self, ia, ib, masked):
        if len(ia) != len(ib):
            return False
        for x, y in zip(ia, ib):
            if x == y:
                continue
            if x[0] == y[0] and x[0] in ('S', 'T'):
                if not self.text_equal(x, y, masked):
                    return False
            elif not self.r_equal(x, y, masked):
                return False
        return True

    @staticmethod
    def text_equal(x, y, masked):
        """Two texts ('S', text) or ('T', to the bound inside or None, to
        the NUL): equal to the bound where both have one, else to the NUL;
        masked, with each 'line N' read as 'line #'."""
        def f(s):
            return LINE_TEXT.sub(b'line #', s) if masked else s
        if x[0] == 'T' and x[1] is not None and y[1] is not None \
                and f(x[1]) == f(y[1]):
            return True
        return f(x[-1]) == f(y[-1])

    def wide_at(self, a, b, first=False):
        """The aligned positions (i, j, bytes in A, bytes in B) of bodies a and
        b at which a constant whose address is taken reads equal while the
        WIDE_READ bytes at it differ (the first only, when first)."""
        out = []
        if a == b:
            return out
        for i, j in self.aligned(a, b)[0]:
            for p, q in zip(a[i][1], b[j][1]):
                if p[0] == q[0] == 'ct' and len(p) == len(q) == 3 \
                        and p[2] != q[2] and self.items_equal(p[1], q[1], True):
                    out.append((i, j, p[2], q[2]))
                    if first:
                        return out
                    break
        return out

    def wide(self, a, b):
        """True when bodies a and b hold a position of wide_at()."""
        return bool(self.wide_at(a, b, True))

    def r_equal(self, x, y, masked):
        if x == y:
            return True
        if x[0] != y[0]:
            return False
        if x[0] == 'line':
            return masked
        if x[0] == 'nm':
            return bool(x[1] & y[1]) and self.keys_equal(x[2], y[2], masked)
        if x[0] == 'ct':
            return self.items_equal(x[1], y[1], masked)
        return False

    def ins_equal(self, x, y, masked):
        if x == y:
            return True
        if x[0] != y[0] or len(x[1]) != len(y[1]):
            return False
        return all(self.r_equal(a, b, masked) for a, b in zip(x[1], y[1]))

    def body_equal(self, a, b, masked):
        return len(a) == len(b) and all(
            x == y or self.ins_equal(x, y, masked) for x, y in zip(a, b))

    def reason(self, x, y, head):
        if x[0] != y[0]:
            return 'operand' if 'lit' in (x[0], y[0]) else 'address'
        if x[0] in ('lit', 'line'):
            return {'lit': 'operand', 'line': 'line'}[x[0]]
        if x[0] == 'ct':
            return 'constant'
        if x[1] & y[1]:
            return 'data' if any(k[3] == 'data' for k in (x[2] or y[2])) else 'constant'
        tags = set(a[0] for a in x[1] | y[1])
        if tags & set(('code', 'self')) and re.match(r'(\S+ )*(call|jmp|j[a-z]+)', head):
            return 'callee' if 'code' in tags else 'code'
        return 'address'

    def aligned(self, a, b):
        """The positions (i, j) of a against b over the common prefix and the
        common suffix of equal instruction shapes, and the extent of the
        middle that neither covers (an insertion or a deletion)."""
        n = min(len(a), len(b))
        p = 0
        while p < n and a[p][0] == b[p][0]:
            p += 1
        q = 0
        while q < n - p and a[-1 - q][0] == b[-1 - q][0]:
            q += 1
        pairs = [(i, i) for i in range(p)] + \
            [(len(a) - q + k, len(b) - q + k) for k in range(q)]
        return pairs, (p, len(a) - q), (p, len(b) - q)

    def explain(self, a, b):
        """(count of differing positions by position, sorted reasons) of a
        differing pair; the reasons are read over the aligned prefix and
        suffix, an unaligned middle is 'code'."""
        n = sum(1 for x, y in zip(a, b) if not self.ins_equal(x, y, False))
        pairs, ma, mb = self.aligned(a, b)
        rs = set(['code']) if (ma[0] < ma[1] or mb[0] < mb[1]) else set()
        for i, j in pairs:
            x, y = a[i], b[j]
            if self.ins_equal(x, y, False):
                continue
            if len(x[1]) != len(y[1]):
                rs.add('code')
                continue
            for p, q in zip(x[1], y[1]):
                if not self.r_equal(p, q, False):
                    rs.add(self.reason(p, q, x[0]))
        if self.wide(a, b):
            rs.add('neighbour')
        return n, sorted(rs)


def kind_of(name, secname):
    if secname.startswith('.plt') or '@plt' in name:
        return 'stub'
    if name in CRT or secname in ('.init', '.fini'):
        return 'glue'
    return 'prog'


def pair(C, la, lb):
    """Pair the functions that share a normalized name: equal bodies first,
    then bodies equal up to source line numbers, then in address order.
    Returns ({'eq', 'line', 'diff': pairs}, unpaired of A, unpaired of B)."""
    la, lb = list(la), list(lb)
    out = {'eq': [], 'line': [], 'diff': []}
    for masked, slot in ((False, 'eq'), (True, 'line')):
        rest = []
        for x in la:
            j = next((j for j, y in enumerate(lb)
                      if C.body_equal(x[2], y[2], masked)), None)
            if j is None:
                rest.append(x)
            else:
                out[slot].append((x, lb.pop(j)))
        la = rest
    n = min(len(la), len(lb))
    out['diff'] = list(zip(la[:n], lb[:n]))
    return out, la[n:], lb[n:]


def data_objects(I):
    """{normalized name: [(address, size, kind)]} of the named objects of
    the initialized sections."""
    out = collections.defaultdict(list)
    for a, z, n in I.objs:
        s = I.sec_at(a)
        if s is not None and s[4] in ('data', 'rodata') and s[2] not in (
                '.got', '.got.plt', '.dynamic'):
            out[norm(n)].append((a, z, s[4]))
    return out


def data_diff(C):
    """The objects one name denotes in both programs whose content differs,
    with the functions that name them; the names on one side only."""
    da, db = data_objects(C.A), data_objects(C.B)
    ua = set(k for k, v in da.items() if len(v) == 1)
    ub = set(k for k, v in db.items() if len(v) == 1)
    changed = []
    for k in sorted(ua & ub):
        (a0, za, ka), (b0, zb, kb) = da[k][0], db[k][0]
        if not C.obj_equal(C.A.ckey((a0, za), ka), C.B.ckey((b0, zb), kb), False):
            users = set()
            for I in (C.A, C.B):
                users.update(I.start_name.get(f, '?') for f, s in I.refs.items() if k in s)
            changed.append((k, kb, za, zb, sorted(users)))
    return {'changed': changed, 'only_a': sorted(ua - set(db)),
            'only_b': sorted(ub - set(da)),
            'shared': sum(1 for k in set(da) | set(db) if k not in ua or k not in ub)}


def compare(A, B):
    """The comparison of two read images (Image.read())."""
    C = Comparison(A, B)
    res = {'only_a': [], 'only_b': [], 'diff': [], 'line': [], 'wide': [], 'same': 0,
           'side': collections.defaultdict(list), 'C': C}
    for k in sorted(set(A.funcs_read) | set(B.funcs_read)):
        la, lb = A.funcs_read.get(k, []), B.funcs_read.get(k, [])
        out, ra, rb = pair(C, la, lb)
        if kind_of(k, (la or lb)[0][1]) != 'prog':
            if out['diff'] or out['line']:
                res['side']['differing'].append(k)
            res['side']['only in A'] += [k for _ in ra]
            res['side']['only in B'] += [k for _ in rb]
            continue
        res['only_a'] += [k for _ in ra]
        res['only_b'] += [k for _ in rb]
        res['line'] += [(k, len(x[2]), len(y[2])) for x, y in out['line']]
        for slot in ('eq', 'line'):
            for x, y in out[slot]:
                if C.wide(x[2], y[2]):
                    res['wide'].append((k, slot, x, y))
                elif slot == 'eq':
                    res['same'] += 1
        for x, y in out['diff']:
            n, rs = C.explain(x[2], y[2])
            res['diff'].append((k, len(x[2]), len(y[2]), n, rs, x, y))
    res['data'] = data_diff(C)
    return res


def disasm_lines(I, addrs):
    """{address: objdump text} over the range of one function."""
    if not addrs:
        return {}
    t = sh(['objdump', '-d', '--no-show-raw-insn', '--start-address=0x%x' % addrs[0],
            '--stop-address=0x%x' % (addrs[-1] + 16), I.path])
    out = {}
    for line in t.splitlines():
        m = INSRE.match(line)
        if m:
            out[int(m.group(1), 16)] = ' '.join(line.split(None, 1)[1].split())
    return out


def is_call(ins):
    """A read instruction enters another function: a call, or a jump read by
    the function it enters (a tail call)."""
    words = ins[0].split()[:2]
    if any(w.startswith('call') for w in words):
        return True
    r = ins[1][0] if ins[1] else None
    return any(w.startswith('jmp') for w in words) and bool(r) and r[0] == 'nm' \
        and any(t[0] == 'code' for t in r[1])


def detail(res, A, B, names):
    """The differing positions of each named function of the differing list,
    and the positions that pass a constant whose WIDE_READ bytes differ, with
    the next call after each, of a function in either list."""
    out, C = [], res['C']
    for want in names:
        rows = [d for d in res['diff'] if want in (d[0], d[5][0], d[6][0])]
        rows += [(k, len(x[2]), len(y[2]), 0, ['neighbour'], x, y)
                 for k, slot, x, y in res['wide'] if want in (k, x[0], y[0])]
        if not rows:
            out.append('\n--- detail %s: not listed as differing or in the'
                       ' neighbour list ---' % want)
        for k, la, lb, n, rs, x, y in rows:
            out.append('\n--- detail %s (%s) n=%d->%d ---' % (k, ','.join(rs), la, lb))
            ta, tb = disasm_lines(A, x[3]), disasm_lines(B, y[3])
            pairs, ma, mb = C.aligned(x[2], y[2])
            shown = 0
            for i, j in pairs:
                if C.ins_equal(x[2][i], y[2][j], False):
                    continue
                out.append('  [%d] A: %s\n        B: %s' % (
                    i, ta.get(x[3][i], x[2][i][0]), tb.get(y[3][j], y[2][j][0])))
                shown += 1
                if shown == 60:
                    out.append('  ... (the first 60 differing positions)')
                    break
            if ma[0] < ma[1] or mb[0] < mb[1]:
                out.append('  unaligned: A[%d:%d] against B[%d:%d] (an insertion, a'
                           ' deletion or a changed shape)' % (ma + mb))
            for i, j, wa, wb in C.wide_at(x[2], y[2]):
                nxt = next((m for m in range(i + 1, len(x[2])) if is_call(x[2][m])), None)
                out.append('  [%d] neighbour: A: %s  (%d bytes at the constant: %s)\n'
                           '                   B: %s  (%s)' % (
                               i, ta.get(x[3][i], x[2][i][0]), WIDE_READ, wa.hex(),
                               tb.get(y[3][j], y[2][j][0]), wb.hex()))
                out.append('      next call: %s' % (
                    ta.get(x[3][nxt], x[2][nxt][0]) if nxt is not None else
                    'none in the function (the address is stored)'))
    return out


def mode_diff(argv):
    only = None
    if argv[:1] == ['--only'] and len(argv) > 1:
        only = frozenset(x for x in argv[1].split(',') if x) or None
        argv = argv[2:]
    if len(argv) < 2:
        print(__doc__)
        return 2
    try:
        A = Image(argv[0]).read(only)
        B = Image(argv[1]).read(only)
    except (OSError, ValueError) as e:
        print('fn_identity.py: %s' % e, file=sys.stderr)
        return 2
    if only is None:
        for I in (A, B):
            if not I.funcs_read:
                print('fn_identity.py: no function read from %s (objdump on the PATH?)'
                      % I.path, file=sys.stderr)
                return 2
    missing = []
    if only:
        held = set()
        for I in (A, B):
            for k, lst in I.funcs_read.items():
                held.add(k)
                held.update(x[0] for x in lst)
        missing = sorted(x for x in only if x not in held and norm(x) not in held)
        if len(missing) == len(only):
            print('fn_identity.py: no function of --only in either program: %s'
                  % ' '.join(missing), file=sys.stderr)
            return 2
    res = compare(A, B)
    if only:
        print('reading restricted to: %s' % ' '.join(sorted(only)))
        print('named by --only, read in neither program: %d %s' % (len(missing), missing))
    print("only in A: %d %s" % (len(res['only_a']), res['only_a']))
    print("only in B: %d %s" % (len(res['only_b']), res['only_b']))
    print("\n== differing functions (%d) ==" % len(res['diff']))
    for k, la, lb, n, rs, _x, _y in res['diff']:
        print("   %-42s  n=%d->%d  diffcount=%d  [%s]" % (k, la, lb, n, ','.join(rs)))
    print("\n== differing only in source line numbers (%d) ==" % len(res['line']))
    for k, la, lb in res['line']:
        print("   %-42s  n=%d->%d" % (k, la, lb))
    d = res['data']
    print("\n== initialized data objects whose content differs (%d) =="
          % len(d['changed']))
    for k, kind, za, zb, users in d['changed']:
        print("   %-42s  %s size %d->%d  named by: %s"
              % (k, kind, za, zb, ' '.join(users) or 'no function read'))
    print("data objects only in A: %d %s" % (len(d['only_a']), d['only_a']))
    print("data objects only in B: %d %s" % (len(d['only_b']), d['only_b']))
    print("data objects of shared local names (A.#, n.#), compared where a"
          " function names them: %d" % d['shared'])
    print("\n== not compiled from the source (C run-time glue, linker stubs) ==")
    for lab in ('differing', 'only in A', 'only in B'):
        v = res['side'].get(lab, [])
        print("   %s: %d %s" % (lab, len(v), v))
    print("\n== equal but for the %d bytes at a constant passed by address (%d) =="
          % (WIDE_READ, len(res['wide'])))
    for k, slot, _x, _y in res['wide']:
        print("   %s%s" % (k, '  (also in the line-number list)' if slot == 'line' else ''))
    if res['wide']:
        print("  read the callee's dummy at each call passing such a constant (the"
              " detail of a name shows each): one wider than the constant (an"
              " implicit interface) reads the changed bytes")
    print("\n== fully identical (instructions, call targets, immediates and"
          " displacements, addresses by symbol, referenced constants and"
          " data): %d ==" % res['same'])
    for ln in detail(res, A, B, argv[2:]):
        print(ln)
    return 0


def mode_posture(argv):
    for b in argv:
        text = 0
        for line in sh(['size', '-A', b]).splitlines():
            p = line.split()
            if p and p[0] == '.text':
                text = int(p[1])
        zgv = sum(1 for line in sh(['nm', '-u', b]).splitlines()
                  if '_ZGV' in line)
        dis = sh(['objdump', '-d', b])
        packed = len(re.findall(
            r'\bv?(?:add|mul|sub|div|max|min)p[sd]\b', dis))
        ymm = dis.count('%ymm')
        sha = hashlib.sha1(open(b, 'rb').read()).hexdigest()[:12]
        mt = time.strftime('%F_%T', time.localtime(os.path.getmtime(b)))
        print("%s: text=%d zgv=%d packed=%d ymm=%d sha1=%s mtime=%s"
              % (b, text, zgv, packed, ymm, sha, mt))
        if zgv:
            print("   NOTE: not the production -O1 posture "
                  "(libmvec _ZGV substitutions present).")


def bss_objs(b):
    s = {name: (vma, size) for name, vma, size, off in sections(b)}
    vma, sz = s['.bss']
    res = []
    for line in sh(['readelf', '-sW', b]).splitlines():
        p = line.split()
        if len(p) >= 8 and p[3] == 'OBJECT':
            try:
                addr = int(p[1], 16)
                size = int(p[2])
            except ValueError:
                continue
            if vma <= addr < vma + sz:
                res.append((addr - vma, size, p[7]))
    res.sort()
    return res


def mode_bss(argv):
    def nb(lst):
        d = {}
        for i, (o, s, n) in enumerate(lst):
            prev = lst[i - 1][2] if i > 0 else 'SECSTART'
            nxt = lst[i + 1][2] if i + 1 < len(lst) else 'SECEND'
            d[n] = (prev, nxt, s)
        return d
    A = nb(bss_objs(argv[0]))
    B = nb(bss_objs(argv[1]))
    common = set(A) & set(B)
    chg = [(n, A[n], B[n]) for n in sorted(common)
           if A[n][:2] != B[n][:2]]
    print("common .bss objects: %d ; neighbor-changed: %d"
          % (len(common), len(chg)))
    for n, x, y in chg:
        print("  %-52s\n     A: prev=%-40s next=%s"
              "\n     B: prev=%-40s next=%s"
              % (n, x[0], x[1], y[0], y[1]))
    nonion = [c for c in chg if 'ionospheric' not in c[0]
              and 'ion_potential' not in c[0]]
    print("\nneighbor-changed objects outside the ion modules: %d"
          % len(nonion))
    for n, x, y in nonion:
        print("   %s" % n)


if __name__ == '__main__':
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    if sys.argv[1] == '--posture':
        mode_posture(sys.argv[2:])
    elif sys.argv[1] == '--bss':
        mode_bss(sys.argv[2:])
    else:
        sys.exit(mode_diff(sys.argv[1:]))
