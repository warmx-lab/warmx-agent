#!/usr/bin/env python3
"""record_store.py - the one writer and the one reader of the files kept by the digest of
their content.

Recurring task: every file a manuscript cites by digest and keeps in its record store
(records/, the diagnostic records its numbers are drawn from; figures/, the records its
figures are drawn with; files/, the run files its statements rest on) and every run file
warmx_diag.py keeps beside its records (<root>/inputs/) is written by write() and read by
read(), content() or look() here, in one form, so that no tool writes or accepts another
(tex_out.py --store, warmx_report.py lock --store, the manuscript project's keep and
store commands, warmx_diag.py; the manuscript checker, change triage and the study rules
read).

The member.  A file is kept as <sha256>.gz, named by the SHA-256 of its content: one gzip
member (RFC 1952) of the content, HEADER (deflate; no flag, so no name, comment or extra
field; the time 0; the extra flag of level 9; the operating system 255, unknown), the raw
deflate stream of zlib at LEVEL and the CRC-32 and size of the content (encode()).  The
header is written here, never by zlib or the gzip module, whose own header states the
platform (gzip.compress with mtime=0 takes zlib's since Python 3.11), so the bytes depend
on the content and the zlib build alone: two writers of one interpreter give the same bytes
whatever their TMPDIR, umask, host or time.  A member's identity is the digest of its
content, never the bytes of its .gz, which another deflate library deflates otherwise
(zlib-ng, which some Python builds link, does): two clones that write one member so
conflict in a merge, and either side is that member.  Level 9 is the most compression zlib
gives; on the diagnostic records of production runs it gains about 1 per cent over level 6.
A member is a binary file to Overleaf, outside its editable text (papers reference/sync.md
5), and a diagnostic record takes about a third of its size.

Writing.  write(directory, data) keeps DATA as directory/<sha256>.gz and never overwrites a
file: the member is written under a name of this process beside its place
(<sha256>.gz.tmp.<pid>) and linked into it, so writers sharing a directory never mix their
bytes and no temporary directory is used; on a file system without hard links it is
created in place instead, where an interrupted write leaves a cut member that the readers
refuse.  A member present is read and left as it is.  A writer stopped before its link
leaves its <sha256>.gz.tmp.<pid>, a file of no member's name that nothing reads and that
may be removed.  MemberError, nothing written: a symbolic link at the directory or the
member, a member present that does not hold DATA.  keep_files(entries, source_dir,
directory) keeps run files named with their stated digests, each checked before it is
written: the one keeper of a record's run files, outside every diagnostic kernel's
import closure.

Reading.  content(data, digest) is the content of the member bytes DATA (a file's, or a
commit's from git), raw(path) the bytes of the member file PATH and read(path) its content
(never through a symbolic link), look(directory, digest) the state of the member of DIGEST:
absent, held (its content) or damaged (why).  MemberError: no gzip
stream, a stream that does not decompress whole (cut, or of another CRC-32 or size),
content of another digest than its name states.  form_problem(data) says why the bytes of a
member of intact content are not encode()'s form (another header, a further member): an
advisory, since it is the same member.  No earlier form of a member is read (a record kept
uncompressed is a file of no member's name): no manuscript held a store before this form.

The store.  PARTS are its parts; members(store) lists [(part, digest or None, path)] of
every file under them, sorted, the digest None for a name that is no <sha256>.gz.

Standard library only, Python 3.6 or later.
"""
import gzip
import hashlib
import os
import re
import struct
import zlib

#: the header of every member (RFC 1952): ID1 ID2, deflate, no flag, the time 0, the
#: extra flag of level 9, the operating system 255 (unknown)
HEADER = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"
#: the deflate level of the writer
LEVEL = 9
#: the flag bits of a gzip header (RFC 1952 2.3.1); the writer sets none
FLAGS = ((0x01, "FTEXT"), (0x02, "FHCRC"), (0x04, "FEXTRA"), (0x08, "FNAME"),
         (0x10, "FCOMMENT"))
