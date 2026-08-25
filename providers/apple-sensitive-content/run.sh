#!/bin/sh
set -eu
PROVIDER_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec swift run --package-path "$PROVIDER_DIR" -c release --quiet pfi-apple-sensitive-content
