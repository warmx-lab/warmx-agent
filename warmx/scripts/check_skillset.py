#!/usr/bin/env python3
"""check_skillset.py - structural lint of the agent instructions and skills.

Recurring task: run before committing a change to AGENTS.md, CLAUDE.md,
.claude/skills/, skill/, doc/ or src/ (stdlib only, Python 3.6+, a few
seconds).  Each
problem prints as one [FAIL] line.

  links     relative Markdown links and #anchors resolve (AGENTS.md, CLAUDE.md,
            every Markdown file under skill/)
  front     a SKILL.md stands in a skill directory: skill/<name>/ (the entry
            skill skill/warmx and the skills that are no stage of a case or
            of a change) or skill/stages/<name>/ (one stage each), never
            under NOT_SKILLS; every such directory with files has one; its
            front matter: name = directory (skill/warmx/SKILL.md is
            `warmx`), a description of at most DESCRIPTION_MAX characters,
            FRONT_FIELDS only; the body within SKILL_MD_BYTES and _LINES
  ceilings  CEILINGS on the always-loaded files
  baseline  counts in lint_baseline.json that may only shrink, a file it does
            not list being clean: Markdown lines over LONG_LINE characters,
            reference gaps over HEADING_GAP bytes between headings, site
            strings (SITE_RES, LEAK_RE, or MACHINE_RES alone in doc/ and
            src/; outside Markdown also the values of the site files,
            site_values()) in SITE_SCOPE outside skill/warmx/reference/site-*,
            lines with an issue number beside a tracker status (STATUS_RES)
  site      no value of a site file (skill/warmx/reference/site-*.env) lies
            under that file's own write roots (SITE_ROOTS): each ':'- or
            whitespace-separated absolute path of a value is read, normalised
            and with this host's symbolic links resolved, the root keys
            themselves exempt, since a campaign's directories are temporary
            and never an input
  pointers  .claude/skills/warmx-<name>/SKILL.md as --write-pointers writes it
  validate  skill/stages/validate/entries.tsv lists each file of the stage
            outside tests/ and assets/ once, by its path; the consumer of a
            kind outside UNNAMED_KINDS names its base name; a manifest's
            staging record (ASSET_RECORDS) or a runner's path under assets/
            (ASSET_RUNNERS) names every asset
  batteries the prose of the two battery manifests and their READMEs: a
            purpose cell within PURPOSES' cap, a delimited block's comment
            lines within BLOCK_COMMENT_BYTES, no reading or history
            (HISTORY_RE) in either, no purpose cell
            ending in a dangling tail (DANGLING_RE); each README table of
            README_TABLES within its cell cap and README_TABLE_BYTES; the
            battery.tsv header within MANIFEST_HEADER_BYTES and the
            runner's header within RUNNER_HEADER_BYTES; its lists
            (RUNNER_LISTS) readable, and every record name of RUN_RECORDS
            and DIR_RECORDS stated in the battery.tsv header, every reason
            of REP_REASONS named there and no header record line naming a
            record no list holds
  lists     each battery directory beside its manifest holds core.list and
            extended.list (LISTS): every name a row of the manifest and every
            row of the manifest named once, in one list of the directory, no
            flag but LIST_FLAGS; a core list closed under the rows its rows
            read (directive inputs, restart sources, the row-valued records
            the runners refuse unselected), core and extended together closed;
            a rep=posture row listed only as a control tied by a record of
            POSTURE_TIES to a listed gated row, a carried_fail row only in
            extended.list; each list of exactly its LIST_CEILINGS count of names
  doc-map  develop's doc map (DOC_MAP), read by yaml_subset.py, has its shape
            (doc_map_shape(): the keys schema_version 1 and map, rows of the keys
            name, match and docs, a name ^[a-z0-9][a-z0-9-]*$ used once,
            non-empty lists of paths, no glob in docs), and each of its paths or
            globs matches a file (exceptions under the baseline key doc_map); a
            tree that holds the develop stage holds the map
  records   a design record is an index (RECORDS) and a directory of topic
            files (TOPICS): a topic file holds exactly one "## " section,
            opened by a "### Rules" block of at most RULES_BYTES, then
            "### Record", within TOPIC_BYTES; an index holds no Rules or
            Record heading, stays within INDEX_BYTES and links each topic
            file of its directory exactly once and none of another record's;
            a topic directory has its index
  tasks     the bytes an agent loads for each task of TASKS within its ceiling (one
            file of several counted at the largest)
  fatal     gen_fatal_tokens.py --check

Files are the tracked and untracked-unignored ones (git ls-files), or a walk
of the tree without git.

Usage: check_skillset.py [ROOT] [--write-pointers | --update-baseline | --list-tasks]
  ROOT is the repository (default: the one holding this script; skill/ works).
  --write-pointers   regenerate .claude/skills/ from the canonical front matter
  --update-baseline  lower lint_baseline.json; refuses to raise a count or add a file
  --list-tasks       print the bytes of each task path against its ceiling
Exit: 0 clean, 1 problems, 2 usage; the last line reads ">>> RESULT: CLEAN" when clean.
"""
import fnmatch
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                # python -I leaves the script's directory out
    sys.path.insert(0, HERE)
import yaml_subset  # noqa: E402  the reader of the doc map, beside this script

BASELINE = "skill/warmx/scripts/lint_baseline.json"
CEILINGS = {"AGENTS.md": 12 * 1024 + 512, "CLAUDE.md": 2 * 1024}  # loaded by every session
SKILL_MD_BYTES = 20 * 1024     # a SKILL.md body is loaded whole on invocation
SKILL_MD_LINES = 500           # harness guidance for a skill body
DESCRIPTION_MAX = 400          # a harness lists every description in every session
LONG_LINE = 2000               # characters; a longer line defeats a read by line
HEADING_GAP = 16 * 1024        # bytes; a reference is read by section
FRONT_FIELDS = ("name", "description", "license", "compatibility", "metadata",
                "allowed-tools", "argument-hint", "disable-model-invocation")
ENTRY_POINTER = "warmx-case"   # pointer name of skill/warmx/SKILL.md
NOT_SKILLS = ("stages", "examples")  # directories of skill/ that hold no SKILL.md of their own
COUNTS = ("long_lines", "heading_gaps", "site_strings", "tracker_status")
VALIDATE = "skill/stages/validate/"
ENTRY_KINDS = ("doc", "manifest", "runner", "library", "reader", "gate", "tool",
               "oracle", "data")
UNNAMED_KINDS = ("doc", "data")    # every other kind: the consumer names the file
# The staging records of each manifest as its runner reads them: the column
# (by its header name) and the keys whose value up to ':' is a file of assets/.
ASSET_RECORDS = (("amr_battery/battery.tsv", "extra", ("asset", "mesh", "ztb", "zs3")),
                 ("verify_battery/verify.tsv", "stage", ("asset", "mesh")))
ASSET_RUNNERS = ("amr_battery/run_battery.sh", "amr_battery/battery_lib.sh",
                 "verify_battery/run_verify.sh", "scripts/gate_common.sh",
                 "scripts/ridge_gate/ridge_gate.sh")
ASSET_PATH_RE = re.compile(r"(?:(?<![\w$])assets|\$\{?ASSETS\}?)/([\w.+-]+)")
SH_COMMENT_RE = re.compile(r"(^|\s)#.*")
# The battery manifests' prose: the purpose column (by its header name) and
# its cap in bytes; the column header's first word.  A purpose states what
# the row certifies; its readings and history are on the row's issue.
PURPOSES = (("amr_battery/battery.tsv", "arm", "purpose", 300),
            ("verify_battery/verify.tsv", "row", "why", 400))
BLOCK_COMMENT_BYTES = 1000     # the comment lines of one delimited block
# A reading or the history of a row: never in a purpose, a block comment or a
# README table cell.  A number read on some program ('(read', 'read 0.46',
# 'reads: 1e-3'), a reading on the milestone or on master ('on the
# milestone', "master's program", 'master booked'), any other mention of the
# milestone, a landing or what was landed, a measured value, 'since', a
# commit (7 to 40 hexadecimal digits, one a digit), 'before #N', 'until #N'
# and the program before; letter case aside but for the commit.  The OLD
# program a row is compared with is its class's statement, not its purpose's.
HISTORY_RE = re.compile(
    r"(?i:\(read\b|\breads?:\s*[-+0-9]|\breads?\s+(?:as\s+)?[-+]?\.?\d)|"
    r"(?i:\bon (?:the )?(?:master|milestone)\b|"
    r"\bmaster(?:'s)? (?:program|binary|booked|reads?|refuses)\b)|"
    r"(?i:\bmilestone|\blandings?\b|\blanded\b|\bmeasured\b|\bsince\b)|"
    r"\b(?=[0-9a-f]*[0-9])[0-9a-f]{7,40}\b|"
    r"(?i:\b(?:before|until) (?:issue )?#\d|\bthe programs? before\b)")
# A purpose cell cut short: a trailing ';' or ',' with or without an article
# after it (the '; a' a removed clause leaves).
DANGLING_RE = re.compile(r"[;,]\s*(?:(?:a|an|the)\s*)?$")
# The README tables that index the rows: (README, its heading, the cap of a cell).
README_TABLES = (("amr_battery/README.md", "### Block index", 300),
                 ("verify_battery/README.md", "## What each row family reaches", 400))
