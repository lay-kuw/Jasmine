#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
verify_release "${1:?配布フォルダを指定してください}" "${2:-/etc/jasmine-release.pub}"
