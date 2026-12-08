#!/usr/bin/env bash
# worker_submit.sh - the submit operation of the worker-queue client under the path that
# task bodies, rig scripts and documents call: every argument goes to `worker.sh submit`
# (--selftest runs `worker.sh selftest`).  Options, base choice and exit codes: worker.sh
# and ../reference/worker-queue.md.
#   worker_submit.sh [-w BASE] [--name NAME | --tag TAG] [--wait [SECONDS]]
#                    [--force] [--dry-run] [--selftest] <task.sh>
# The two-signal read is worker.sh's, which sources the shared fatal-token set
# (skill/warmx/scripts/fatal_tokens.sh, generated from fatal-tokens.tsv); that set
# no longer matches an unanchored mid-line ERROR: (EXCEPTIONS in gen_fatal_tokens.py).
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/worker.sh" submit "$@"