README_TABLE_BYTES = 12288     # one table, its header and separator lines included
RUNNER = "amr_battery/run_battery.sh"
RUNNER_HEADER_BYTES = 13 * 1024  # the leading comment block: the environment interface
# The battery.tsv header (the lines above its column header) is the one home
# of the record grammar; its ceiling is its size rounded up to the next 4 KiB,
# raised only in a commit that states the records it adds.
MANIFEST_HEADER_BYTES = 60 * 1024
RUNNER_LISTS = ("RUN_RECORDS", "DIR_RECORDS", "REP_REASONS")
# The row lists of the two batteries: (directory, manifest, the first word of
# its column header, the column of what a row reads, the token a listed row
# carries only under a rule of list_problems()).  A list line is a row name,
# optionally a tab and a flag of LIST_FLAGS.  Every manifest row is in exactly
# one list.  A rep=posture row is listed only as a control tied by a record of
# POSTURE_TIES; a carried_fail row only in extended.list.
LISTS = (("amr_battery", "battery.tsv", "arm", "extra", "rep=posture"),
         ("verify_battery", "verify.tsv", "row", "stage", "carried_fail"))
LIST_FILES = ("core.list", "extended.list")
LIST_FLAGS = ("d",)            # d: the row runs under the debug build too
# The records of battery.tsv whose bound file holds the frame digest of the run it was registered
# on (zone_twin_compare.py check_z()): a reading of the production build alone.
BOUND_RECORDS = ("ztb=", "zs3=")
BOUND_HOW = "the bound holds a frame digest of the production build, which the debug build does not reproduce"
# Each ceiling is its list's row count, and the lint holds the two equal: a
# budget against growth without a decision, not a bar to a needed row.  A row
# that reads a defect, a numerical path or a configuration no listed row reads
# raises its ceiling by one in the commit that adds it, whose message states
# what the row detects and why no listed row does; a row that repeats a listed
# row's reading replaces it; a row that leaves lowers the ceiling with it
# (validate SKILL.md, Authoring rows and readers).
LIST_CEILINGS = {
    "amr_battery/core.list": 56,         # the identity rows of every solver landing
    "verify_battery/core.list": 34,      # the reference certificates of every solver landing
    "amr_battery/extended.list": 303,    # the further AMR rows of the extended reading
    "verify_battery/extended.list": 240, # the further verify rows of the extended reading
}
LIST_CEILING_HOW = ("a row whose reading no listed row repeats raises the ceiling by one in "
                    "the commit that adds it, stating what it detects: validate SKILL.md, "
                    "Authoring rows and readers")
LIST_CEILING_LOW = ("a row that leaves lowers the ceiling with it: validate SKILL.md, "
                    "Authoring rows and readers")
DIRECTIVE_RE = re.compile(r"^([a-z]+):(.+)$")  # a battery.tsv vehicle cell of a directive row
# The records of battery_lib.sh sel_refs() whose whole value is a row name.
SEL_PLAIN = ("zwords_ref", "zwords_diff", "ztb_z", "ztb_ctl", "zs3_z", "ztw", "ztw_diff",
             "ztw_rep", "nfirst_twin", "twinw_twin", "twocell0_twin", "ctl_of")
# The records that tie a rep=posture control to its gated row: ztb_ctl= on the
# gated row; ztw_diff=, ctl_of= and the arm of the exceed form of hcons= on the control.
POSTURE_TIES = ("ztb_ctl", "ztw_diff", "ctl_of", "hcons")
# The classes of a gated AMR row: a row of one of them that carries neither a
# rep=<reason> record nor expect_fail= gates its comparison.
GATED_CLASSES = ("identity", "identity-meas")
RECORD_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
HEADER_RECORD_RE = re.compile(r"^# {18}([a-z][a-z0-9_]*)=", re.M)  # the record column
STATED_RE = re.compile(r"(?<![A-Za-z0-9_])([a-z][a-z0-9_]*)=")
DOC_MAP = "skill/stages/develop/doc-map.yaml"
DOC_MAP_KEYS = ("schema_version", "map")
DOC_MAP_ROW_KEYS = ("name", "match", "docs")
DOC_MAP_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
RECORDS ="skill/warmx/reference/arch-*.md"   # the indexes of the design records
TOPICS = "skill/warmx/reference/arch-*/*.md"  # one topic per file, beside its index
RULES_BYTES = 2048                            # ceiling of one Rules block
TOPIC_BYTES = 24 * 1024                       # a topic is read whole before an edit
INDEX_BYTES = 8 * 1024                        # an index is read on every record visit
_A, _C, _S, _P = "AGENTS.md", "CLAUDE.md", "skill/stages/", "skill/papers/"
_CASE_RUN = (_A, _C, "skill/warmx/SKILL.md", "skill/warmx/reference/stage-gate.md",
             _S + "grid/SKILL.md", _S + "case-setup/SKILL.md", _S + "run/SKILL.md",
             _S + "check-run/SKILL.md")
#: the procedure references of the papers skill: a session reads the one of its procedure
_PROCEDURES = tuple(_P + "reference/%s.md" % r for r in ("model-paper", "system-paper",
                                                        "study", "revision", "sync"))
#: the reference of a manuscript's kind, one of three
_KINDS = _PROCEDURES[:3]
#: what every papers session starts with: the skill, project.md and the tracker skill, by
#: whose procedure 1 the session recalls the manuscript's issue
_PAPER_START = (_A, _C, _P + "SKILL.md", _P + "reference/project.md",
                "skill/github/SKILL.md")
# Task paths: the files an agent must load for a canonical task, and a ceiling; a tuple
# among them is one file of several, counted at the largest.  A paper session's start
# loads _PAPER_START and its procedure's reference; an editing round reads the reference
# of the manuscript's kind with revision.md (the revision procedure) and sync.md (the
# synchronization round up to the pull); a study's run loads the case run's files with
# _PAPER_START and the study reference, its gates being comments on the study's issue.
TASKS = (
    ("case-run", _CASE_RUN, 120 * 1024),
    ("debug-run", (_A, _C, _S + "check-run/SKILL.md", _S + "debug/SKILL.md"), 60 * 1024),
    ("solver-landing", (_A, _C, _S + "develop/SKILL.md", _S + "build/SKILL.md",
                        _S + "validate/SKILL.md", "skill/github/SKILL.md"), 96 * 1024),
    ("restart-run", (_A, _C, _S + "run/SKILL.md", _S + "run/reference/restart.md"), 60 * 1024),
    ("report-run", (_A, _C, _S + "report/SKILL.md"), 40 * 1024),
    ("paper-session", _PAPER_START + (_PROCEDURES,), 92 * 1024),
    ("paper-revision", _PAPER_START + (_KINDS, _P + "reference/revision.md",
                                       _P + "reference/sync.md"), 120 * 1024),
    ("study-run", _CASE_RUN + _PAPER_START[2:] + (_P + "reference/study.md",), 168 * 1024),
)

LINK_RE = re.compile(r"\[(?:[^\]]*)\]\(([^)]+)\)")
CODE_RE = re.compile(r"`[^`\n]*`")
ATX_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
STALE_GITHUB_ORG = "Geo" + "Modler"
# Tokens of a retired framework; the lookahead admits the solver's gm_earth.
LEAK_RE = re.compile(r"\bGM_(?!earth\b)[A-Z]|skill\.yaml|docs/geo" r"modler|\b"
                     + re.escape(STALE_GITHUB_ORG) + r"\b", re.I)
# Machine paths and the site interpreter (MACHINE_RES), then retired path
# placeholders, each led by a literal (a fast search) and split so that this file
# reads clean.
MACHINE_RES = tuple(re.compile(p) for p in (
    r"/scra" r"tch/[A-Za-z0-9_][\w.-]*", r"/hom" r"e1/[A-Za-z0-9_][\w.-]*",
    r"python" r"_assim"))
SITE_RES = MACHINE_RES + tuple(re.compile(p) for p in (
    r"/path/to/" r"warmx[-_]skill", r"/path_to" r"_warmx", r"/path/to/" r"stages"))
SITE_EXEMPT = "skill/warmx/reference/site-"
# Where a site string is counted: every text file under these, and the agent files.
# The manual's own placeholder and the solver's gm_ prefix are no site strings, so
# doc/ and src/ (SITE_MACHINE_ONLY) count MACHINE_RES and the site files' values alone.
SITE_SCOPE = ("skill/", ".claude/skills/", "doc/", "src/")
SITE_MACHINE_ONLY = ("doc/", "src/")
# The write roots of a site file: a campaign rig and a worker base are created under
# them, and no other key of the same file may name a path under either.
SITE_ROOTS = ("WARMX_RIG_ROOT", "WARMX_WORKER_ROOT")
# The values of the site files (SITE_EXEMPT*.env) that bind a script to one site: an
# absolute path's first two components outside the system directories, each word of
# WARMX_MODULES, the literal parts of host names (keys ending in _HOST or _HOSTS) and
# the user of the scheduler listing (-u NAME).  Counted outside Markdown alone, where a
# record may name its site.
_SYSTEM_DIRS = ("usr", "bin", "sbin", "etc", "lib", "lib64", "tmp", "var", "dev", "proc",
                "sys", "path")
