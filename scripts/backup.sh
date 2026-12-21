#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
root_only
data=$(realpath -m "${1:?DB・ログ保存用の新規パスを指定してください}")
keys=$(realpath -m "${2:?暗号鍵保存用の別の新規パスを指定してください}")
[[ "$keys" != "$data" && "$keys/" != "$data/"* && "$data/" != "$keys/"* ]] || fail "別々の保管場所を指定してください"
for path in "$data" "$keys"; do
    [[ "$path/" != "$VAR/"* && "$path/" != "$CONF/"* && "$path/" != "$ROOT/"* ]] || fail "運用・開発ディレクトリ外を指定してください"
    mkdir -m 0700 "$path"
done
systemctl is-active --quiet jasmine || fail "稼働中の環境が必要です"
trap 'systemctl start jasmine' EXIT
systemctl stop jasmine
dc up -d --wait --no-build --pull never postgres
dc exec -T postgres psql -U postgres -d jasmine -v ON_ERROR_STOP=1 \
    -c "INSERT INTO audit_logs (id,actor,action,resource,created) VALUES(gen_random_uuid()::text,'system','backup','',extract(epoch from now()));"
dc exec -T postgres pg_dump -U postgres -Fc jasmine > "$data/db.dump"
dc exec -T postgres pg_restore -l < "$data/db.dump" > /dev/null
tar -C "$VAR" -cf "$data/data.tar" data
tar -C "$CONF" -cf "$keys/secrets.tar" settings initialized key tls trust
(cd "$keys" && sha256sum secrets.tar > SHA256SUMS)
cp "$keys/SHA256SUMS" "$data/key-check"
(cd "$data" && sha256sum data.tar db.dump key-check > SHA256SUMS)
(cd "$data" && sha256sum --strict -c SHA256SUMS)
(cd "$keys" && sha256sum --strict -c "$data/key-check")
if [[ ${JASMINE_UPGRADE:-} == 1 ]]; then
    dc stop postgres
    trap - EXIT
fi
echo "バックアップを保存しました"
