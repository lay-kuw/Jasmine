#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
root_only
data=$(realpath -m "${1:?DB・ログの保存先}")
keys=$(realpath -m "${2:?暗号鍵の保存先}")
shift 2
if [[ ${1:-} == --offline ]]; then
    verify_release "${2:?配布フォルダを指定してください}"
elif (( $# )); then
    fail 'upgrade.sh DATA KEYS [--offline DIR]'
fi
# Keep previous images addressable even after docker build/load changes local tags.
declare -a refs
for image in "${IMAGES[@]}"; do
    refs+=("$(docker image inspect --format '{{.Id}}' "$image")")
done
JASMINE_UPGRADE=1 "$ROOT/scripts/backup.sh" "$data" "$keys"
trap 'systemctl start jasmine' EXIT
snapshot=$(mktemp -d "$VAR/upgrade.XXXXXXXX")
cp -a "$APP" "$snapshot/release"
for i in "${!IMAGES[@]}"; do
    docker tag "${refs[$i]}" "jasmine-previous-$i:${snapshot##*/}"
    echo "${IMAGES[$i]} ${refs[$i]}" >> "$snapshot/images.lock"
done
recover() {
    local status=$?
    if [[ -f "$data/migration-started" ]]; then
        echo "実DB移行開始後のエラーです。旧版を上書き起動せず、退避したDB・データと鍵を別ホストに復元してください。 $snapshot" >&2
    else
        dc stop
        for i in "${!IMAGES[@]}"; do docker tag "${refs[$i]}" "${IMAGES[$i]}"; done
        cp -a "$snapshot/release/." "$APP/"
        systemctl start jasmine
        echo "移行前に更新を中止し旧サービスを再開しました。 $snapshot" >&2
    fi
    exit "$status"
}
trap recover EXIT
JASMINE_REHEARSE="$data" "$ROOT/scripts/install.sh" "$@"
trap - EXIT
echo "更新前のイメージ・運用スクリプトの記録 $snapshot"
