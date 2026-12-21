#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
root_only
data=$(realpath "${1:?バックアップを指定してください}")
keys=$(realpath "${2:?暗号鍵のバックアップを指定してください}")
bundle=$(realpath "${3:?オフライン配布フォルダを指定してください}")
verify_release "$bundle"
[[ ! -e "$CONF" && ! -e "$VAR" && ! -e "$APP" ]] || fail '未使用ホストにのみ復元可能です'
(cd "$data" && sha256sum -c SHA256SUMS)
(cd "$keys" && sha256sum -c "$data/key-check")
install -d -m 0700 "$CONF" "$VAR"
python3 - "$data/data.tar" "$VAR" "$keys/secrets.tar" "$CONF" <<'PY'
import sys,tarfile
for archive,path in zip(sys.argv[1::2],sys.argv[2::2]):
    with tarfile.open(archive) as src:
        for item in src:
            if not item.isfile() and not item.isdir():
                sys.exit('Unexpected backup member')
            src.extract(item,path=path,filter='data')
PY
chown -R 16001:16001 "$VAR/data"
chmod 0600 "$CONF/settings" "$CONF/key"
JASMINE_RESTORE="$data/db.dump" "$ROOT/scripts/install.sh" --offline "$bundle"
