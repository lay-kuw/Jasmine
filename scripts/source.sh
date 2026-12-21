#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(realpath -m "${1:?出力先の新規ディレクトリを指定してください}")
mkdir -m 0700 "$out"
# A Git checkout exports exactly the committed tree; otherwise fall back to the reviewed file list.
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git diff --quiet HEAD || echo '注意: 未コミットの変更は含まれません' >&2
    git archive --format=tar.gz --prefix=Jasmine/ -o "$out/Jasmine-source.tar.gz" HEAD
    (cd "$out" && sha256sum Jasmine-source.tar.gz >SHA256SUMS && sha256sum -c SHA256SUMS)
    exit
fi
# Only include code, tests, and checked documentation.
{
    printf '%s\n' .dockerignore .gitignore README.md alembic.ini requirements{,-dev}.txt requirements.in Jasmine_Hub_Design_v0.1.md frontend/{.gitignore,index.html,package.json,package-lock.json,tsconfig.json,vite.config.ts}
    find backend migrations tests -type f -name '*.py'
    find deploy -type f \( -name '*.Dockerfile' -o -name '*.yaml' -o -name '*.sh' -o -name '*.service' -o -name '*.conf' \)
    find scripts -type f -name '*.sh'
    find docs -type f -name '*.md'
    find frontend/src frontend/tests prototype -type f -not -path '*/__pycache__/*' -not -path 'prototype/.local/*' \( -name '*.ts' -o -name '*.tsx' -o -name '*.js' -o -name '*.mjs' -o -name '*.py' -o -name '*.svg' -o -name '*.css' -o -name '*.html' -o -name '*.md' -o -name LICENSE \)
} | LC_ALL=C sort -u | tar --no-recursion --verbatim-files-from --owner=0 --group=0 --transform='s,^,Jasmine/,' -czf "$out/Jasmine-source.tar.gz" -T -
(cd "$out" && sha256sum Jasmine-source.tar.gz >SHA256SUMS && sha256sum -c SHA256SUMS)
