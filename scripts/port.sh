#!/usr/bin/env bash
# Change the published HTTPS port: sudo ./scripts/port.sh 8443
source "$(dirname "$0")/common.sh"
root_only
port=${1:?'使い方: port.sh ポート番号（既定は 443）'}
valid_port "$port" || fail 'ポートは 1〜65535 で指定してください'
[[ -f "$CONF/settings" ]] || fail '未導入です。先に scripts/install.sh を実行してください'
current=$(sed -n 's/^JASMINE_PORT=//p' "$CONF/settings")
if [[ ${current:-443} == "$port" ]]; then
    echo "すでに $port です"
    exit 0
fi
if ss -Hltn "sport = :$port" | grep -q .; then
    fail "ポート $port は他のプロセスが使用中です"
fi
tmp=$(mktemp "$CONF/settings.XXXXXX")
grep -v '^JASMINE_PORT=' "$CONF/settings" > "$tmp" || true
echo "JASMINE_PORT=$port" >> "$tmp"
chmod 0600 "$tmp"
mv "$tmp" "$CONF/settings"
# The Origin check and published port both come from the settings file.
systemctl restart jasmine.service
"$APP/scripts/verify.sh" >/dev/null
echo "変更しました: $(web_url)"
echo "ファイアウォールやロードバランサーで旧ポート ${current:-443} を許可していた場合は合わせて変更してください。"
