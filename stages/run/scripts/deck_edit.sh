#!/usr/bin/env bash
# deck_edit.sh - trap-safe editing of a WARM-X input deck (warmx.inp).
#
# The solver's parser (param_reader.f) STOPS at the first blank or
# whitespace-only line, and drops the last line when the file has no trailing
# newline. So a key appended after a stray blank line - or after a `printf '\n'`
# "guard", or with no final newline - is SILENTLY IGNORED and surfaces only as a
# `DEFAULT` tag in params.out (the "feature inert" false symptom encountered by
# three staged batteries in one campaign; see AGENTS.md "Input decks",
# GitHub issue #53 7, and worker-queue.md).
#
# This helper makes every deck edit trap-safe: it strips trailing blank lines
# before appending, re-terminates the file with exactly one newline, and asserts
# the key is actually REACHABLE by the solver scan (a column-1 keyword ahead of
# any blank/whitespace-only line). Keyword matching is case-insensitive, matching
# the solver; separators are space/tab/CR/comma, matching the solver.
#
# Subcommands:
#   set    <deck> <key> <value> [comment]
#       Replace every reachable <key> line with the new value (case-insensitive,
#       collapsing duplicates since the solver is last-wins), else append it
#       before the terminating newline. Then assert the deck has no interior blank
#       line and <key> is reachable. Nonzero exit = the edit did not land (corrupt
#       deck / mis-ordered append / read-only dir).
#       There is no inline comment syntax in the deck: every word of [comment] is
#       an ordinary FIELD of the record, and split_line stores at most 30 fields /
#       200 characters per record. A long [comment] is therefore SHORTENED here to
#       130 characters / 22 fields (ending in " ..."), both strictly inside those
#       buffers, so the record the solver reads is never truncated and a later
#       validate_deck.py run does not object (issue #212). Put the full prose on a
#       column-1 "#" line instead - the reader skips such a line at any length.
#   add    <deck> <line> [<line> ...]
#       Append one or more pre-formatted deck lines the same trap-safe way (for
#       caller-supplied verbatim "key val # note" extras), asserting each line's
#       first token is reachable. The line is taken verbatim: the caller owns the
#       record budget described under `set`.
#   del    <deck> <key>
#       Delete every reachable <key> line (case-insensitive, the solver's
#       separators): a key the solver no longer reads, or a value the deck should
#       leave to its default. Every other line is kept byte for byte. Then assert
#       the deck has no interior blank line and <key> is no longer reachable.
#       Exit 1 with the deck unchanged when no reachable line names <key>, so a
#       misspelled key deletes nothing and says so. An array element is its own
#       key (osc_max is not osc_max2); a plural line is deleted by its own name
#       (`del <deck> k_interfaces`).
#   verify <params.out> <key> [<key> ...]
#       Post-run check: FAIL if any listed key is DEFAULT-tagged or absent in
#       params.out - i.e. the solver never saw the key you set.
#   get    <deck> <key>
#       Print the value the solver would read for <key> (case-insensitive,
#       space/tab/comma separators, last reachable occurrence, stopping at any
#       blank line); prints nothing and exits 1 if absent or unreachable.
#   getarr <deck> <base> [n]
#       Print the n (default 9) slots of the array parameter <base> exactly as
#       the solver's list-read would leave them (unset slots print as 0, the
#       set_labels array default). Mirrors BOTH deck forms param_reader.f
#       accepts, processed in deck order with per-slot last-wins:
#         - per-element lines  `<base>J value`   (J = 1..9, the generated form);
#         - the plural line    `<base>s v1 v2 …` (fills slots 1..m from the
#           digit-bearing tokens; tokens with no digit are skipped, which is
#           how a trailing `# note` is tolerated — but a comment word CONTAINING a
#           digit is a fatal parse in the solver, and getarr exits 2 on it).
#       c/k/m magnitude suffixes are honored per token. Exit 1 if no slot of
#       <base> is set anywhere reachable (nothing printed).
#   --selftest
#       Round-trip every trap condition on mock decks; prints SELFTEST PASS/FAIL.
#
# Also sourceable: `source deck_edit.sh` exposes deck_set / deck_add / deck_del /
# deck_verify / deck_get / deck_getarr as shell functions (a task body can `source` it, or call
# `bash deck_edit.sh ...`).
#
# Exit codes:
#   0  ok / PASS
#   1  assertion failed (key unreachable after edit; or verify: DEFAULT/absent)
#   2  usage error, or missing deck / params.out file

# ------------------------------------------------------------ internals -----

# Record-budget mirror (issue #212). The solver reads a deck record through
# split_line, which stores at most 30 fields and 200 characters per record
# (param_reader.f split_line()) - and '#' opens a comment only as byte 1 of a
# line, so every word of a trailing note is an ordinary field. These budgets
# match stages/case-setup/scripts/gen_template.py, the deck generator's own
# emitter, so a hand edit and a generated record obey one rule.
DECK_MAX_COMMENT_CHARS=130
DECK_MAX_COMMENT_TOKENS=22

# _record_overflow <line> : exit 0 when split_line would truncate or drop any
# field of this record. The shell mirror of validate_deck.py record_overflow().
_record_overflow() {
  printf '%s\n' "$1" | awk '
    {
      n = split($0, a, /[ \t\r,]+/)
      stored = 0; ichar = 0
      for (i = 1; i <= n; i++) {
        if (a[i] == "") continue
        if (stored >= 30 || ichar >= 199) { over = 1; break }
        if (length(a[i]) > 200 - ichar) { over = 1; break }
        stored++; ichar += length(a[i])
      }
    }
    END { exit (over ? 0 : 1) }'
}

