#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
root_only
if systemctl is-active --quiet jasmine.service; then
    fail '稼働中です。更新は scripts/upgrade.sh を使用してください'
fi
mode=online
case ${1:-} in
    --offline) mode=offline; bundle=$(realpath "${2:?配布フォルダを指定してください}") ;;
    '') ;;
    *) fail "install.sh [--offline DIR]" ;;
esac
if [[ "$mode" == offline ]]; then
    verify_release "$bundle"
    ROOT=$bundle
fi
# Ask every question before the long build so that nothing later competes for stdin.
# INSTALL_* variables allow unattended installation; they are never written to disk as-is.
ask() {
    local var=$1 prompt=$2 secret=${3:-}
    if [[ -n ${!var+x} ]]; then return; fi
    if [[ -n $secret ]]; then
        read -rsp "$prompt" "$var" || fail '入力が中断されました'
        echo
    else
        read -rp "$prompt" "$var" || fail '入力が中断されました'
    fi
}
if [[ ! -e "$CONF/settings" ]]; then
    [[ ! -e "$VAR/postgres/PG_VERSION" ]] || fail '既存の設定・暗号鍵を復元してください'
    ask INSTALL_HOST '利用する FQDN または IPv4 > '
    ask INSTALL_ADMIN_IPS '緊急管理者の接続元 IP または CIDR（カンマ区切り）> '
    ask INSTALL_CIDRS '管理対象および踏み台の許可 CIDR（カンマ区切り、空欄は拒否）> '
    ask INSTALL_SERVERS 'LDAP / SMTP ホスト名（カンマ区切り、空欄は拒否）> '
    ask INSTALL_PORT 'Web の HTTPS ポート（空欄は 443）> '
    INSTALL_PORT=${INSTALL_PORT:-443}
    valid_port "$INSTALL_PORT" || fail 'ポートは 1〜65535 で指定してください'
    python3 - "$INSTALL_HOST" "$INSTALL_ADMIN_IPS" "$INSTALL_CIDRS" "$INSTALL_SERVERS" <<'PY'
import sys,ipaddress,re
host,ips,nets,names=sys.argv[1:]
for name in [host]+(names.split(',') if names else []):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,252}',name):
        sys.exit('FQDN または IPv4 が不正です')
try:
    for addr in ips.split(','):ipaddress.ip_network(addr,strict=False)
    for net in nets.split(',') if nets else []:ipaddress.ip_network(net)
except ValueError as e:
    sys.exit(f'IP アドレスまたは CIDR が不正です: {e}')
