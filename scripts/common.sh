#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
unset DB_PASS REDIS_PASS PG_ADMIN_PASS HOSTNAME_JASMINE JASMINE_PORT JASMINE_ADMIN_IPS JASMINE_CIDRS JASMINE_SERVERS COMPOSE_PROJECT_NAME COMPOSE_FILE
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
CONF=/etc/jasmine
VAR=/var/lib/jasmine
APP=/opt/jasmine
IMAGES=(jasmine-api:local jasmine-web:local postgres:16-bookworm redis:7.4-alpine)
fail() { echo "$*" >&2; exit 1; }
root_only() { (( EUID == 0 )) || fail "sudo が必要です"; }
# Web URL from the settings file; the port is omitted when it is the default 443.
web_url() {
    local host port
    host=$(sed -n 's/^HOSTNAME_JASMINE=//p' "$CONF/settings")
    port=$(sed -n 's/^JASMINE_PORT=//p' "$CONF/settings")
    port=${port:-443}
    if [[ $port == 443 ]]; then echo "https://$host/"; else echo "https://$host:$port/"; fi
}
valid_port() { [[ $1 =~ ^[0-9]{1,5}$ ]] && (( $1 >= 1 && $1 <= 65535 )); }
dc() { docker compose -f "$APP/deploy/compose.yaml" --env-file "$CONF/settings" "$@"; }
build_release() {
    docker build -t jasmine-api:local -f "$ROOT/deploy/api.Dockerfile" "$ROOT"
    docker build -t jasmine-web:local -f "$ROOT/deploy/web.Dockerfile" "$ROOT"
    docker pull "${IMAGES[2]}"
    docker pull "${IMAGES[3]}"
}
load_release() {
    local path
    path=$(realpath "$1")
    (cd "$path" && sha256sum -c SHA256SUMS)
    docker load -i "$path/images.tar"
    for tag in "${IMAGES[@]}"; do
        test "$(docker image inspect --format '{{.Id}}' "$tag")" = "$(awk -v name="$tag" '$1==name {print $2}' "$path/images.lock")"
    done
}

# Validate the manifest itself before trusting any paths or invoking a package manager.
verify_release() (
    set -euo pipefail
    local dir pub
    dir=$(realpath "$1")
    pub=$(realpath -e "${2:-/etc/jasmine-release.pub}") || fail '信頼する配布公開鍵がありません'
    [[ "$pub" != "$dir/"* ]] || fail '公開鍵は配布物の外で管理してください'
    cd "$dir"
    [[ -f SHA256SUMS && -f SHA256SUMS.sig ]] || fail '署名付き配布物が必要です'
    openssl dgst -sha256 -verify "$pub" -signature SHA256SUMS.sig SHA256SUMS
    python3 - <<'PY'
from pathlib import Path
import re
entries=set()
for line in Path('SHA256SUMS').read_text().splitlines():
    if not re.fullmatch(r'[0-9a-f]{64}  [A-Za-z0-9_./+~%:=@-]+',line):
        raise SystemExit("Invalid manifest")
    name=line[66:]
    if name in entries:raise SystemExit('Duplicate entry')
    entries.add(name)
actual=set()
for path in Path('.').rglob('*'):
    if path.is_symlink() or not (path.is_dir() or path.is_file()):
        raise SystemExit("Unexpected file type")
    if path.is_file():actual.add(str(path))
required={'images.tar','images.lock','deploy/compose.yaml','scripts/install.sh','scripts/common.sh','deploy/init-db.sh','deploy/jasmine.service'}
if not required<=entries or entries!=actual-{'SHA256SUMS','SHA256SUMS.sig'}:
    raise SystemExit('Bundle inventory mismatch')
PY
    sha256sum --strict --check SHA256SUMS
)