# _trim_comment <text> : the note shortened to DECK_MAX_COMMENT_CHARS /
# DECK_MAX_COMMENT_TOKENS, with " ..." marking a truncation. Both budgets sit
# strictly inside the record buffers once the key/value prefix is added.
_trim_comment() {
  printf '%s\n' "$1" | DECK_MAXC=$DECK_MAX_COMMENT_CHARS \
                       DECK_MAXT=$DECK_MAX_COMMENT_TOKENS awk '
    {
      maxc = ENVIRON["DECK_MAXC"] + 0; maxt = ENVIRON["DECK_MAXT"] + 0
      n = split($0, a, /[ \t\r]+/)
      out = ""; nw = 0; nc = 0; cut = 0
      for (i = 1; i <= n; i++) {
        if (a[i] == "") continue
        if (nw + 1 > maxt || nc + length(a[i]) + 1 > maxc) { cut = 1; break }
        out = (out == "" ? a[i] : out " " a[i]); nw++; nc += length(a[i]) + 1
      }
      if (cut) out = out " ..."
      print out
    }'
}

# _normalize_tail <deck> : strip trailing blank/whitespace-only lines and
# guarantee the file ends with exactly one newline (fixes the no-final-newline
# EOF drop and any pre-existing trailing blank-line "guard").
_normalize_tail() {
  local f=$1
  awk '
    { lines[NR] = $0 }
    END {
      last = NR
      while (last > 0) {
        t = lines[last]; gsub(/[ \t\r,]/, "", t)
        if (t == "") last--; else break
      }
      for (i = 1; i <= last; i++) print lines[i]
    }' "$f" > "$f.detmp.$$" || { rm -f "$f.detmp.$$"; return 1; }
  mv "$f.detmp.$$" "$f"
}

# _reachable <deck> <key> : exit 0 iff <key> is a reachable column-1 keyword
# (appears as a line's first token before the first blank/whitespace-only line;
# column-1 `#` comment lines are skipped, not terminators). Mirrors param_reader.f.
_reachable() {
  DECK_KEY="$2" awk '
    BEGIN { key = tolower(ENVIRON["DECK_KEY"]); found = 0 }
    {
      if (substr($0, 1, 1) == "#") next            # col-1 comment: skip, no terminate
      t = $0; gsub(/[ \t\r,]/, "", t)
      if (t == "") exit                            # blank line: scan ends, found stays 0
      n = split($0, a, /[ \t\r,]+/)
      fk = (a[1] == "" ? a[2] : a[1])              # first token (allow leading separators)
      if (tolower(fk) == key) { found = 1; exit }
    }
    END { exit (found ? 0 : 1) }' "$1"
}

# _first_interior_blank <deck> : print the 1-based line number of the first
# blank/whitespace-only line that still has content after it (0 if none). Such a
# line ends the solver scan and silently drops every keyword past it - so any edit
# that leaves one behind has corrupted the deck regardless of the key it set.
_first_interior_blank() {
  awk '
    { line[NR] = $0 }
    END {
      last = NR
      while (last > 0) { t = line[last]; gsub(/[ \t\r,]/, "", t); if (t == "") last--; else break }
      for (i = 1; i < last; i++) {
        if (substr(line[i], 1, 1) == "#") continue
        t = line[i]; gsub(/[ \t\r,]/, "", t)
        if (t == "") { print i; exit }
      }
      print 0
    }' "$1"
}

# _assert_clean <deck> <key> : 0 iff the deck has NO interior blank line (nothing
# silently dropped) AND <key> is a reachable keyword. The post-edit gate for both
# set and add - a position-aware check, so a key that merely duplicates an earlier
# reachable copy cannot mask an edit that landed past a blank line.
_assert_clean() {
  local f=$1 key=$2 ib
  ib=$(_first_interior_blank "$f")
  if [ "${ib:-0}" -ne 0 ]; then
    echo "deck_edit: ASSERTION FAILED - blank/whitespace-only line at line $ib in $f ends the" >&2
    echo "  solver scan; every keyword after it is silently dropped. Remove the stray blank or" >&2
    echo "  regenerate the deck (skill/stages/case-setup); see AGENTS.md 'Input decks'." >&2
    return 1
  fi
  if ! _reachable "$f" "$key"; then
    echo "deck_edit: ASSERTION FAILED - '$key' is not a reachable keyword in $f." >&2
    return 1
  fi
  return 0
}

# ------------------------------------------------------------ commands ------

