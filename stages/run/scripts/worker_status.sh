#!/usr/bin/env bash
# worker_status.sh - the status operation of the worker-queue client under the path that
# task bodies, rig scripts and documents call: every argument goes to `worker.sh status`
# (read-only).  Options and exit codes: worker.sh and ../reference/worker-queue.md.
#   worker_status.sh [-w BASE]... [NAME]
# The two-signal read is worker.sh's, which sources the shared fatal-token set
# (skill/warmx/scripts/fatal_tokens.sh, generated from fatal-tokens.tsv); that set
# no longer matches an unanchored mid-line ERROR: (EXCEPTIONS in gen_fatal_tokens.py).
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/worker.sh" status "$@"
