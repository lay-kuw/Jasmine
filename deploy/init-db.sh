#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres --set=app_pass="$APP_PASS" <<'SQL'
CREATE ROLE jasmine LOGIN PASSWORD :'app_pass';
CREATE DATABASE jasmine OWNER jasmine;
SQL