deck_set() { # deck_set <deck> <key> <value> [comment]
  [ $# -ge 3 ] || { echo "deck_edit set: usage: set <deck> <key> <value> [comment]" >&2; return 2; }
  local f=$1 key=$2 val=$3 comment=${4:-} lkey formatted
  [ -f "$f" ] || { echo "deck_edit set: no such deck: $f" >&2; return 2; }
  lkey=$(printf '%s' "$key" | tr '[:upper:]' '[:lower:]')
  if [ -n "$comment" ]; then
    # keep the record inside split_line's buffers by construction (issue #212):
    # trim to the style budget, then drop trailing words while the assembled
    # record would still be truncated (a backstop for an unusually long value).
    comment=$(_trim_comment "$comment")
    if [ -n "$comment" ]; then
      formatted=$(printf '%-16s %-14s # %s' "$key" "$val" "$comment")
    else
      formatted=$(printf '%-16s %s' "$key" "$val")   # whitespace-only note
    fi
    while [ -n "$comment" ] && _record_overflow "$formatted"; do
      case "$comment" in
        *' '*) comment=${comment% *} ;;
        *)     comment='' ;;
      esac
      if [ -n "$comment" ]; then
        formatted=$(printf '%-16s %-14s # %s' "$key" "$val" "$comment")
      else
        formatted=$(printf '%-16s %s' "$key" "$val")
      fi
    done
  else
    formatted=$(printf '%-16s %s' "$key" "$val")
  fi
  if _record_overflow "$formatted"; then
    echo "deck_edit set: REFUSED - '$key $val' alone exceeds the reader's" >&2
    echo "  30-field / 200-character record buffers (param_reader.f); the" >&2
    echo "  solver would read a truncated value." >&2
    return 2
  fi
  _normalize_tail "$f" || { echo "deck_edit set: cannot rewrite $f (read-only dir?)" >&2; return 2; }
  if _reachable "$f" "$key"; then
    # Rewrite EVERY reachable occurrence to the new line, collapsing duplicates to
    # one: the solver is last-wins on repeated keys, so a single remaining old copy
    # would win. Pass the line via ENVIRON (not awk -v) so a backslash in the value
    # or comment is written literally, byte-for-byte like the append branch below.
    if ! NEWLINE="$formatted" DECK_KEY="$lkey" awk '
      BEGIN { newline = ENVIRON["NEWLINE"]; key = ENVIRON["DECK_KEY"]; done = 0; term = 0 }
      {
        if (!term) {
          if (substr($0, 1, 1) == "#") { print; next }
          t = $0; gsub(/[ \t\r,]/, "", t)
          if (t == "") { term = 1; print; next }
          n = split($0, a, /[ \t\r,]+/); fk = (a[1] == "" ? a[2] : a[1])
          if (tolower(fk) == key) { if (!done) { print newline; done = 1 }; next }
        }
        print
      }' "$f" > "$f.setmp.$$"; then
      rm -f "$f.setmp.$$"; echo "deck_edit set: cannot write $f (read-only dir?)" >&2; return 2
    fi
    mv "$f.setmp.$$" "$f" || { echo "deck_edit set: cannot replace $f" >&2; return 2; }
  else
    printf '%s\n' "$formatted" >> "$f" || { echo "deck_edit set: cannot append to $f (read-only?)" >&2; return 2; }
  fi
  _assert_clean "$f" "$key" || return 1
  return 0
}

deck_add() { # deck_add <deck> <line> [<line> ...]
  [ $# -ge 2 ] || { echo "deck_edit add: usage: add <deck> <line> [<line> ...]" >&2; return 2; }
  local f=$1; shift
  [ -f "$f" ] || { echo "deck_edit add: no such deck: $f" >&2; return 2; }
  _normalize_tail "$f" || { echo "deck_edit add: cannot rewrite $f (read-only dir?)" >&2; return 2; }
  local ln
  for ln in "$@"; do
    printf '%s\n' "$ln" >> "$f" || { echo "deck_edit add: cannot append to $f (read-only?)" >&2; return 2; }
  done
  _normalize_tail "$f" || return 2                  # canonical tail even if a blank was passed last
  local bad=0 tok
  for ln in "$@"; do
    # skip blank / col-1-comment lines: they define no key to assert
    case "$ln" in ''|'#'*) continue ;; esac
    # first token via the solver's own separators (space/tab/CR/comma)
    tok=$(printf '%s\n' "$ln" | awk '{n=split($0,a,/[ \t\r,]+/); print (a[1]==""?a[2]:a[1])}')
    [ -n "$tok" ] || continue
    _assert_clean "$f" "$tok" || bad=1
  done
  return "$bad"
}

