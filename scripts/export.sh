#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
root_only
out=$(realpath -m "${1:?出力用の新規フォルダを指定してください}")
[[ "$out/" != "$ROOT/"* ]] || fail 'プロジェクト外に出力してください'
mkdir -m 0700 "$out"
mkdir "$out"/{deploy,scripts,docs,deb,inventory,licenses}
build_release
docker save -o "$out/images.tar" "${IMAGES[@]}"
for tag in "${IMAGES[@]}"; do
    docker run --rm --network none --user 0 --entrypoint sh "$tag" -ec '
        set -- /usr/share/doc /usr/share/licenses /usr/local/lib /opt/ui-licenses
        for dir do
            if test -d "$dir"; then
                find "$dir" -type f \( -iname "license*" -o -iname "licence*" -o -iname "notice*" -o -name copyright -o -name COPYING \)
            fi
        done | tar -cf - -T -
    ' > "$out/licenses/${tag%:*}.tar"
    tar tf "$out/licenses/${tag%:*}.tar" >/dev/null
    echo "$tag $(docker image inspect --format '{{.Id}}' "$tag")" >> "$out/images.lock"
    docker run --rm --network none --entrypoint sh "$tag" -c 'if command -v dpkg-query >/dev/null; then dpkg-query -W; else apk info -v; fi' > "$out/inventory/${tag%:*}.txt"
done
docker run --rm --network none --entrypoint cat jasmine-web:local /opt/ui.cdx.json > "$out/inventory/frontend.cdx.json"
docker run --rm --network none jasmine-api:local python -m pip inspect > "$out/inventory/python.json"
if [[ -n ${2:-} ]]; then cp "$2"/*.deb "$out/deb/"; fi
cp "$ROOT/deploy/"{compose.yaml,init-db.sh,jasmine.service} "$out/deploy/"
cp "$ROOT/scripts/"{install,upgrade,backup,restore,common,verify,port,check-release}.sh "$out/scripts/"
cp "$ROOT/docs/install.md" "$out/docs/"
(cd "$out" && find deploy scripts docs deb inventory licenses images.tar images.lock -type f -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
echo "$out/SHA256SUMS を署名し、安全な経路で配布してください"
