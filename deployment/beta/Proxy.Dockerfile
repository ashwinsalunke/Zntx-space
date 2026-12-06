FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 AS upstream
RUN mkdir -p /runtime/data /runtime/config

FROM scratch
COPY --from=upstream /usr/bin/caddy /usr/bin/caddy
COPY --from=upstream /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=upstream --chown=10001:10001 /runtime/data/ /data/
COPY --from=upstream --chown=10001:10001 /runtime/config/ /config/
COPY deployment/beta/Caddyfile /etc/caddy/Caddyfile
COPY deployment/beta/gateway.caddy /etc/scrapetx/gateway.caddy
ENV XDG_DATA_HOME=/data XDG_CONFIG_HOME=/config
USER 10001:10001
ENTRYPOINT ["/usr/bin/caddy"]
CMD ["run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
