#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
root_only
systemctl is-enabled --quiet jasmine
systemctl is-active --quiet jasmine
host=$(sed -n 's/^HOSTNAME_JASMINE=//p' "$CONF/settings")
port=$(sed -n 's/^JASMINE_PORT=//p' "$CONF/settings")
port=${port:-443}
curl --noproxy '*' --silent --show-error --fail --retry 12 --retry-all-errors --retry-delay 2 --max-time 5 \
    --resolve "$host:$port:127.0.0.1" --cacert "$CONF/tls/fullchain.pem" "https://$host:$port/health"
dc exec -T api python -c 'from backend.db import cipher,DB,User; cipher(); assert DB().query(User).filter_by(username="admin").count()==1'
dc exec -T api alembic current
dc exec -T postgres pg_isready -U postgres
dc exec -T redis redis-cli ping | grep -qx PONG
for service in $(dc config --services); do
    dc ps --services --status running | grep -Fx "$service"
done
web_url