deck_del() { # deck_del <deck> <key>
  [ $# -eq 2 ] || { echo "deck_edit del: usage: del <deck> <key>" >&2; return 2; }
  local f=$1 key=$2 lkey ib
  [ -f "$f" ] || { echo "deck_edit del: no such deck: $f" >&2; return 2; }
  lkey=$(printf '%s' "$key" | tr '[:upper:]' '[:lower:]')
  if ! _reachable "$f" "$key"; then
    echo "deck_edit del: '$key' is not a reachable keyword in $f; nothing deleted." >&2
    return 1
  fi
  # Drop every reachable line whose first token is <key>; from the first blank
  # line on (the end of the solver's scan) every line is copied as it is, as in
  # the replace branch of `set`.
  if ! DECK_KEY="$lkey" awk '
    BEGIN { key = ENVIRON["DECK_KEY"]; term = 0 }
    {
      if (!term) {
        if (substr($0, 1, 1) == "#") { print; next }
        t = $0; gsub(/[ \t\r,]/, "", t)
        if (t == "") { term = 1; print; next }
        n = split($0, a, /[ \t\r,]+/); fk = (a[1] == "" ? a[2] : a[1])
        if (tolower(fk) == key) next
      }
      print
    }' "$f" > "$f.deltmp.$$"; then
    rm -f "$f.deltmp.$$"; echo "deck_edit del: cannot write $f (read-only dir?)" >&2; return 2
  fi
  mv "$f.deltmp.$$" "$f" || { rm -f "$f.deltmp.$$"; echo "deck_edit del: cannot replace $f" >&2; return 2; }
  _normalize_tail "$f" || { echo "deck_edit del: cannot rewrite $f (read-only dir?)" >&2; return 2; }
  ib=$(_first_interior_blank "$f")
  if [ "${ib:-0}" -ne 0 ]; then
    echo "deck_edit: ASSERTION FAILED - blank/whitespace-only line at line $ib in $f ends the" >&2
    echo "  solver scan; every keyword after it is silently dropped." >&2
    return 1
  fi
  if _reachable "$f" "$key"; then
    echo "deck_edit: ASSERTION FAILED - '$key' is still a reachable keyword in $f." >&2
    return 1
  fi
  return 0
}

deck_verify() { # deck_verify <params.out> <key> [<key> ...]
  [ $# -ge 2 ] || { echo "deck_edit verify: usage: verify <params.out> <key> [<key> ...]" >&2; return 2; }
  local po=$1; shift
  [ -f "$po" ] || { echo "deck_edit verify: no such params.out: $po" >&2; return 2; }
  local bad=0 n=$# k
  for k in "$@"; do
    # params.out line is ` <label> <value> [DEFAULT] [RESOLVED]` (issue #301): DEFAULT
    # means the deck did not carry the keyword, RESOLVED that the solver set the value
    # in force at run time; the tags are independent, so scan every field after the
    # value for DEFAULT and let RESOLVED pass (a stated key the solver re-resolved was
    # still seen).
    awk -v key="$k" '
      BEGIN { key = tolower(key); seen = 0; def = 0 }
      { if (tolower($1) == key) { seen = 1; for (f = 3; f <= NF; f++) if ($f == "DEFAULT") def = 1 } }
      END { if (!seen) exit 2; if (def) exit 1; exit 0 }' "$po"
    case $? in
      0) : ;;
      1) echo "deck_edit verify: FAIL - '$k' is DEFAULT in $po (solver never saw it - blank-line/typo trap?)" >&2; bad=1 ;;
      2) echo "deck_edit verify: FAIL - '$k' not present in $po (not a real parameter, or params.out incomplete)" >&2; bad=1 ;;
    esac
  done
  [ "$bad" -eq 0 ] && echo "deck_edit verify: PASS ($n key(s) set, none DEFAULT in $po)"
  return "$bad"
}

deck_get() { # deck_get <deck> <key> : print the value the solver would read (empty + exit 1 if none)
  [ $# -ge 2 ] || { echo "deck_edit get: usage: get <deck> <key>" >&2; return 2; }
  local f=$1 key=$2
  [ -f "$f" ] || { echo "deck_edit get: no such deck: $f" >&2; return 2; }
  # Mirror param_reader.f exactly: case-insensitive keyword, space/tab/CR/comma
  # separators, LAST reachable occurrence wins (each match overwrites), and the
  # scan ends at the first blank/whitespace-only line. A plain `$1==k` awk (the
  # old chain_step get_inp) missed all three and misread a non-canonical spelling.
  DECK_KEY="$key" awk '
    BEGIN { key = tolower(ENVIRON["DECK_KEY"]); found = 0; val = "" }
    {
      if (substr($0, 1, 1) == "#") next            # col-1 comment: skip, no terminate
      t = $0; gsub(/[ \t\r,]/, "", t)
      if (t == "") exit                            # blank line: solver scan ends here
      n = split($0, a, /[ \t\r,]+/)
      if (a[1] == "") { fk = a[2]; vv = a[3] } else { fk = a[1]; vv = a[2] }
      if (tolower(fk) == key) { found = 1; val = vv }
    }
    END { if (found) { print val; exit 0 } else exit 1 }' "$f"
}

deck_getarr() { # deck_getarr <deck> <base> [n] : print n solver-parsed array slots
  [ $# -ge 2 ] || { echo "deck_edit getarr: usage: getarr <deck> <base> [n]" >&2; return 2; }
  local f=$1 base=$2 n=${3:-9} rc
  [ -f "$f" ] || { echo "deck_edit getarr: no such deck: $f" >&2; return 2; }
  case "$n" in ''|*[!0-9]*) echo "deck_edit getarr: n must be a positive integer (got '$n')" >&2; return 2;; esac
  # Mirror param_reader.f's ARRAY read exactly (see header): the label list
  # carries <base>1..<base>9, an exact-match line sets one slot, and a plural
  # `<base>s` line fills slots 1..m from its digit-bearing tokens (non-digit
  # tokens are skipped; a digit-bearing token that is not a number is a fatal
  # list-read in the solver -> exit 2 here). Lines are processed in deck order,
  # last-wins per slot, scan ends at the first blank/whitespace-only line.
  DECK_BASE="$base" DECK_N="$n" awk '
    function stripmult(v,   c) {           # sets gv (value string) + gm (multiplier)
      gm = 1; gv = v; c = substr(v, length(v), 1)
      if      (c == "c") { gm = 100;     gv = substr(v, 1, length(v)-1) }
      else if (c == "k") { gm = 1000;    gv = substr(v, 1, length(v)-1) }
      else if (c == "m") { gm = 1000000; gv = substr(v, 1, length(v)-1) }
    }
    function numval(v,   x) {              # solver-faithful numeric parse (d = e exponent)
      if (v !~ /^[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eEdD][+-]?[0-9]+)?$/) { fatal = 1; exit }
      x = v; gsub(/[dD]/, "e", x); return x + 0
    }
    BEGIN { base = tolower(ENVIRON["DECK_BASE"]); bl = length(base)
            n = ENVIRON["DECK_N"] + 0
            for (s = 1; s <= n; s++) slot[s] = 0
            found_any = 0; fatal = 0 }
    {
      if (substr($0, 1, 1) == "#") next            # col-1 comment: skip, no terminate
      t = $0; gsub(/[ \t\r,]/, "", t)
      if (t == "") exit                            # blank line: solver scan ends here
      line = $0; sub(/^[ \t\r,]+/, "", line)       # tolerate leading separators
      nn = split(line, a, /[ \t\r,]+/)
      fk = tolower(a[1])
      if (substr(fk, 1, bl) == base && substr(fk, bl+1) ~ /^[1-9]$/) {
        j = substr(fk, bl+1) + 0                   # per-element line: <base>J value
        if (j <= n) {
          if (nn < 2) { fatal = 1; exit }          # value-less line: fatal read in the solver
          stripmult(a[2]); slot[j] = numval(gv) * gm; found_any = 1
        }
        next
      }
      if (fk == base "s") {                        # plural line: <base>s v1 v2 ...
        m = 0
        for (i2 = 2; i2 <= nn; i2++) {
          if (a[i2] !~ /[0-9]/) continue           # tokens without a digit are skipped
          stripmult(a[i2]); v = numval(gv) * gm
          m++; if (m <= n) { slot[m] = v; found_any = 1 }
        }
        next
      }
    }
    END {
      if (fatal) exit 2
      if (!found_any) exit 1
      out = ""; for (s = 1; s <= n; s++) out = out (s > 1 ? " " : "") slot[s] + 0
      print out
    }' "$f"
  rc=$?
  [ "$rc" -eq 2 ] && echo "deck_edit getarr: fatal parse - a digit-bearing token on a '$base' array line is not a number (the solver list-read would abort on it)" >&2
  return "$rc"
}