_ENV_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
_LEAK_HINTS = ("gm_", "skill.y" "aml", "geo" "modler")
_SITE_HINTS = tuple(h.encode() for h in ("/scra" "tch/", "/hom" "e1/", "python" "_assim",
                                         "/path") + _LEAK_HINTS)
# A status word beside an issue number: after it ("#99 (closed)", "#9 is
# open"), before it ("open issue #9", "ACTIVE #9"), a "status: open" field or
# a table cell holding the word alone on a row that names an issue.
_ST = r"(open|closed|active|resolved)"
STATUS_RES = (
    re.compile(r"(?:(?<![&\w])#|\bissues?\s+#?)\d+[)\]*_`]*\s*(?:[(\[:]|--|—|–)?\s*"
               r"(?:(?:is|are|was|were|remains?|stays?|still|now|marked|issue)\s+)*[*_`]*"
               + _ST + r"(?![\w-])", re.I),
    re.compile(r"\b" + _ST + r"\s+(?:umbrella\s+|tracking\s+)?(?:issues?|umbrellas?)\s+#?\d+",
               re.I),
    re.compile(r"\b(OPEN|CLOSED|ACTIVE|RESOLVED)\b[\s:()\[\]*_`—–-]*#\d+"),
)
ISSUE_RE = re.compile(r"(?<![&\w])#\d+\b|\bissues?\s+#?\d+\b", re.I)
STATUS_FIELD = re.compile(r"\bstatus\W{0,4}" + _ST + r"\b", re.I)
STATUS_CELL = re.compile(r"^\W*" + _ST + r"\b\W*(?:\d{4}-\d\d-\d\d)?\W*$", re.I)


