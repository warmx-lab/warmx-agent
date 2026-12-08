#!/usr/bin/env bash
# site_env.sh - the site bindings (interpreters, MPI prefixes, queues, worker bases) as
# environment variables; SOURCED, never executed.
# Recurring task: give a tool or a task body the site's values from the site file.
# Every tool that reads a site value loads its keys through this loader (checks.sh,
# worker.sh, gen_batch.sh, the battery runners, gate_common.sh, the physics gates, the
# iono_golden builds, terrain_data.sh and fetch_terrain_tiles.sh), but agent_guard.py,
# which reads WARMX_SITE_HOSTS and WARMX_COMPUTE_HOSTS by its own twin of the selection
# below; none holds a value of one site.  The keys and their meanings are in
# skill/warmx/reference/site-template.env; the explanations in the site profile.
#
#   . skill/warmx/scripts/site_env.sh   defines the functions below and loads nothing
#   warmx_site_load [KEY ...]           exports each KEY (every key of the site file when
#                                       none is named) that the environment does not set
#                                       and the file gives a non-empty value, and
#                                       WARMX_SITE_FILE; returns 1 when WARMX_SITE_ENV
#                                       names no file
#   warmx_site_file                     prints the site file in use, or nothing
#
# The site file is $WARMX_SITE_ENV when that is set (empty selects none), else the first
# skill/warmx/reference/site-*.env whose WARMX_SITE_HOSTS holds a shell pattern matching
# this host's short or full name.  A variable already in the environment wins, even an
# empty one.  The file is read as data and never executed: KEY=value lines and whole-line
# comments; a value is bare or in single or double quotes, taken literally.

_WARMX_SITE_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/../reference" 2>/dev/null && pwd)

# warmx_site_value FILE KEY -> the KEY's value (the last line that sets it); status 1
# when FILE sets no KEY.
warmx_site_value() {
  local f=$1 k=$2 line v= found=1
  while IFS= read -r line || [ -n "$line" ]; do
    case $line in "$k="*) v=${line#*=}; found=0 ;; esac
  done < "$f"
  [ $found -eq 0 ] || return 1
  v=${v%"${v##*[![:space:]]}"}
  case $v in \'*\') v=${v#\'}; v=${v%\'} ;; \"*\") v=${v#\"}; v=${v%\"} ;; esac
  printf '%s\n' "$v"
}

# warmx_site_host_matches PATTERNS -> 0 when a space-separated shell pattern matches the
# short or the full name of this host.
warmx_site_host_matches() {
  local p full short pats
  read -r -a pats <<< "$1"
  short=$(uname -n 2>/dev/null); short=${short%%.*}
  full=$(hostname -f 2>/dev/null || uname -n 2>/dev/null)
  for p in "${pats[@]}"; do
    # shellcheck disable=SC2254  # the pattern is matched as a pattern on purpose
    case $short in $p) return 0 ;; esac
    case $full in $p) return 0 ;; esac
  done
  return 1
}

warmx_site_file() {
  local f hosts
  if [ -n "${WARMX_SITE_ENV+x}" ]; then
    [ -n "$WARMX_SITE_ENV" ] || return 0
    [ -f "$WARMX_SITE_ENV" ] || {
      echo "site_env.sh: WARMX_SITE_ENV names no file: $WARMX_SITE_ENV" >&2; return 1; }
    printf '%s\n' "$WARMX_SITE_ENV"
    return 0
  fi
  for f in "$_WARMX_SITE_DIR"/site-*.env; do
    [ -f "$f" ] || continue
    hosts=$(warmx_site_value "$f" WARMX_SITE_HOSTS) || continue
    [ -n "$hosts" ] && warmx_site_host_matches "$hosts" && { printf '%s\n' "$f"; return 0; }
  done
  return 0
}

warmx_site_load() {
  local f k v line keys=()
  f=$(warmx_site_file) || return 1
  [ -n "$f" ] || return 0
  if [ $# -gt 0 ]; then
    keys=("$@")
  else
    while IFS= read -r line || [ -n "$line" ]; do
      case $line in [A-Za-z_]*=*) keys+=("${line%%=*}") ;; esac
    done < "$f"
  fi
  for k in ${keys[@]+"${keys[@]}"}; do
    [[ $k =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    [ -n "${!k+x}" ] && continue
    v=$(warmx_site_value "$f" "$k") || continue
    [ -n "$v" ] && export "$k=$v"
  done
  export WARMX_SITE_FILE="$f"
}