PY
fi
if [[ ! -e "$CONF/initialized" ]]; then
    if [[ -z ${INSTALL_ADMIN_PASSWORD+x} ]]; then
        ask INSTALL_ADMIN_PASSWORD '緊急管理者 admin パスワード（16文字以上）> ' secret
        unset confirm
        ask confirm '再入力 > ' secret
        [[ "$INSTALL_ADMIN_PASSWORD" == "$confirm" ]] || fail 'パスワードが一致しません'
        unset confirm
    fi
    (( ${#INSTALL_ADMIN_PASSWORD} >= 16 )) || fail 'パスワードは16文字以上にしてください'
fi
if [[ "$mode" == online ]] && ! docker compose version >/dev/null 2>&1; then
    . /etc/os-release
    [[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || fail 'Ubuntu 24.04 + Docker Compose v2 が必要です'
    apt-get update </dev/null
    packages=(docker.io docker-compose-v2 openssl ca-certificates curl)
    # BuildKit avoids the deprecated legacy builder when the package is available.
    apt-cache show docker-buildx >/dev/null 2>&1 && packages+=(docker-buildx)
    DEBIAN_FRONTEND=noninteractive apt-get install -y "${packages[@]}" </dev/null
fi
if [[ "$mode" == offline ]] && ! docker compose version >/dev/null 2>&1; then
    compgen -G "$bundle/deb/*.deb" >/dev/null || fail 'Docker Compose v2 未導入。依存 deb を含む配布物が必要です'
    DEBIAN_FRONTEND=noninteractive apt-get --no-download install -y "$bundle"/deb/*.deb </dev/null
fi
docker compose version
systemctl enable --now docker
install -d -m 0700 "$CONF" "$VAR" "$APP" "$APP/deploy" "$APP/scripts"
install -d -m 0700 -o 16001 -g 16001 "$VAR/data" "$VAR/socket" "$CONF/tls"
install -d -m 0755 "$CONF/trust"
if [[ ! -e "$CONF/settings" ]]; then
    {
        echo "HOSTNAME_JASMINE=$INSTALL_HOST"
        echo "JASMINE_ADMIN_IPS=$INSTALL_ADMIN_IPS"
        echo "JASMINE_CIDRS=$INSTALL_CIDRS"
        echo "JASMINE_SERVERS=$INSTALL_SERVERS"
        echo "JASMINE_PORT=$INSTALL_PORT"
        echo "DB_PASS=$(openssl rand -hex 32)"
        echo "PG_ADMIN_PASS=$(openssl rand -hex 32)"
        echo "REDIS_PASS=$(openssl rand -hex 32)"
    } > "$CONF/settings"
fi
host=$(sed -n 's/^HOSTNAME_JASMINE=//p' "$CONF/settings")
if [[ ! -e "$CONF/key" ]]; then
    [[ ! -e "$VAR/postgres/PG_VERSION" ]] || fail '既存の暗号鍵を復元してください'
    openssl rand -base64 32 | tr '+/' '-_' > "$CONF/key"
fi
chown 16001:16001 "$CONF/key"
chmod 0400 "$CONF/key"
chmod 0600 "$CONF/settings"
if [[ ! -e "$CONF/tls/server.key" && ! -e "$CONF/tls/fullchain.pem" ]]; then
    san=DNS
    [[ $host =~ ^[0-9.]+$ ]] && san=IP
    openssl req -x509 -newkey rsa:3072 -nodes -days 30 -subj "/CN=$host" -addext "subjectAltName=$san:$host" \
        -keyout "$CONF/tls/server.key" -out "$CONF/tls/fullchain.pem"
    echo "検証用の自己署名証明書（30日）です。運用前に内部CA証明書に交換してください。"
fi
chown 16001:16001 "$CONF/tls/"{fullchain.pem,server.key}
chmod 0400 "$CONF/tls/"{fullchain.pem,server.key}
[[ -s "$CONF/trust/ca.pem" ]] || install -m 0644 /etc/ssl/certs/ca-certificates.crt "$CONF/trust/ca.pem"
chmod 0644 "$CONF/trust/ca.pem"
if [[ "$mode" == offline ]]; then load_release "$bundle"; else build_release; fi
for f in compose.yaml jasmine.service; do install -m 0644 "$ROOT/deploy/$f" "$APP/deploy/"; done
install -m 0755 "$ROOT/deploy/init-db.sh" "$APP/deploy/"
for f in common verify backup restore port; do install -m 0700 "$ROOT/scripts/$f.sh" "$APP/scripts/"; done
dc config --quiet
dc run --rm --no-deps -T api python - <<'PYTHON'
import os, socket, tempfile
from backend.db import ROOT, KEY, cipher
# Import every entry point so that a missing dependency fails here, before the service is enabled.
import backend.api, backend.scheduler, backend.worker, kombu.transport.redis
if os.getuid()!=16001 or KEY.stat().st_uid!=16001:
    raise SystemExit('Invalid UID or key owner')
cipher()
with tempfile.TemporaryFile(dir=ROOT) as f:
    f.write(b'check')
with tempfile.TemporaryDirectory(dir='/run/jasmine') as folder:
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind(folder+'/probe.sock')
PYTHON
dc run --rm --no-deps -T --entrypoint nginx nginx -t -e stderr </dev/null
dc up --no-build --pull never -d --wait postgres redis </dev/null
if [[ -n ${JASMINE_RESTORE:-} ]]; then
    dc exec -T postgres pg_restore -U postgres -d jasmine --exit-on-error --single-transaction < "$JASMINE_RESTORE"
    dc exec -T postgres psql -U postgres -d jasmine -v ON_ERROR_STOP=1 </dev/null \
        -c "DELETE FROM sessions; INSERT INTO audit_logs (id,actor,action,resource,created) VALUES(gen_random_uuid()::text,'system','restore','',extract(epoch from now()));"
fi
if [[ -n ${JASMINE_REHEARSE:-} ]]; then
    trial="jasmine_trial_$$"
    dc exec -T postgres createdb -U postgres -O jasmine "$trial" </dev/null
    trap 'dc exec -T postgres dropdb -U postgres "$trial"' EXIT
    dc exec -T postgres pg_restore -U postgres -d "$trial" --exit-on-error --single-transaction < "$JASMINE_REHEARSE/db.dump"
    # shellcheck disable=SC2016
    dc run --rm --no-deps -T -e TRIAL="$trial" api sh -ec </dev/null '
        export DATABASE_URL="${DATABASE_URL%/*}/$TRIAL"
        alembic upgrade head
        alembic current --check-heads
        python -c "from backend.db import DB,User; assert DB().query(User).filter_by(username=\"admin\").count()==1"
    '
    dc exec -T postgres dropdb -U postgres "$trial" </dev/null
    trap - EXIT
    touch "$JASMINE_REHEARSE/migration-started"
fi
dc run --rm --no-deps -T api alembic upgrade head </dev/null
printf '%s\n' "${INSTALL_ADMIN_PASSWORD:-}" | dc run --rm --no-deps -T api python -m backend.db
unset INSTALL_ADMIN_PASSWORD
touch "$CONF/initialized"
install -m 0644 "$ROOT/deploy/jasmine.service" /etc/systemd/system/jasmine.service
systemd-analyze verify --man=no --recursive-errors=no /etc/systemd/system/jasmine.service
systemctl daemon-reload
systemctl enable --now jasmine.service
"$APP/scripts/verify.sh" </dev/null
echo
echo "導入が完了しました。ブラウザで $(web_url) を開き、緊急管理者 admin でログインしてください。"