#: the parts of a manuscript's record store, in their listing order
PARTS = ("records", "figures", "files")
#: a member's file name, its digest the group
NAME_RE = re.compile(r"^([0-9a-f]{64})\.gz$")


class MemberError(ValueError):
    """A member that is not what its name states, or a place no member may take."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def name(digest):
    """The file name of the member of DIGEST."""
    return digest + ".gz"


def encode(data):
    """The bytes of the member of DATA: HEADER, the raw deflate stream at LEVEL, then the
    CRC-32 and the size modulo 2**32 of DATA, little-endian."""
    c = zlib.compressobj(LEVEL, zlib.DEFLATED, -15)
    return HEADER + c.compress(data) + c.flush() + struct.pack(
        "<II", zlib.crc32(data) & 0xffffffff, len(data) & 0xffffffff)


def content(data, digest=None):
    """The content of the member bytes DATA: every gzip member of DATA decompressed in
    turn, as a gzip reader gives it.  MemberError: no gzip stream, no whole one, or (with
    DIGEST) content of another SHA-256."""
    if not data.startswith(b"\x1f\x8b"):
        raise MemberError("no gzip stream")
    try:
        out = gzip.decompress(data)
    except (OSError, EOFError, zlib.error) as e:
        raise MemberError("no whole gzip stream (%s)" % e)
    if digest is not None and sha256(out) != digest:
        raise MemberError("content of sha256 %s, not the digest its name states"
                          % sha256(out)[:12])
    return out


def raw(path):
    """The bytes of the member file PATH.  MemberError: a symbolic link (a member is a file
    of its repository); OSError when the file does not read."""
    if os.path.islink(path):
        raise MemberError("a symbolic link: a member is a file of its repository, never "
                          "reached through a link")
    with open(path, "rb") as f:
        return f.read()


def read(path, digest=None):
    """The content of the member file PATH, of DIGEST (default: the digest its name
    states).  MemberError: a symbolic link, a name stating no digest without DIGEST, or
    what content() refuses; OSError when the file does not read."""
    if digest is None:
        m = NAME_RE.match(os.path.basename(path))
        if not m:
            raise MemberError("a name stating no digest (<sha256>.gz)")
        digest = m.group(1)
    return content(raw(path), digest)


def look(directory, digest):
    """(state, value) of the member of DIGEST in DIRECTORY: ('absent', None) when no file
    takes its name, ('held', its content), or ('damaged', why it is no member)."""
    path = os.path.join(directory, name(digest))
    if not os.path.lexists(path):
        return "absent", None
    try:
        return "held", read(path, digest)
    except MemberError as e:
        return "damaged", str(e)
    except OSError as e:
        return "damaged", "it does not read (%s)" % (e.strerror or e)


def form_problem(data):
    """Why the bytes DATA of a member of intact content are not encode()'s form, or None:
    another header, or bytes after the first gzip member.  The deflate stream is not
    judged: another zlib build compresses otherwise."""
    if len(data) < len(HEADER) or data[:len(HEADER)] == HEADER:
        head = None
    elif data[3] != 0:
        head = "its gzip header holds the flags %#04x (%s)" % (data[3], ", ".join(
            n for bit, n in FLAGS if data[3] & bit) or "reserved bits")
    elif data[4:8] != b"\x00\x00\x00\x00":
        head = "its gzip header states a time"
    else:
        head = "its gzip header states the extra flag %d and the operating system %d, not " \
            "2 and 255" % (data[8], data[9])
    if head:
        return head
    d = zlib.decompressobj(31)
    try:
        d.decompress(data)
    except zlib.error:
        return None
    return "it holds bytes after its first gzip member" if d.unused_data else None


def _write_once(final, data):
    """Write DATA at FINAL unless a file is there: under a name of this process beside it,
    then linked into place, or (a file system without hard links) created in place.  True
    when this call placed the file, False when another writer's took the place first;
    OSError otherwise."""
    tmp = "%s.tmp.%d" % (final, os.getpid())
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        try:
            os.link(tmp, final)
        except FileExistsError:
            return False
        except OSError:          # a file system without hard links
            with open(final, "xb") as f:
                f.write(data)
        return True
    except FileExistsError:
        return False
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write(directory, data):
    """Keep the bytes DATA as the member DIRECTORY/<sha256>.gz (see the module docstring):
    (digest, 'new' when this call placed it, else 'present').  MemberError: a symbolic
    link at DIRECTORY or at the member, or a member present that does not hold DATA (never
    overwritten); OSError when the directory takes no file."""
    digest = sha256(data)
    final = os.path.join(directory, name(digest))
    for path in (directory, final):
        if os.path.islink(path):
            raise MemberError("%s is a symbolic link: a member is a file of its repository, "
                              "never reached through a link" % path)
    os.makedirs(directory, exist_ok=True)
    placed = not os.path.lexists(final) and _write_once(final, encode(data))
    state = "new" if placed else "present"
    held, why = look(directory, digest)
    if held != "held":
        raise MemberError("%s does not hold the content its name states (%s): the store is "
                          "damaged, and a member is never overwritten" % (final, why))
    return digest, state


#: the remedy of a run file the source directory does not hold, or holds with another
#: digest: the record or figure is formed again and then states the file as it stands
AGAIN = "form the record or draw the figure again from the run directory as it stands"


def keep_files(entries, source_dir, directory):
    """Keep each entry {name, sha256} of ENTRIES (run files, read from SOURCE_DIR by name)
    as the member of its content in DIRECTORY (write()), the bytes checked against the
    stated digest first; a member present is read and never rewritten; an entry whose
    digest an earlier entry states is that member.  Returns (kept, problems): the digests
    DIRECTORY holds after the call, in digest order, and one text per entry not kept (a
    member present that does not hold its content, a file SOURCE_DIR does not hold or of
    another digest, a write that fails), each ending in the remedy that clears it."""
    want = {}
    for e in entries:
        want.setdefault(e["sha256"], e["name"])
    kept, problems = [], []
    where = os.path.basename(os.path.normpath(directory))
    for digest, fname in sorted(want.items()):
        state, why = look(directory, digest)
        if state == "damaged":
            problems.append("the kept run file %s/%s does not hold the content its name "
                            "states (%s); it is left as it is, never overwritten: remove it, "
                            "and the next run of the tool keeps the file again"
                            % (where, name(digest), why))
            continue
        if state == "held":
            kept.append(digest)
            continue
        try:
            with open(os.path.join(source_dir, fname), "rb") as f:
                data = f.read()
        except OSError as exc:
            problems.append("the run file %s is not kept: %s: %s"
                            % (fname, exc.strerror or exc, AGAIN))
            continue
        now = sha256(data)
        if now != digest:
            problems.append("the run file %s is not kept: the run directory holds sha256 "
                            "%s, the record states %s: %s"
                            % (fname, now[:12], digest[:12], AGAIN))
            continue
        try:
            write(directory, data)
        except (MemberError, OSError) as exc:
            problems.append("the run file %s is not kept: %s: make %s a writable directory, "
                            "not a link, and run the tool again" % (fname, exc, where))
            continue
        kept.append(digest)
    return kept, problems


def members(store):
    """[(part, digest or None, path)] of every file under the PARTS of the record store
    STORE, sorted by part, directory and name; digest None for a file of another name or in
    a directory below a part."""
    out = []
    for part in PARTS:
        top = os.path.join(store, part)
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames.sort()
            for n in sorted(filenames):
                m = NAME_RE.match(n) if dirpath == top else None
                out.append((part, m.group(1) if m else None, os.path.join(dirpath, n)))
    return out
