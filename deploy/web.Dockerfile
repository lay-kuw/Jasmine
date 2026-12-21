FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build && npm sbom --sbom-format=cyclonedx > /ui/ui.cdx.json
RUN mkdir /ui-licenses && find node_modules -type f \
    \( -iname 'license*' -o -iname 'licence*' -o -iname 'notice*' -o -iname 'copying*' \) -exec cp --parents {} /ui-licenses/ \;
FROM nginx:1.28-alpine
COPY --from=ui /ui-licenses /opt/ui-licenses
COPY --from=ui /ui/dist/ /srv/ui/
COPY --from=ui /ui/ui.cdx.json /opt/ui.cdx.json
COPY deploy/nginx.conf /etc/nginx/nginx.conf
RUN mkdir -p /tls /run/jasmine \
    && chmod -R a+rX /srv/ui /etc/nginx /opt/ui.cdx.json
USER 16001:16001
ENTRYPOINT ["nginx", "-e", "stderr", "-g", "daemon off;"]
