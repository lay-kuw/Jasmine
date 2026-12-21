#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
for f in scripts/*.sh deploy/init-db.sh; do bash -n "$f"; done
python3 - <<'PY'
import configparser
from pathlib import Path
unit=configparser.ConfigParser(interpolation=None)
unit.read('deploy/jasmine.service')
assert 'up -d --no-build --pull never --wait' in unit['Service']['ExecStart']
assert 'multi-user.target' in unit['Install']['WantedBy']
assert unit['Service']['RemainAfterExit']=='yes'
assert '\\n' not in Path('deploy/jasmine.service').read_text()
for image in ('web','api'):
    lines=Path('deploy/'+image+'.Dockerfile').read_text().replace('\\\n',' ').splitlines()
    for line in lines:
        assert line.split(' ')[0] in ('FROM','ENV','WORKDIR','RUN','COPY','USER','ENTRYPOINT','ARG','LABEL')
        assert '\\nCOPY' not in line
PY
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
bundle=$work/bundle
mkdir -p "$bundle"/{scripts,deploy,deb}
cp scripts/{common,install}.sh "$bundle/scripts/"
cp deploy/{jasmine.service,init-db.sh,compose.yaml} "$bundle/deploy/"
touch "$bundle"/{images.lock,images.tar}
(cd "$bundle" && find scripts deploy images.tar images.lock -type f -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$work/test.key"
openssl pkey -in "$work/test.key" -pubout -out "$work/test.pub"
openssl dgst -sha256 -sign "$work/test.key" -out "$bundle/SHA256SUMS.sig" "$bundle/SHA256SUMS"
check() { scripts/check-release.sh "$bundle" "$work/test.pub"; }
reject() { if check >/dev/null 2>&1; then echo "Expected rejection" >&2; exit 1; fi; }
check
touch "$bundle/deb/extra.deb"
reject
mv "$bundle/deb/extra.deb" "$work/extra"
ln -s "$work/extra" "$bundle/deb/link"
reject
unlink "$bundle/deb/link"
echo altered > "$bundle/images.lock"
reject
: > "$bundle/images.lock"
check
echo altered >> "$bundle/SHA256SUMS"
reject
echo "Release manifest and systemd checks passed"

# Exercise rollback logic using only local command fixtures and temporary directories.
mkdir -p "$work/upgrade"/{scripts,app,var}
cp scripts/upgrade.sh "$work/upgrade/scripts/"
cd "$work/upgrade"
export TEST_ROOT="$PWD"
cat >scripts/common.sh <<'MOCK'
set -euo pipefail
ROOT=$TEST_ROOT
APP=$ROOT/app
VAR=$ROOT/var
IMAGES=(api:test)
root_only() { :; }
systemctl() { echo "$*" >> "$ROOT/commands"; }
docker() { echo "$*" >> "$ROOT/commands"; echo 'sha256:sample'; }
dc() { echo "dc $*" >> "$ROOT/commands"; }
MOCK
cat >scripts/backup.sh <<'MOCK'
#!/bin/bash
mkdir "$1" "$2"
MOCK
cat >scripts/install.sh <<'MOCK'
#!/bin/bash
echo updated > "$TEST_ROOT/app/version"
if [[ "$STAGE" = after ]]; then touch "$JASMINE_REHEARSE/migration-started"; fi
exit 17
MOCK
chmod +x scripts/*.sh
echo previous > app/version
if STAGE=before scripts/upgrade.sh first key1; then exit 1; fi
grep -q '^start jasmine$' commands
grep -q '^previous$' app/version
: > commands
if STAGE=after scripts/upgrade.sh second key2; then exit 1; fi
if grep -q '^start jasmine$' commands; then exit 1; fi
grep -q '^updated$' app/version
echo "Upgrade rollback boundaries passed"