# ------------------------------------------------------------ selftest ------

_selftest() {
  local D rc long line st_fail=0
  D="${TMPDIR:-/tmp}/deck_edit_selftest.$$"; mkdir -p "$D"
  chk() { # chk <label> <expected_rc> <actual_rc>
    if [ "$2" -ne "$3" ]; then echo "SELFTEST: $1 - rc=$3 (want $2)"; st_fail=1; fi
  }
  reach() { _reachable "$1" "$2"; } # convenience

  # 1. append a new key to a clean deck (ends in content + one newline)
  printf 'n_steps 100\ncfl0 0.8\n' > "$D/d1"
  deck_set "$D/d1" i_restart 1 >/dev/null 2>&1; chk "1-clean-append set"  0 $?
  reach "$D/d1" i_restart;                       chk "1-clean-append reach" 0 $?

  # 2. append to a deck ending in a trailing blank-line "guard" (the trap)
  printf 'n_steps 100\n\n' > "$D/d2"
  deck_set "$D/d2" i_restart 1 >/dev/null 2>&1; chk "2-guarded set"   0 $?
  reach "$D/d2" i_restart;                       chk "2-guarded reach" 0 $?

  # 3. append to a deck with NO trailing newline (EOF-drop trap)
  printf 'n_steps 100' > "$D/d3"                 # note: no final \n
  deck_set "$D/d3" i_restart 1 >/dev/null 2>&1; chk "3-nonewline set"     0 $?
  reach "$D/d3" i_restart;                       chk "3-nonewline reach-new" 0 $?
  reach "$D/d3" n_steps;                          chk "3-nonewline reach-orig" 0 $?

  # 4. replace an existing key (value updates, no duplicate line)
  printf 'i_restart 0\nn_steps 100\n' > "$D/d4"
  deck_set "$D/d4" i_restart 1 >/dev/null 2>&1
  rc=$(awk '$1=="i_restart"{print $2}' "$D/d4"); [ "$rc" = 1 ] || { echo "SELFTEST: 4-replace value=$rc (want 1)"; st_fail=1; }
  rc=$(grep -c '^i_restart' "$D/d4");            [ "$rc" = 1 ] || { echo "SELFTEST: 4-replace count=$rc (want 1)"; st_fail=1; }

  # 5. case-insensitive replace (solver lowercases both sides)
  printf 'I_Restart 0\nn_steps 100\n' > "$D/d5"
  deck_set "$D/d5" i_restart 1 >/dev/null 2>&1
  rc=$(grep -ci 'restart' "$D/d5");              [ "$rc" = 1 ] || { echo "SELFTEST: 5-ci count=$rc (want 1)"; st_fail=1; }

  # 6. mis-ordered append is CAUGHT: a mid-deck blank line makes an appended key
  #    unreachable, so set must FAIL loudly rather than silently corrupt.
  printf 'n_steps 100\n\ntrailing_junk 1\n' > "$D/d6"
  deck_set "$D/d6" i_restart 1 >/dev/null 2>&1; chk "6-misordered-caught" 1 $?

  # 7-9. verify: PASS on a set key, FAIL on a DEFAULT-tagged key, FAIL on absent;
  #      the issue #301 tag pair: a DEFAULT RESOLVED row still FAILS (the deck never
  #      carried the key) and a RESOLVED-only row PASSES (stated, then re-resolved)
  printf ' n_steps            100.0            \n i_restart          1.0              \n nt_restart         0.0              DEFAULT \n amr_bz             16.0             DEFAULT RESOLVED\n z1_fade            20125.0          RESOLVED\n' > "$D/po"
  deck_verify "$D/po" n_steps i_restart >/dev/null 2>&1; chk "7-verify-pass"    0 $?
  deck_verify "$D/po" nt_restart        >/dev/null 2>&1; chk "8-verify-default" 1 $?
  deck_verify "$D/po" no_such_key       >/dev/null 2>&1; chk "9-verify-absent"  1 $?
  deck_verify "$D/po" amr_bz            >/dev/null 2>&1; chk "9a-verify-default-resolved" 1 $?
  deck_verify "$D/po" z1_fade           >/dev/null 2>&1; chk "9b-verify-resolved-only"    0 $?

  # 10. add multiple verbatim lines, both reachable
  printf 'n_steps 100\n' > "$D/d10"
  deck_add "$D/d10" 'i_restart 1' 'nt_restart 015887' >/dev/null 2>&1; chk "10-add set" 0 $?
  reach "$D/d10" i_restart;  chk "10-add reach-a" 0 $?
  reach "$D/d10" nt_restart; chk "10-add reach-b" 0 $?

  # 11. add tolerates tab/comma separators and inline comment tails
  printf 'n_steps 100\n' > "$D/d11"
  deck_add "$D/d11" "$(printf 'i_restart\t1')" 'nt_restart 0 # note' >/dev/null 2>&1; chk "11-add-sep set" 0 $?
  reach "$D/d11" i_restart;  chk "11-add-sep reach-a" 0 $?
  reach "$D/d11" nt_restart; chk "11-add-sep reach-b" 0 $?

  # 12. a backslash in a replaced comment is written LITERALLY (no awk -v escape,
  #     no accidental blank line), and replace/append paths agree byte-for-byte.
  printf 'i_restart 0\nn_steps 100\n' > "$D/d12r"    # key exists -> replace path
  printf 'n_steps 100\n'              > "$D/d12a"    # key absent -> append path
  deck_set "$D/d12r" i_restart 1 'note \n tail' >/dev/null 2>&1
  deck_set "$D/d12a" i_restart 1 'note \n tail' >/dev/null 2>&1
  rc=$(grep -c '^[[:space:]]*$' "$D/d12r"); [ "$rc" = 0 ] || { echo "SELFTEST: 12-escape blanks=$rc (want 0)"; st_fail=1; }
  a=$(grep '^i_restart' "$D/d12r"); b=$(grep '^i_restart' "$D/d12a"); [ "$a" = "$b" ] || { echo "SELFTEST: 12-escape replace!=append"; st_fail=1; }

  # 13. add of a key that duplicates one BEFORE an interior blank is CAUGHT
  #     (position-aware: not fooled by the earlier reachable copy).
  printf 'i_restart 0\n\nfoo 1\n' > "$D/d13"
  deck_add "$D/d13" 'i_restart 1' >/dev/null 2>&1; chk "13-add-interior-blank-caught" 1 $?

  # 14. replace CONSOLIDATES duplicate reachable keys and leaves the new value; the
  #     solver is last-wins, so a remaining old copy would silently win.
  printf 'i_restart 0\nn_steps 100\ni_restart 5\n' > "$D/d14"
  deck_set "$D/d14" i_restart 1 >/dev/null 2>&1; chk "14-dup set" 0 $?
  rc=$(grep -c '^i_restart' "$D/d14"); [ "$rc" = 1 ] || { echo "SELFTEST: 14-dup count=$rc (want 1)"; st_fail=1; }
  rc=$(awk '$1=="i_restart"{print $2}' "$D/d14"); [ "$rc" = 1 ] || { echo "SELFTEST: 14-dup value=$rc (want 1)"; st_fail=1; }

  # 15. a read-only run dir makes set FAIL loudly (rc 2) - never a silent no-op
  #     that returns 0 with the deck unchanged (skipped as root, where perms are moot).
  if [ "$(id -u)" -ne 0 ]; then
    mkdir -p "$D/ro"; printf 'i_restart 0\n' > "$D/ro/w.inp"; chmod 500 "$D/ro"
    deck_set "$D/ro/w.inp" i_restart 1 >/dev/null 2>&1; chk "15-readonly-fails" 2 $?
    chmod 700 "$D/ro"
  fi

  # 16. get reads the value the solver would - case-insensitive, comma separator,
  #     last-reachable-wins, and STOPS at a blank line (the #61 fix).
  printf 'i_ionosphere 2\nn_steps 100\n'    > "$D/g1"; [ "$(deck_get "$D/g1" i_ionosphere)" = 2 ] || { echo "SELFTEST: 16-get-basic";    st_fail=1; }
  printf 'I_Ionosphere 2\n'                 > "$D/g2"; [ "$(deck_get "$D/g2" i_ionosphere)" = 2 ] || { echo "SELFTEST: 16-get-case";     st_fail=1; }
  printf 'i_ionosphere,2\n'                 > "$D/g3"; [ "$(deck_get "$D/g3" i_ionosphere)" = 2 ] || { echo "SELFTEST: 16-get-comma";    st_fail=1; }
  printf 'i_ionosphere 2\ni_ionosphere 1\n' > "$D/g4"; [ "$(deck_get "$D/g4" i_ionosphere)" = 1 ] || { echo "SELFTEST: 16-get-lastwins"; st_fail=1; }
  printf 'n_steps 100\n\ni_ionosphere 2\n'  > "$D/g5"; [ -z "$(deck_get "$D/g5" i_ionosphere 2>/dev/null)" ] || { echo "SELFTEST: 16-get-past-blank"; st_fail=1; }
  deck_get "$D/g5" no_such_key >/dev/null 2>&1; chk "16-get-absent" 1 $?

  # 17. getarr reads array parameters the way the solver's list-read does:
  #     per-element lines, the plural line, mixed forms with per-slot last-wins,
  #     trailing-comment token skipping, c/k/m suffixes, and the fatal classes.
  printf 'k_interface1 259\nk_interface2 326\nk_interface3 370\nn_steps 100\n' > "$D/a1"
  [ "$(deck_getarr "$D/a1" k_interface 2>/dev/null)" = "259 326 370 0 0 0 0 0 0" ] || { echo "SELFTEST: 17-getarr-elements"; st_fail=1; }
  printf 'k_interfaces 32 48\nn_steps 100\n' > "$D/a2"
  [ "$(deck_getarr "$D/a2" k_interface 2>/dev/null)" = "32 48 0 0 0 0 0 0 0" ] || { echo "SELFTEST: 17-getarr-plural"; st_fail=1; }
  printf 'k_interfaces 32 48\nk_interface1 24\nn_steps 100\n' > "$D/a3"
  [ "$(deck_getarr "$D/a3" k_interface 2>/dev/null)" = "24 48 0 0 0 0 0 0 0" ] || { echo "SELFTEST: 17-getarr-lastwins"; st_fail=1; }
  printf 'k_interface1 96 # bottom interface\nn_steps 100\n' > "$D/a4"
  [ "$(deck_getarr "$D/a4" k_interface 2>/dev/null)" = "96 0 0 0 0 0 0 0 0" ] || { echo "SELFTEST: 17-getarr-elem-comment"; st_fail=1; }
  printf 'k_interfaces 32 48 # zone tops\nn_steps 100\n' > "$D/a5"
  [ "$(deck_getarr "$D/a5" k_interface 2>/dev/null)" = "32 48 0 0 0 0 0 0 0" ] || { echo "SELFTEST: 17-getarr-plural-comment"; st_fail=1; }
  printf 'k_interfaces 32k 4c\nn_steps 100\n' > "$D/a6"
  [ "$(deck_getarr "$D/a6" k_interface 2>/dev/null)" = "32000 400 0 0 0 0 0 0 0" ] || { echo "SELFTEST: 17-getarr-mult"; st_fail=1; }
  printf 'n_steps 100\n' > "$D/a7"
  deck_getarr "$D/a7" k_interface >/dev/null 2>&1; chk "17-getarr-absent" 1 $?
  printf 'n_steps 100\n\nk_interface1 96\n' > "$D/a8"
  deck_getarr "$D/a8" k_interface >/dev/null 2>&1; chk "17-getarr-past-blank" 1 $?
  printf 'k_interfaces 32 zone9\nn_steps 100\n' > "$D/a9"
  deck_getarr "$D/a9" k_interface >/dev/null 2>&1; chk "17-getarr-digitword-fatal" 2 $?
  printf 'k_interface1\nn_steps 100\n' > "$D/a10"
  deck_getarr "$D/a10" k_interface >/dev/null 2>&1; chk "17-getarr-valueless-fatal" 2 $?
  printf 'K_Interface2 40\nn_steps 100\n' > "$D/a11"
  [ "$(deck_getarr "$D/a11" k_interface 2>/dev/null)" = "0 40 0 0 0 0 0 0 0" ] || { echo "SELFTEST: 17-getarr-case"; st_fail=1; }

  # 18 - record budget: a long note is trimmed so the record stays inside
  # split_line's 30-field / 200-character buffers (issue #212).
  long=$(printf 'word%.0s ' $(seq 1 60))
  printf 'n_steps 100\n' > "$D/c1"
  deck_set "$D/c1" i_restart 1 "$long"; chk "18-clamp-set" 0 $?
  line=$(grep '^i_restart' "$D/c1")
  _record_overflow "$line" && { echo "SELFTEST: 18-clamp-overflow"; st_fail=1; }
  case "$line" in *' ...') ;; *) echo "SELFTEST: 18-clamp-mark"; st_fail=1 ;; esac
  rc=$(awk '$1=="i_restart"{print $2}' "$D/c1")
  [ "$rc" = 1 ] || { echo "SELFTEST: 18-clamp-value=$rc (want 1)"; st_fail=1; }
  # a note already inside the budget is written verbatim
  printf 'n_steps 100\n' > "$D/c2"
  deck_set "$D/c2" i_restart 1 "restart from the spin-up leg"; chk "18-clamp-short" 0 $?
  grep -q '# restart from the spin-up leg$' "$D/c2" || \
    { echo "SELFTEST: 18-clamp-short-verbatim"; st_fail=1; }
  # the mirror itself, at the two buffer boundaries
  _record_overflow "kw $(printf 'a%.0s' $(seq 1 198))" && \
    { echo "SELFTEST: 18-clamp-mirror-200"; st_fail=1; }
  _record_overflow "kw $(printf 'a%.0s' $(seq 1 199))" || \
    { echo "SELFTEST: 18-clamp-mirror-201"; st_fail=1; }
  _record_overflow "kw $(seq 1 30 | tr '\n' ' ')" || \
    { echo "SELFTEST: 18-clamp-mirror-31"; st_fail=1; }
  _record_overflow "kw $(seq 1 29 | tr '\n' ' ')" && \
    { echo "SELFTEST: 18-clamp-mirror-30"; st_fail=1; }
  # a value too wide for the record itself is refused, not silently truncated
  printf 'n_steps 100\n' > "$D/c3"
  deck_set "$D/c3" i_restart "$(printf '9%.0s' $(seq 1 210))" 2>/dev/null
  chk "18-clamp-refuse-wide-value" 2 $?

  # 19. del removes every reachable copy of the key, case-insensitively and with
  #     the solver's separators, and keeps every other line byte for byte (the
  #     column-1 comments, the other records and their notes).
  printf '# lead comment\nn_steps 100\nOld_Knob,0.0  # gone\ncfl0 0.8 # note\nold_knob 0.01\n' > "$D/x1"
  deck_del "$D/x1" old_knob >/dev/null 2>&1; chk "19-del" 0 $?
  rc=$(grep -ci '^old_knob' "$D/x1"); [ "$rc" = 0 ] || { echo "SELFTEST: 19-del count=$rc (want 0)"; st_fail=1; }
  [ "$(cat "$D/x1")" = "$(printf '# lead comment\nn_steps 100\ncfl0 0.8 # note')" ] || \
    { echo "SELFTEST: 19-del-others-kept"; st_fail=1; }
  rc=$(tail -c 1 "$D/x1" | od -An -c | tr -d ' '); [ "$rc" = '\n' ] || { echo "SELFTEST: 19-del-tail"; st_fail=1; }

  # 20. a key no reachable line names deletes nothing, exits 1 and leaves the deck
  #     byte-identical; an exact token is required (osc_max does not take osc_max2)
  printf 'n_steps 100\nosc_max2 0.5\n' > "$D/x2"; cp "$D/x2" "$D/x2.ref"
  deck_del "$D/x2" old_knob >/dev/null 2>&1;   chk "20-del-absent" 1 $?
  deck_del "$D/x2" osc_max >/dev/null 2>&1; chk "20-del-prefix" 1 $?
  cmp -s "$D/x2" "$D/x2.ref" || { echo "SELFTEST: 20-del-absent-unchanged"; st_fail=1; }

  # 21. the scan ends at the first blank line: a copy past it is not the solver's,
  #     so del neither counts it nor touches it
  printf 'n_steps 100\nold_knob 0.0\n\nold_knob 0.5\n' > "$D/x3"
  deck_del "$D/x3" old_knob >/dev/null 2>&1
  [ "$(cat "$D/x3")" = "$(printf 'n_steps 100\n\nold_knob 0.5')" ] || { echo "SELFTEST: 21-del-past-blank"; st_fail=1; }
  printf 'n_steps 100\n\nold_knob 0.5\n' > "$D/x4"
  deck_del "$D/x4" old_knob >/dev/null 2>&1;  chk "21-del-unreachable" 1 $?

  # 22. the last record deleted leaves a deck that still ends in one newline, and a
  #     read-only run dir makes del FAIL loudly (rc 2), never a silent no-op
  printf 'n_steps 100\nn_skip_old 1\n\n\n' > "$D/x5"
  deck_del "$D/x5" n_skip_old >/dev/null 2>&1; chk "22-del-last" 0 $?
  [ "$(od -An -c "$D/x5" | tr -d ' \n')" = 'n_steps100\n' ] || { echo "SELFTEST: 22-del-last-tail"; st_fail=1; }
  if [ "$(id -u)" -ne 0 ]; then
    mkdir -p "$D/ro2"; printf 'old_knob 0.0\nn_steps 1\n' > "$D/ro2/w.inp"; chmod 500 "$D/ro2"
    deck_del "$D/ro2/w.inp" old_knob >/dev/null 2>&1; chk "22-del-readonly-fails" 2 $?
    chmod 700 "$D/ro2"
  fi

  rm -rf "$D"
  if [ "$st_fail" -eq 0 ]; then echo "SELFTEST PASS"; else echo "SELFTEST FAIL"; fi
  return "$st_fail"
}

_usage() {
  # the whole header comment block, up to its first blank line
  sed -n '2,/^$/p' "${BASH_SOURCE[0]:-$0}" | sed 's/^# \{0,1\}//'
}

_main() {
  set -u
  local cmd=${1:-}
  case "$cmd" in
    set)        shift; deck_set "$@" ;;
    add)        shift; deck_add "$@" ;;
    del)        shift; deck_del "$@" ;;
    verify)     shift; deck_verify "$@" ;;
    get)        shift; deck_get "$@" ;;
    getarr)     shift; deck_getarr "$@" ;;
    --selftest) _selftest ;;
    -h|--help)  _usage; exit 0 ;;
    '')         _usage >&2; exit 2 ;;
    *)          echo "deck_edit: unknown subcommand: $cmd" >&2; _usage >&2; exit 2 ;;
  esac
}

# Run the CLI only when executed, not when sourced.
if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then _main "$@"; fi
