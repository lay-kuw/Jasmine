#!/bin/sh
# The PostgreSQL cluster, Redis server, key and artifacts are private to this run.
set -eu
cd "$(dirname "$0")/.."
umask 077
export PYTHONPATH="$PWD"
exec .env312/bin/python -u tests/test_integration.py "$@"