# ---------------------------------------------------------------- the tree
def tracked_files(repo):
    """Sorted paths of the existing tracked and untracked-unignored files."""
    try:
        top = subprocess.run(["git", "-C", repo, "rev-parse", "--show-toplevel"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             universal_newlines=True)
        if top.returncode == 0 and \
                os.path.realpath(top.stdout.strip()) == os.path.realpath(repo):
            p = subprocess.run(["git", "-C", repo, "ls-files", "-z", "--cached", "--others",
                                "--exclude-standard"], stdout=subprocess.PIPE)
            names = p.stdout.decode("utf-8", "surrogateescape").split("\0")
            return sorted(n for n in set(names) if n and os.path.isfile(os.path.join(repo, n)))
    except OSError:
        pass
    out = []
    for dp, dns, fns in os.walk(repo):
        dns[:] = [d for d in dns if d not in (".git", "__pycache__", ".pytest_cache")]
        out += [os.path.relpath(os.path.join(dp, f), repo) for f in fns]
    return sorted(out)


class Tree(object):
    def __init__(self, repo):
        self.repo, self.files, self._text, self.anchors = repo, tracked_files(repo), {}, {}
        self.fileset, self.dirs, self.doc_map = set(self.files), set(), None
        for f in self.files:
            d = os.path.dirname(f)
            while d and d not in self.dirs:
                self.dirs.add(d)
                d = os.path.dirname(d)

    def data(self, rel):
        try:
            with open(os.path.join(self.repo, rel), "rb") as f:
                return f.read()
        except OSError:
            return b"\0"

    def text(self, rel, data=None, keep=False):
        """Decoded text, None for a binary file; kept for Markdown or `keep`."""
        if rel in self._text:
            return self._text[rel]
        data = self.data(rel) if data is None else data
        t = None if b"\0" in data[:8192] else data.decode("utf-8", "replace")
        if keep or rel.endswith(".md"):
            self._text[rel] = t
        return t

    def exists(self, rel):
        return rel in self.fileset or rel in self.dirs


def unfenced(text):
    """(line number, line) outside fenced code blocks."""
    fence = False
    for i, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith("```"):
            fence = not fence
        elif not fence:
            yield i, line


# ------------------------------------------------------------------- links
def gh_slug(text):
    """GitHub's anchor of a heading: link and code markup dropped, lowercase,
    punctuation but hyphens and underscores dropped, spaces as hyphens."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("`", "")
    return re.sub(r"[^\w\s-]", "", text.strip().lower()).replace(" ", "-")


def anchors(tree, rel):
    if rel not in tree.anchors:
        out, seen = set(), {}
        for _, line in unfenced(tree.text(rel) or ""):
            m = ATX_RE.match(line)
            if m:
                base = gh_slug(m.group(2))
                n = seen.get(base, 0)
                out.add(base if n == 0 else "%s-%d" % (base, n))
                seen[base] = n + 1
        tree.anchors[rel] = out
    return tree.anchors[rel]


def link_problems(tree):
    probs = []
    for rel in tree.files:
        if not (rel in (_A, _C) or rel.endswith(".md") and rel.startswith("skill/")):
            continue
        for n, line in unfenced(tree.text(rel) or ""):
            for m in LINK_RE.finditer(CODE_RE.sub("", line)):
                tgt = m.group(1).strip().split(" ")[0].strip("<>")
                if not tgt or tgt.startswith(("http://", "https://", "mailto:")):
                    continue
                where = "%s:%d" % (rel, n)
                fpart, _, apart = tgt.partition("#")
                path = os.path.normpath(os.path.join(os.path.dirname(rel), fpart)) \
                    if fpart else rel
                if path.startswith("..") or os.path.isabs(fpart) or not tree.exists(path):
                    probs.append("%s: missing link target '%s'" % (where, tgt))
                elif apart and path.endswith(".md") and apart.lower() not in \
                        anchors(tree, path) and gh_slug(apart) not in anchors(tree, path):
                    probs.append("%s: unresolved anchor '#%s' in %s" % (where, apart, path))
    return probs


# ---------------------------------------------- front matter and pointers
def front_matter(text):
    """(fields, raw field blocks, body) of a SKILL.md, or None.  Scalars may
    be plain, quoted or folded (> |)."""
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 3)
    if end < 0:
        if not text.rstrip().endswith("\n---"):
            return None
        end = len(text.rstrip()) - 4
    blocks, fields = [], {}
    for line in text[4:end].split("\n"):
        m = re.match(r"^([A-Za-z][\w-]*):", line)
        if m:
            blocks.append([m.group(1), [line]])
        elif blocks:
            blocks[-1][1].append(line)
    for key, lines in blocks:
        first = lines[0].split(":", 1)[1].strip()
        rest = [l.strip() for l in lines[1:] if l.strip() and not l.strip().startswith("#")]
        if first[:1] in (">", "|"):
            val = (" " if first[0] == ">" else "\n").join(rest)
        else:
            val = " ".join([first] + rest).strip()
            if val[:1] == '"':
                try:
                    val = json.loads(val)
                except ValueError:
                    val = val.strip('"')
            elif val[:1] == "'":
                val = val[1:-1].replace("''", "'")
        fields[key] = val
    return fields, blocks, text[end + 5:]


def canonical_skills(tree):
    """{skill directory: pointer name}: skill/<name> (skill/warmx, the entry
    skill, takes ENTRY_POINTER) and skill/stages/<name>."""
    out = {}
    for f in tree.files:
        parts = f.split("/")
        if parts[0] != "skill" or parts[-1] != "SKILL.md":
            continue
        if f == "skill/warmx/SKILL.md":
            out["skill/warmx"] = ENTRY_POINTER
        elif len(parts) == 3 and parts[1] not in NOT_SKILLS:
            out["skill/" + parts[1]] = "warmx-" + parts[1]
        elif len(parts) == 4 and f.startswith(_S):
            out[_S + parts[2]] = "warmx-" + parts[2]
    return out


def front_problems(tree):
    skills = canonical_skills(tree)
    probs = ["%s: a SKILL.md outside skill/<name>/ and skill/stages/<name>/" % f
             for f in tree.files if f.startswith("skill/")
             and os.path.basename(f) == "SKILL.md" and os.path.dirname(f) not in skills]
    stages = {f.split("/")[2] for f in tree.files if f.startswith(_S) and f.count("/") > 2}
    probs += ["%s%s/: a stage directory without SKILL.md" % (_S, s)
              for s in sorted(stages - {d.split("/")[-1] for d in skills})]
    tops = {f.split("/")[1] for f in tree.files if f.startswith("skill/") and f.count("/") > 1}
    probs += ["skill/%s/: a skill directory without SKILL.md" % t
              for t in sorted(tops - set(NOT_SKILLS)) if "skill/" + t not in skills]
    for d in sorted(skills):
        rel = d + "/SKILL.md"
        fm = front_matter(tree.text(rel) or "")
        if fm is None:
            probs.append("%s: no front matter (--- ... ---)" % rel)
            continue
        fields, _, body = fm
        if fields.get("name") != os.path.basename(d):
            probs.append("%s: name %r is not the directory name" % (rel, fields.get("name")))
        desc = fields.get("description") or ""
        if not desc.strip() or len(desc) > DESCRIPTION_MAX:
            probs.append("%s: description of %d characters (1 to %d)"
                         % (rel, len(desc.strip()), DESCRIPTION_MAX))
        probs += ["%s: front matter field %r is not allowed" % (rel, k)
                  for k in sorted(set(fields) - set(FRONT_FIELDS))]
        nb, nl = len(body.encode("utf-8")), body.count("\n")
        if nb > SKILL_MD_BYTES or nl > SKILL_MD_LINES:
            probs.append("%s: body of %d B and %d lines (ceiling %d B and %d lines)"
                         % (rel, nb, nl, SKILL_MD_BYTES, SKILL_MD_LINES))
    return probs


def expected_pointers(tree):
    """{pointer path: text} and the problems of colliding pointer names.  A
    pointer keeps the canonical front matter under its own name; its body
    sends the agent to the canonical file."""
    out, probs, owner = {}, [], {}
    for d, pname in sorted(canonical_skills(tree).items()):
        if pname in owner:
            probs.append("pointer name %s collides: %s and %s" % (pname, owner[pname], d))
            continue
        owner[pname] = d
        fm = front_matter(tree.text(d + "/SKILL.md") or "")
        if fm is None:
            continue
        lines = ["---", "name: " + pname]
        for key, raw in fm[1]:
            lines += [l for l in raw if l.strip()] if key != "name" else []
        lines += ["---", "", "Read `%s/SKILL.md` from the repository root in full and follow "
                  "it; resolve its relative links from `%s/`." % (d, d), ""]
        out[".claude/skills/%s/SKILL.md" % pname] = "\n".join(lines)
    return out, probs


def pointer_problems(tree):
    want, probs = expected_pointers(tree)
    for p, text in sorted(want.items()):
        if tree.text(p) != text:
            probs.append("%s: %s pointer (run --write-pointers)"
                         % (p, "stale" if p in tree.fileset else "missing"))
    return probs + ["%s: orphaned under .claude/skills/ (not a generated pointer)" % f
                    for f in tree.files if f.startswith(".claude/skills/") and f not in want]


def write_pointers(tree):
    want, probs = expected_pointers(tree)
    for p, text in sorted(want.items()):
        if tree.text(p) != text:
            os.makedirs(os.path.dirname(os.path.join(tree.repo, p)), exist_ok=True)
            with open(os.path.join(tree.repo, p), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            print("  wrote   " + p)
    for f in tree.files:
        if re.match(r"^\.claude/skills/warmx-[^/]+/SKILL\.md$", f) and f not in want:
            os.remove(os.path.join(tree.repo, f))
            if not os.listdir(os.path.dirname(os.path.join(tree.repo, f))):
                os.rmdir(os.path.dirname(os.path.join(tree.repo, f)))
            print("  removed " + f)
    for p in probs:
        print("    [FAIL] " + p)
    return 1 if probs else 0


def ceiling_problems(tree):
    probs = []
    for rel, cap in sorted(CEILINGS.items()):
        path = os.path.join(tree.repo, rel)
        if not os.path.isfile(path):
            probs.append("%s: a ceiling (%d B) names no file" % (rel, cap))
        elif os.path.getsize(path) > cap:
            probs.append("%s: %d B exceeds its ceiling of %d B" % (rel, os.path.getsize(path), cap))
    return probs


# ------------------------------------------------------- baselined counts
def heading_gaps(text):
    marks, pos, fence = [0], 0, False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
        elif not fence and ATX_RE.match(line):
            marks.append(pos)
        pos += len(line.encode("utf-8")) + 1
    return sum(1 for a, b in zip(marks, marks[1:] + [pos]) if b - a > HEADING_GAP)


def site_files(tree):
    """The tree's site files (SITE_EXEMPT*.env)."""
    return [f for f in tree.files if f.startswith(SITE_EXEMPT) and f.endswith(".env")]


def site_items(text):
    """(line number, key, value) of each KEY=value line of a site file, the value with
    one pair of enclosing quotes removed, as site_env.sh reads it."""
    out = []
    for n, line in enumerate((text or "").split("\n"), 1):
        m = _ENV_LINE.match(line.strip())
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
            val = val[1:-1]
        out.append((n, key, val))
    return out


def site_values(tree):
    """The literal strings of the tree's site files that no script may hold."""
    out = set()
    for f in site_files(tree):
        for _, key, val in site_items(tree.text(f)):
            for w in val.replace(":", " ").split():
                p = re.match(r"^/([\w.+-]+)/([\w.+-]+)", w)
                if p and p.group(1) not in _SYSTEM_DIRS:
                    out.add("/%s/%s" % p.groups())
            if key == "WARMX_MODULES":
                out.update(w for w in val.split() if len(w) >= 6)
            if key.endswith(("_HOST", "_HOSTS")):
                for w in val.split():
                    out.update(x.strip(".") for x in re.split(r"[*?\[\]]+", w)
                               if len(x.strip(".")) >= 6 and "." in x.strip("."))
                    if not re.search(r"[*?\[]", w) and len(w.split(".")[0]) >= 5:
                        out.add(w.split(".")[0])
            u = re.search(r"(?:^|\s)-u\s+([\w.-]{3,})", val)
            if u:
                out.add(u.group(1))
    return sorted(out)


def site_value_res(values):
    return tuple(re.compile(r"(?<![\w-])" + re.escape(v) + r"(?![\w])") for v in values)


def _path_forms(p):
    """The forms an absolute site path is compared in: normalised, a leading '//'
    collapsed (normpath keeps two), and with the symbolic links of this host
    resolved (an alias of a write root, such as a home link into the scratch file
    system, names the root)."""
    q = os.path.normpath(p)
    if q.startswith("//"):
        q = "/" + q.lstrip("/")
    return [q] + [r for r in (os.path.realpath(q),) if r != q]


def site_root_problems(tree):
    """A site file's value under that file's own write roots (SITE_ROOTS): each
    ':'- or whitespace-separated word of a value that is an absolute path, compared
    by path component in each of its forms (_path_forms()) with each form of a root:
    a campaign directory is temporary, so no key may name it as an input."""
    probs = []
    for f in site_files(tree):
        items = site_items(tree.text(f))
        roots = [(k, os.path.normpath(v), _path_forms(v)) for _, k, v in items
                 if k in SITE_ROOTS and v.startswith("/")]
        for n, key, val in items:
            if key in SITE_ROOTS:
                continue
            for p in val.replace(":", " ").split():
                if not p.startswith("/"):
                    continue
                qs = _path_forms(p)
                for rk, r, rs in roots:
                    if any(q == x or q.startswith(x.rstrip("/") + "/")
                           for q in qs for x in rs):
                        probs.append("%s:%d: %s names %s under %s (%s), a write root "
                                     "whose contents are temporary" % (f, n, key, p, rk, r))
                        break
    return probs


def site_strings(text, extra=(), machine_only=False):
    """The site strings of TEXT: SITE_RES and LEAK_RE matches (MACHINE_RES alone where
    `machine_only`), and the matches of the EXTRA patterns (site_value_res()) that
    overlap none of those, overlapping ones counted once."""
    res = MACHINE_RES if machine_only else SITE_RES
    n = sum(len(rx.findall(text)) for rx in res)
    if extra:
        held = [m.span() for rx in res for m in rx.finditer(text)]
        merged = []
        for a, b in sorted(m.span() for rx in extra for m in rx.finditer(text)):
            if merged and a < merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        n += sum(1 for a, b in merged if not any(a < y and x < b for x, y in held))
    if machine_only:
        return n
    low = text.lower()
    return n + (len(LEAK_RE.findall(text)) if any(h in low for h in _LEAK_HINTS) else 0)


def status_lines(text):
    """Line numbers that copy a tracker status beside an issue number."""
    return [n for n, line in unfenced(text) if any(rx.search(line) for rx in STATUS_RES)
            or ISSUE_RE.search(line) and (STATUS_FIELD.search(line) or line.lstrip()[:1] == "|"
                                          and any(STATUS_CELL.match(c) for c in line.split("|")))]


def measure(tree):
    """{count: {path: n}} over each count's scope, and the unresolved doc-map
    paths: long lines in the Markdown of skill/ and the agent files; heading
    gaps in reference Markdown; site strings in every text file of SITE_SCOPE
    and the agent files (machine strings alone in SITE_MACHINE_ONLY); status
    lines in the agent files, SKILL.md and knowledge-map.md."""
    m = {c: {} for c in COUNTS}
    values = site_values(tree)
    extra = site_value_res(values)
    hints = _SITE_HINTS + tuple(v.lower().encode() for v in values)
    for f in tree.files:
        md = f.endswith(".md")
        if not (f.startswith(SITE_SCOPE) or f in (_A, _C)):
            continue
        # SITE_MACHINE_ONLY holds site strings alone; the other counts keep
        # skill/, .claude/skills/ and the agent files
        machine = f.startswith(SITE_MACHINE_ONLY)
        rest = not machine
        if md:
            text = tree.text(f)
        else:
            data = tree.data(f)
            low = data.lower()
            if f.startswith(SITE_EXEMPT) or not any(h in low for h in hints):
                continue
            text = tree.text(f, data)
        if text is None:
            continue
        n = {"long_lines": rest and md and not f.startswith(".claude/")
             and sum(1 for l in text.split("\n") if len(l) > LONG_LINE),
             "heading_gaps": md and f.startswith("skill/") and "/reference/" in f
             and heading_gaps(text),
             "site_strings": not f.startswith(SITE_EXEMPT)
             and site_strings(text, () if md else extra, machine),
             "tracker_status": rest and (f in (_A, _C) or os.path.basename(f) in
                                         ("SKILL.md", "knowledge-map.md"))
             and len(status_lines(text))}
        for k, v in n.items():
            if v:
                m[k][f] = int(v)
    m["doc_map"] = doc_map_unresolved(tree)
    return m


def load_baseline(repo):
    try:
        with open(os.path.join(repo, BASELINE)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def baseline_problems(measured, base):
    """Problems of the measured counts against the baseline, and the number
    of baseline entries that could be lowered (the doc map's unresolved paths
    included; their problems are doc_map_problems())."""
    probs, slack = [], 0
    for cat in COUNTS:
        allowed = base.get(cat, {})
        for f, n in sorted(measured[cat].items()):
            if n > allowed.get(f, 0):
                probs.append("%s: %d %s, the baseline %s" % (
                    f, n, cat.replace("_", " "),
                    "allows %d" % allowed[f] if f in allowed else "lists no such file"))
        slack += sum(1 for f, n in allowed.items() if measured[cat].get(f, 0) < n)
    return probs, slack + len(set(base.get("doc_map", [])) - set(measured["doc_map"]))


def update_baseline(tree):
    measured, base = measure(tree), load_baseline(tree.repo)
    probs = baseline_problems(measured, base)[0] + doc_map_problems(tree, base) \
        if base is not None else []
    for p in probs:
        print("    [FAIL] " + p)
    if probs:
        print("  refused: the baseline may only shrink")
        return 1
    out = {"_about": "Counts that may only shrink; lowered by check_skillset.py "
                     "--update-baseline, which refuses to raise one or add a file."}
    out.update((c, dict(sorted(measured[c].items()))) for c in COUNTS)
    out["doc_map"] = sorted(measured["doc_map"])
    with open(os.path.join(tree.repo, BASELINE), "w") as f:
        f.write(json.dumps(out, indent=1) + "\n")
    print("  wrote %s: %s, doc_map %d" % (BASELINE, ", ".join(
        "%s %d" % (c, sum(out[c].values())) for c in COUNTS), len(out["doc_map"])))
    return 0


# ---------------------------------------------------------------- doc map
def doc_map_shape(data):
    """The shape problems of a loaded doc map (one string each, naming the row):
    the keys DOC_MAP_KEYS with schema_version 1; map a non-empty list of rows
    of the keys DOC_MAP_ROW_KEYS; a name matching DOC_MAP_NAME_RE, used once;
    match and docs non-empty lists of non-empty strings; no glob in docs.
    doc_impact.py reads a map only when this returns nothing."""
    if not isinstance(data, dict):
        return ["the document is not a mapping of schema_version and map"]
    probs = ["unknown key %r (the keys are %s)" % (k, ", ".join(DOC_MAP_KEYS))
             for k in data if k not in DOC_MAP_KEYS]
    if data.get("schema_version") != 1:
        probs.append("schema_version is %r, not 1" % (data.get("schema_version"),))
    rows = data.get("map")
    if not (isinstance(rows, list) and rows):
        return probs + ["map is not a non-empty list of rows"]
    seen = set()
    for k, row in enumerate(rows):
        if not isinstance(row, dict):
            probs.append("map[%d]: not a mapping of %s" % (k, ", ".join(DOC_MAP_ROW_KEYS)))
            continue
        name = row.get("name")
        where = name if isinstance(name, str) and name else "map[%d]" % k
        if not (isinstance(name, str) and DOC_MAP_NAME_RE.match(name)):
            probs.append("%s: name %r is not of the form %s" % (where, name,
                                                                 DOC_MAP_NAME_RE.pattern))
        elif name in seen:
            probs.append("%s: a second row of this name" % name)
        seen.add(name)
        probs += ["%s: unknown key %r (a row's keys are %s)" % (where, key, ", ".join(
            DOC_MAP_ROW_KEYS)) for key in row if key not in DOC_MAP_ROW_KEYS]
        for key in ("match", "docs"):
            v = row.get(key)
            if not (isinstance(v, list) and v and all(isinstance(p, str) and p for p in v)):
                probs.append("%s: %s is not a non-empty list of paths" % (where, key))
            elif key == "docs":
                probs += ["%s: docs %s is a glob (a document is named by its path)"
                          % (where, p) for p in v if any(c in p for c in "*?[")]
    return probs


def doc_map_rows(tree):
    """(rows, shape problems) of the tree's doc map, read once per tree: no rows
    when the map is absent, unreadable or of the wrong shape.  An absent map is
    a problem only where the tree holds the develop stage."""
    if tree.doc_map is None:
        path = os.path.join(tree.repo, DOC_MAP)
        rows, probs = [], []
        if not os.path.isfile(path):
            if _S + "develop/SKILL.md" in tree.fileset:
                probs = ["%s is missing (the develop stage's doc map)" % DOC_MAP]
        else:
            try:
                data = yaml_subset.load_file(path)
                probs = ["%s: %s" % (DOC_MAP, p) for p in doc_map_shape(data)]
                rows = [] if probs else data["map"]
            except yaml_subset.YamlSubsetError as e:
                probs = ["%s:%s: %s" % (DOC_MAP, e.line, e.message)]
            except OSError as e:
                probs = ["%s: cannot be read (%s)" % (DOC_MAP, e)]
        tree.doc_map = (rows, probs)
    return tree.doc_map


def doc_map_unresolved(tree):
    """'row: key path' of each doc-map path or glob that matches no file."""
    out = set()
    for row in doc_map_rows(tree)[0]:
        for key in ("match", "docs"):
            for p in row[key]:
                if not (any(fnmatch.fnmatchcase(f, p) for f in tree.files)
                        if any(c in p for c in "*?[") else tree.exists(p.rstrip("/"))):
                    out.add("%s: %s %s" % (row["name"], key, p))
    return sorted(out)


def doc_map_problems(tree, base=None):
    """The doc map's shape problems, then each path or glob that matches no file
    and that the baseline's doc_map list (BASE, else lint_baseline.json) does
    not hold."""
    base = load_baseline(tree.repo) if base is None else base
    known = set((base or {}).get("doc_map", []))
    return doc_map_rows(tree)[1] + ["%s: %s resolves to no file" % (DOC_MAP, row)
                                    for row in doc_map_unresolved(tree) if row not in known]


# ---------------------------------------------------------- validate stage
def names_file(text, base):
    """True when `text` names the file `base` as a token, not inside a longer
    name: no word character, '.' or '-' before it, and no word character, '-'
    or '.<word>' after it (twin_compare.py is not named by ion_twin_compare.py)."""
    return re.search(r"(?<![\w.-])" + re.escape(base) + r"(?![\w-]|\.\w)", text) is not None


def staged_assets(tree):
    """({file names under assets/ that are named}, problems): the value up to
    ':' of a staging record (ASSET_RECORDS) in a manifest row, and a path
    assets/<name> or $ASSETS/<name> in a runner's code outside its comments.
    Comment lines, other columns and other keys name nothing."""
    out, probs = set(), []
    for rel, column, keys in ASSET_RECORDS:
        rel = VALIDATE + rel
        text = tree.text(rel, keep=True) if rel in tree.fileset else None
        rows = [l.split("\t") for l in (text or "").split("\n")
                if l.strip() and not l.startswith("#")]
        if rows and column not in rows[0]:
            probs.append("%s: the header names no column %r" % (rel, column))
            continue
        col = rows[0].index(column) if rows else 0
        for cols in rows[1:]:
            for kv in (cols[col].split() if col < len(cols) else []):
                k, eq, v = kv.partition("=")
                if eq and k in keys:
                    out.add(v.split(":")[0])
    for rel in ASSET_RUNNERS:
        text = tree.text(VALIDATE + rel, keep=True) if VALIDATE + rel in tree.fileset else None
        code = SH_COMMENT_RE.sub(r"\1", text or "")
        out.update(m.group(1).rstrip(".") for m in ASSET_PATH_RE.finditer(code))
    return out, probs


def validate_problems(tree):
    """entries.tsv: a header `path kind consumer task`, then one tab-separated
    row per file: its repository path (never a pattern, so that a new file is
    refused until a row admits it), a kind of ENTRY_KINDS, the repository path
    of its consumer, whose text names the file's base name (names_file) unless
    the kind is one of UNNAMED_KINDS, and the recurring task it serves.  Every
    file under assets/ is named by staged_assets()."""
    stage = [f for f in tree.files if f.startswith(VALIDATE)]
    if not stage:
        return []
    probs, entries = [], VALIDATE + "entries.tsv"
    listed = {f: [] for f in stage if not f.startswith((VALIDATE + "tests/",
                                                         VALIDATE + "assets/"))}
    text = tree.text(entries, keep=True) if entries in tree.fileset else None
    if text is None:
        probs.append("%s is missing: list each file of the stage outside tests/ and assets/"
                     % entries)
    rows = [(n, l.split("\t")) for n, l in enumerate((text or "").split("\n"), 1)
            if l.strip() and not l.startswith("#")]
    if rows and rows[0][1] != ["path", "kind", "consumer", "task"]:
        probs.append("%s:%d: the header must read path, kind, consumer, task" % (entries, rows[0][0]))
    for n, cols in rows[1:]:
        where = "%s:%d" % (entries, n)
        if len(cols) != 4 or not all(c.strip() for c in cols):
            probs.append("%s: a row needs four non-empty columns" % where)
            continue
        path, kind, consumer = cols[:3]
        if any(c in path for c in "*?["):
            probs.append("%s: %s is a pattern; list each file in a row of its own" % (where, path))
            continue
        if path in listed:
            listed[path].append(n)
        ctext = tree.text(consumer, keep=True) if consumer in tree.fileset else None
        probs += ["%s: %s" % (where, p) for p, bad in (
            ("%s is no file of the stage outside tests/ and assets/" % path, path not in listed),
            ("kind %r is not one of %s" % (kind, ", ".join(ENTRY_KINDS)), kind not in ENTRY_KINDS),
            ("consumer %s is not a file" % consumer, ctext is None),
            ("consumer %s does not name %s" % (consumer, os.path.basename(path)),
             ctext is not None and path in listed and kind not in UNNAMED_KINDS
             and not names_file(ctext, os.path.basename(path)))) if bad]
    if text is not None:
        probs += ["%s: %s %s" % (f, "listed by the rows at lines" if ns else "not listed in",
                                 ", ".join(map(str, ns)) if ns else entries)
                  for f, ns in sorted(listed.items()) if len(ns) != 1]
    staged, sprobs = staged_assets(tree)
    return probs + sprobs + [
        "%s: an asset no manifest staging record or runner path names" % f for f in stage
        if f.startswith(VALIDATE + "assets/") and os.path.basename(f) not in staged]


# --------------------------------------------------------------- batteries
def runner_lists(text, where):
    """({name: [record names]}, problems) of the runner's RUNNER_LISTS, read
    as manifest_reader.py runner_list() reads them: exactly one assignment
    NAME="..." at the start of a line, the value free to span lines (a
    backslash-newline removed), whitespace-split names [a-z][a-z0-9_]*."""
    lists, probs = {}, []
    for name in RUNNER_LISTS:
        got = re.findall(r'^%s="([^"]*)"' % name, text, re.M)
        names = got[0].replace("\\\n", "").split() if len(got) == 1 else []
        bad = [n for n in names if not RECORD_NAME_RE.match(n)]
        if len(got) != 1:
            probs.append('%s: the list %s="..." is %s' % (
                where, name, "absent" if not got else "assigned %d times" % len(got)))
        elif not names or bad:
            probs.append("%s: the list %s %s" % (where, name, "is empty" if not names else
                                                  "holds what is no record name: " + " ".join(bad)))
        else:
            lists[name] = names
    return lists, probs


def manifest_parts(text, first):
    """(header text, column names, rows, comments) of a battery manifest: the
    header is the lines above the column header (the first line that begins
    with `first` and a tab); rows are (line number, columns) of the data lines
    after it; comments are (line number, line, block subject or None) of its
    '#' lines that are no block delimiter ('# >>> <subject>' opens a block,
    '# <<< <subject>' closes it)."""
    lines = text.split("\n")
    at = next((i for i, l in enumerate(lines) if l.startswith(first + "\t")), None)
    if at is None:
        return None
    rows, comments, block = [], [], None
    for n, line in enumerate(lines[at + 1:], at + 2):
        if line.startswith("# >>> "):
            block = line[6:].strip()
        elif line.startswith("# <<< "):
            block = None
        elif line.startswith("#"):
            comments.append((n, line, block))
        elif line.strip():
            rows.append((n, line.split("\t")))
    return "\n".join(lines[:at]), lines[at].split("\t"), rows, comments


def table_lines(text, heading):
    """[(line number, line)] of the table in the section that the heading
    line opens, up to the next heading outside a fence; None without it."""
    out, inside, fence = None, False, False
    for n, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith("```"):
            fence = not fence
        if not fence and ATX_RE.match(line):
            if inside:
                break
            inside = line.strip() == heading
            out = [] if inside else out
        elif inside and line.startswith("|"):
            out.append((n, line))
    return out


def prose_problems(where, what, text):
    """A reading or history (HISTORY_RE) in one cell or line."""
    m = HISTORY_RE.search(text)
    return ["%s: %s holds a reading or history (%r)" % (where, what, m.group(0))] if m else []


def header_drift(rel, head, lists):
    """The battery.tsv header against the runner's lists: every name of
    RUN_RECORDS and DIR_RECORDS (and del=) stated as '<name>=', every reason
    of REP_REASONS named, and no record line ('#' and 18 spaces, the record
    column) naming a record no list holds."""
    if not all(k in lists for k in RUNNER_LISTS):
        return []
    recs = set(lists["RUN_RECORDS"]) | set(lists["DIR_RECORDS"])
    stated = set(STATED_RE.findall(head))
    probs = ["%s: header: the record %s= of %s is not stated" % (
        rel, n, "RUN_RECORDS" if n in lists["RUN_RECORDS"] else "DIR_RECORDS" if n != "del"
        else "the staging records") for n in sorted((recs | {"del"}) - stated)]
    probs += ["%s: header: a record line names %s=, which no list of %s holds" % (rel, n, RUNNER)
              for n in sorted(set(HEADER_RECORD_RE.findall(head)) - recs - {"del"})]
    probs += ["%s: header: the reason %s of REP_REASONS is not named" % (rel, r)
              for r in lists["REP_REASONS"] if not re.search(r"\b%s\b" % re.escape(r), head)]
    return probs


def battery_problems(tree):
    """The prose bounds and the grammar's one home (module docstring,
    'batteries'); each file is read only where the tree holds it."""
    probs, lists = [], {}
    rrel = VALIDATE + RUNNER
    rtext = tree.text(rrel, keep=True) if rrel in tree.fileset else None
    if rtext is not None:
        lists, lprobs = runner_lists(rtext, rrel)
        probs += lprobs
        size = 0
        for line in rtext.split("\n"):
            if line.strip() and not line.startswith("#"):
                break
            size += len(line.encode("utf-8")) + 1
        if size > RUNNER_HEADER_BYTES:
            probs.append("%s: the header (the leading comment lines) is %d B (ceiling %d B)"
                         % (rrel, size, RUNNER_HEADER_BYTES))
    for rel, first, column, cap in PURPOSES:
        rel = VALIDATE + rel
        text = tree.text(rel, keep=True) if rel in tree.fileset else None
        parts = manifest_parts(text, first) if text is not None else None
        if text is not None and (parts is None or column not in parts[1]):
            probs.append("%s: no column header naming the column %r" % (rel, column))
        if parts is None or column not in parts[1]:
            continue
        head, cols, rows, comments = parts
        col = cols.index(column)
        for n, cells in rows:
            cell, where = (cells[col] if col < len(cells) else ""), "%s:%d" % (rel, n)
            if len(cell.encode("utf-8")) > cap:
                probs.append("%s: the %s cell of %s is %d B (cap %d B)"
                             % (where, column, cells[0], len(cell.encode("utf-8")), cap))
            probs += prose_problems(where, "the %s cell of %s" % (column, cells[0]), cell)
            if DANGLING_RE.search(cell):
                probs.append("%s: the %s cell of %s ends in a dangling tail (%r)"
                             % (where, column, cells[0], cell[-12:]))
        blocks = {}
        for n, line, block in comments:
            if block is not None:
                blocks[block] = blocks.get(block, 0) + len(line.encode("utf-8")) + 1
            probs += prose_problems("%s:%d" % (rel, n), "a comment line", line)
        probs += ["%s: the comment of block %r is %d B (cap %d B)" % (rel, b, n, BLOCK_COMMENT_BYTES)
                  for b, n in sorted(blocks.items()) if n > BLOCK_COMMENT_BYTES]
        if rel == VALIDATE + PURPOSES[0][0]:
            probs += header_drift(rel, head, lists)
            size = len(head.encode("utf-8")) + 1 if head else 0
            if size > MANIFEST_HEADER_BYTES:
                probs.append("%s: the header (the lines above the column header) is %d B "
                             "(ceiling %d B)" % (rel, size, MANIFEST_HEADER_BYTES))
    for rel, heading, cap in README_TABLES:
        rel = VALIDATE + rel
        text = tree.text(rel) if rel in tree.fileset else None
        table = table_lines(text, heading) if text is not None else None
        if text is not None and not table:
            probs.append("%s: no table under the heading %r" % (rel, heading))
        size = sum(len(line.encode("utf-8")) + 1 for _, line in table or [])
        if size > README_TABLE_BYTES:
            probs.append("%s: the table under %r is %d B (ceiling %d B)"
                         % (rel, heading, size, README_TABLE_BYTES))
        for n, line in (table or [])[2:]:
            for cell in re.split(r"(?<!\\)\|", line.strip())[1:-1]:
                cell, where = cell.strip(), "%s:%d" % (rel, n)
                if len(cell.encode("utf-8")) > cap:
                    probs.append("%s: a table cell of %d B (cap %d B): %s..."
                                 % (where, len(cell.encode("utf-8")), cap, cell[:40]))
                probs += prose_problems(where, "a table cell", cell)
    return probs


# -------------------------------------------------------------- row lists
def list_records(field):
    """{key: [values]} of the whitespace-separated key=value tokens of a field."""
    out = {}
    for kv in field.split():
        k, eq, v = kv.partition("=")
        if eq:
            out.setdefault(k, []).append(v)
    return out


def _arm_of(d):
    """The row an arm directory <arm>_old or <arm>_new names."""
    a, _, b = d.rpartition("_")
    return a if a and b in ("old", "new") else d


def amr_reads(vehicle, extra):
    """[(row, how)] of the rows an AMR battery row reads: the inputs of a
    directive (vehicle '<kind>:<arm>_<build>+...'), its restart source, and
    the rows its records read as battery_lib.sh sel_refs() reads them (the
    runner refuses a selection without them)."""
    out = []
    m = DIRECTIVE_RE.match(vehicle)
    if m:
        out += [(_arm_of(d), "an input of its %s: directive" % m.group(1))
                for d in m.group(2).split("+")]
    for k, vals in sorted(list_records(extra).items()):
        for v in vals:
            if k == "restart_from" or k in SEL_PLAIN:
                refs = [v]
            elif k == "dose":
                refs = [v.split(":")[0]]
            elif k in ("smap", "smapchk"):
                refs = [_arm_of(v.split(":")[0])]
            elif k in ("abg_cons", "hcons"):
                t = v.split(":")
                refs = [t[i + 1] for i in range(len(t) - 1)
                        if t[i] in ("exceed", "twin") and re.match(r"[A-Za-z]", t[i + 1])]
            else:
                refs = []
            how = "its restart source" if k == "restart_from" else "its record %s=" % k
            out += [(r, how) for r in refs if r]
    return out


def posture_ties(extra):
    """The rows the records of POSTURE_TIES in an AMR row's extra cell name:
    the whole value of ztb_ctl=, ztw_diff= and ctl_of=, and the arm of the
    exceed form of hcons= (':exceed:<arm>', or ':twin:<arm>:...' ending in
    ':exceed')."""
    out = set()
    for k, vals in list_records(extra).items():
        for v in vals if k in POSTURE_TIES else []:
            if k == "hcons":
                t = v.split(":")
                lead = ("exceed", "twin") if t[-1] == "exceed" else ("exceed",)
                out |= {t[i + 1] for i in range(len(t) - 1) if t[i] in lead
                        and re.match(r"[A-Za-z]", t[i + 1])}
            elif v:
                out.add(v)
    return out


def verify_reads(stage):
    """[(row, how)] of the rows a verify row reads, as run_verify.sh
    members_check() reads them: ladder=<coarse>,<mid>~..., pair=<row>~...,
    xid=<kind>:<row>[,...] and restart_from=<row>.  Every other stage token
    is a value, never a row."""
    out, recs = [], list_records(stage)
    for v in recs.get("ladder", []):
        out += [(r, "a member of its ladder=") for r in v.split("~")[0].split(",")]
    out += [(v.split("~")[0], "its pair= partner") for v in recs.get("pair", [])]
    for v in recs.get("xid", []):
        out += [(e.split(":", 1)[-1], "its xid= forest row") for e in v.split(",")]
    out += [(v, "its restart source") for v in recs.get("restart_from", [])]
    return [(r, how) for r, how in out if r]


def read_list(text):
    """([(line number, name, flag)], [(line number, problem)]) of a row list."""
    rows, probs = [], []
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) > 2:
            probs.append((n, "%d tab-separated fields (a row name, then at most the flag %s)"
                          % (len(cols), "/".join(LIST_FLAGS))))
            continue
        flag = cols[1] if len(cols) == 2 else ""
        if len(cols) == 2 and flag not in LIST_FLAGS:
            probs.append((n, "the flag %r is not one of %s" % (flag, ", ".join(LIST_FLAGS))))
        if not re.match(r"^[A-Za-z0-9_]+$", cols[0]):
            probs.append((n, "%r is not a bare row name" % cols[0]))
            continue
        rows.append((n, cols[0], flag))
    return rows, probs


def list_problems(tree):
    """Each battery directory of LISTS whose manifest the tree holds holds
    core.list and extended.list (read_list()): every name a row of the
    manifest, once in its list and in one list of the directory, and every
    row of the manifest named by one of them; a core list closed under the
    rows its rows read (amr_reads(), verify_reads()), and the two lists
    together closed, and likewise the rows flagged d, none of which names a
    record of BOUND_RECORDS; a carried_fail row (verify.tsv) in extended.list
    only; each list of exactly its LIST_CEILINGS count of names.  A
    rep=posture row (battery.tsv) is admitted only as a control: a record of
    POSTURE_TIES (posture_ties()) of it names a listed gated row (a row of
    GATED_CLASSES with no rep= and no expect_fail= record), or such a row's
    record names it -- in its own list, or in core.list for an extended
    row."""
    probs = []
    for d, manifest, first, read_col, refused in LISTS:
        mrel, rels = VALIDATE + d + "/" + manifest, [VALIDATE + d + "/" + f for f in LIST_FILES]
        if mrel not in tree.fileset:
            probs += ["%s: a row list beside no manifest %s" % (r, mrel)
                      for r in rels if r in tree.fileset]
            continue
        parts = manifest_parts(tree.text(mrel, keep=True) or "", first)
        if parts is None or read_col not in parts[1]:
            probs.append("%s: no column header naming the column %r" % (mrel, read_col))
            continue
        cols = parts[1]
        rows = {c[0]: c for _, c in parts[2]}
        row_at = {c[0]: n for n, c in parts[2]}
        rc, vc = cols.index(read_col), cols.index("vehicle") if "vehicle" in cols else 1
        kc = cols.index("class") if "class" in cols else None

        def reads(name):
            c = rows[name]
            f = c[rc] if rc < len(c) else ""
            return amr_reads(c[vc] if vc < len(c) else "", f) if manifest == "battery.tsv" \
                else verify_reads(f)

        def refused_row(name):
            c = rows[name]
            return refused in (c[rc].split() if rc < len(c) else [])

        def gated_row(name):
            c = rows[name]
            recs = c[rc].split() if rc < len(c) else []
            return kc is not None and kc < len(c) and c[kc] in GATED_CLASSES and not any(
                r.startswith(("rep=", "expect_fail=")) for r in recs)

        def record_ties(name):
            c = rows[name]
            return posture_ties(c[rc] if rc < len(c) else "") \
                if refused == "rep=posture" else set()
        listed = []
        for rel in rels:
            if rel not in tree.fileset:
                probs.append("%s is missing (each battery directory holds %s)"
                             % (rel, " and ".join(LIST_FILES)))
                listed.append([])
                continue
            got, lprobs = read_list(tree.text(rel, keep=True) or "")
            probs += ["%s:%d: %s" % (rel, n, p) for n, p in lprobs]
            if not got and not lprobs:
                probs.append("%s names no row (a runner given no name runs its whole manifest)"
                             % rel)
            first_at, keep = {}, []
            for n, name, flag in got:
                where = "%s:%d" % (rel, n)
                if name not in rows:
                    probs.append("%s: %s is no row of %s" % (where, name, mrel))
                elif name in first_at:
                    probs.append("%s: %s is listed again (first at line %d)"
                                 % (where, name, first_at[name]))
                else:
                    first_at[name] = n
                    keep.append((n, name, flag))
            cap = LIST_CEILINGS[d + "/" + os.path.basename(rel)]
            if len(got) > cap:
                probs.append("%s: %d names exceed its ceiling of %d (%s)"
                             % (rel, len(got), cap, LIST_CEILING_HOW))
            elif len(got) < cap:
                probs.append("%s: %d names, below its ceiling of %d (%s)"
                             % (rel, len(got), cap, LIST_CEILING_LOW))
            listed.append(keep)
        if any(rel not in tree.fileset for rel in rels):
            continue                    # closure is read on the two lists together
        core, ext = listed
        cset, eset = {nm for _, nm, _ in core}, {nm for _, nm, _ in ext}
        for rel, mine, pool in ((rels[0], core, cset), (rels[1], ext, cset | eset)):
            gated = {nm for nm in pool if gated_row(nm)}
            for n, nm, _ in mine:
                if not refused_row(nm):
                    continue
                if refused == "carried_fail":
                    if rel == rels[0]:
                        probs.append("%s:%d: %s is a carried_fail row, which only %s holds"
                                     % (rel, n, nm, LIST_FILES[1]))
                elif not (record_ties(nm) & gated or any(
                        nm in record_ties(g) for g in gated)):
                    probs.append("%s:%d: %s is a %s row, which no record ties to a listed "
                                 "gated row" % (rel, n, nm, refused))
        cdbg = {nm for _, nm, f in core if f == "d"}
        udbg = cdbg | {nm for _, nm, f in ext if f == "d"}
        probs += ["%s:%d: %s is also listed in %s" % (rels[1], n, nm, rels[0])
                  for n, nm, _ in ext if nm in cset]
        probs += ["%s:%d: %s is in no list (%s)" % (mrel, row_at[nm], nm, " or ".join(LIST_FILES))
                  for nm in rows if nm not in cset | eset]
        for rel, mine, have, dbg, which in ((rels[0], core, cset, cdbg, "this core list"),
                                            (rels[1], ext, cset | eset, udbg,
                                             "%s or this list" % LIST_FILES[0])):
            for n, nm, f in mine:
                probs += ["%s:%d: %s reads %s (%s), not in %s" % (rel, n, nm, r, how, which)
                          for r, how in reads(nm) if r not in have]
                # the debug subset runs alone: a row flagged d reads only rows flagged d
                probs += ["%s:%d: %s reads %s (%s), not flagged d" % (rel, n, nm, r, how)
                          for r, how in reads(nm) if f == "d" and r in have and r not in dbg]
                recs = rows[nm][rc].split() if f == "d" and rc < len(rows[nm]) else []
                probs += ["%s:%d: %s is flagged d and reads a registered bound (%s): %s"
                          % (rel, n, nm, r, BOUND_HOW) for r in recs if r.startswith(BOUND_RECORDS)]
    return probs


# ------------------------------------------------------------ design records
def in_pattern(rel, pattern):
    """fnmatch with each '*' inside one path component (fnmatch's crosses '/')."""
    return rel.count("/") == pattern.count("/") and fnmatch.fnmatchcase(rel, pattern)


def headings(text):
    """[(level, title, byte offset)] outside fences, closed by (0, "", end)."""
    heads, fence, offset = [], False, 0
    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        m = None if fence else ATX_RE.match(line)
        if m:
            heads.append((len(m.group(1)), m.group(2), offset))
        offset += len(line.encode("utf-8")) + 1
    return heads + [(0, "", offset)]


def record_problems(tree):
    """A topic file (TOPICS) holds exactly one "## " section, whose next two
    headings are "### Rules" (at most RULES_BYTES up to "### Record") and
    "### Record", within TOPIC_BYTES.  An index (RECORDS) holds no "### Rules"
    or "### Record" heading, stays within INDEX_BYTES and links each topic file
    of its directory arch-<x>/ exactly once and no topic file of another
    record (a missing target is the links check's); a topic directory has its
    index."""
    probs = []
    indexes = sorted(f for f in tree.files if in_pattern(f, RECORDS))
    topics = sorted(f for f in tree.files if in_pattern(f, TOPICS))
    for rel in topics:
        size = len(tree.data(rel))
        if size > TOPIC_BYTES:
            probs.append("%s: %d B exceeds the topic ceiling of %d B" % (rel, size, TOPIC_BYTES))
        heads = headings(tree.text(rel, keep=True) or "")
        sections = [i for i, h in enumerate(heads) if h[0] == 2]
        if len(sections) != 1:
            probs.append("%s: a topic file holds %d \"## \" sections, not exactly one"
                         % (rel, len(sections)))
        for i in sections[:1]:
            title, nxt = heads[i][1], heads[i + 1:i + 3]
            if len(nxt) < 2 or nxt[0][:2] != (3, "Rules") or nxt[1][:2] != (3, "Record"):
                probs.append("%s: section %r does not open with \"### Rules\" then \"### Record\""
                             % (rel, title))
            elif nxt[1][2] - nxt[0][2] > RULES_BYTES:
                probs.append("%s: the Rules block of %r is %d B (ceiling %d B)"
                             % (rel, title, nxt[1][2] - nxt[0][2], RULES_BYTES))
    for rel in indexes:
        size, text = len(tree.data(rel)), tree.text(rel, keep=True) or ""
        if size > INDEX_BYTES:
            probs.append("%s: %d B exceeds the index ceiling of %d B" % (rel, size, INDEX_BYTES))
        probs += ["%s: an index holds a \"### %s\" heading (a topic file's)" % (rel, title)
                  for level, title, _ in headings(text) if (level, title) in
                  ((3, "Rules"), (3, "Record"))]
        own, linked = rel[:-len(".md")] + "/", {}
        for _, line in unfenced(text):
            for m in LINK_RE.finditer(CODE_RE.sub("", line)):
                tgt = m.group(1).strip().split(" ")[0].strip("<>").partition("#")[0]
                path = os.path.normpath(os.path.join(os.path.dirname(rel), tgt)) if tgt else rel
                if in_pattern(path, TOPICS):
                    linked[path] = linked.get(path, 0) + 1
        for path, n in sorted(linked.items()):
            if not path.startswith(own):
                probs.append("%s: links %s, a topic file of another record" % (rel, path))
            elif n > 1:
                probs.append("%s: links the topic file %s %d times (exactly once)" % (rel, path, n))
        probs += ["%s: does not link its topic file %s" % (rel, t)
                  for t in topics if t.startswith(own) and t not in linked]
    probs += ["%s/: a topic directory without its index %s.md" % (d, d)
              for d in sorted({os.path.dirname(t) for t in topics}) if d + ".md" not in indexes]
    return probs


# ---------------------------------------------------------- tasks and fatal
def task_problems(tree, show=False):
    """The tasks whose load exceeds its ceiling or names a missing file; a tuple of a
    task's paths is one file of several, counted at the largest."""
    probs = []
    for name, files, cap in TASKS:
        size = 0
        for item in files:
            group = item if isinstance(item, tuple) else (item,)
            probs += ["task %s: %s is missing" % (name, f) for f in group
                      if f not in tree.fileset]
            size += max([os.path.getsize(os.path.join(tree.repo, f)) for f in group
                         if f in tree.fileset] or [0])
        if size > cap:
            probs.append("task %s: %d B to load exceeds its ceiling of %d B" % (name, size, cap))
        if show:
            print("  %-15s %7d B of %7d B  %s" % (name, size, cap, " ".join(
                "the largest of {%s}" % ", ".join(f) if isinstance(f, tuple) else f
                for f in files)))
    return probs


def list_tasks(tree):
    for p in task_problems(tree, show=True):
        print("    [FAIL] " + p)
    return 0


def fatal_token_problems(tree):
    """gen_fatal_tokens.py --check of the checked tree, its [FAIL] lines folded in."""
    gen = os.path.join(tree.repo, "skill", "warmx", "scripts", "gen_fatal_tokens.py")
    if not os.path.isfile(gen):
        return []
    p = subprocess.run([sys.executable, gen, "--check"], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    if p.returncode == 0:
        return []
    return ["gen_fatal_tokens.py --check: " + l.strip()
            for l in p.stdout.splitlines() if "[FAIL]" in l] or \
        ["gen_fatal_tokens.py --check exited %d" % p.returncode]


# ------------------------------------------------------------------- main
def run_checks(repo):
    """[(check, [problems])] and the number of baseline entries that may be lowered."""
    tree = Tree(repo)
    measured, base = measure(tree), load_baseline(repo)
    if base is None and any(measured.values()):
        bprobs, slack = ["%s is missing or unreadable" % BASELINE], 0
    else:
        bprobs, slack = baseline_problems(measured, base or {})
    return [("links", link_problems(tree)), ("front matter", front_problems(tree)),
            ("ceilings", ceiling_problems(tree)), ("baseline", bprobs),
            ("site files", site_root_problems(tree)),
            ("pointers", pointer_problems(tree)), ("validate", validate_problems(tree)),
            ("batteries", battery_problems(tree)), ("lists", list_problems(tree)),
            ("doc-map", doc_map_problems(tree, base or {})), ("records", record_problems(tree)),
            ("tasks", task_problems(tree)),
            ("fatal tokens", fatal_token_problems(tree))], slack


def repo_root(arg):
    root = os.path.abspath(arg or os.path.join(HERE, "..", "..", ".."))
    if not os.path.isdir(os.path.join(root, "skill")) and os.path.isdir(os.path.join(root, "warmx")):
        root = os.path.dirname(root)          # skill/ was given
    return root


def main(argv):
    modes = {"--write-pointers": write_pointers, "--update-baseline": update_baseline,
             "--list-tasks": list_tasks}
    args, mode = [a for a in argv if a not in modes], [a for a in argv if a in modes]
    if len(args) > 1 or len(mode) > 1 or any(a.startswith("-") for a in args):
        print(__doc__[__doc__.index("Usage:"):])
        return 2
    repo = repo_root(args[0] if args else None)
    print("SKILL-SET LINT: %s" % repo)
    if mode:
        return modes[mode[0]](Tree(repo))
    results, slack = run_checks(repo)
    print("  " + "  ".join("%s=%d" % (name, len(p)) for name, p in results))
    for _, probs in results:
        for p in probs:
            print("    [FAIL] " + p)
    if slack:
        print("  note: %d baseline entries may be lowered (--update-baseline)" % slack)
    ok = not any(p for _, p in results)
    print("  >>> RESULT:", "CLEAN" if ok else "PROBLEMS (resolve the above)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
