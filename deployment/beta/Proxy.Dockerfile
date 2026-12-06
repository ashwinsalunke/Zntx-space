FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 AS upstream
RUN mkdir -p /runtime/data /runtime/config

FROM golang:1.27.4-alpine@sha256:70bd7ddea8b6cbe5d6943cde279d6b67feb10cc924fb9100d1d8757c1575b280 AS patched
ENV CGO_ENABLED=0 GOTOOLCHAIN=local
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    go install github.com/caddyserver/xcaddy/cmd/xcaddy@v0.4.7 \
    && xcaddy build v2.11.9 --output /usr/bin/caddy \
       --replace golang.org/x/net=golang.org/x/net@v0.62.0 \
       --replace github.com/klauspost/compress=github.com/klauspost/compress@v1.20.2 \
       --replace github.com/smallstep/certificates=github.com/smallstep/certificates@v0.30.3-0.20261105213751-6d5a251fbe01 \
       --replace github.com/smallstep/cli-utils=github.com/smallstep/cli-utils@v0.13.0 \
       --replace github.com/go-jose/go-jose/v4=github.com/go-jose/go-jose/v4@v4.1.9

FROM scratch
COPY --from=patched /usr/bin/caddy /usr/bin/caddy
COPY --from=upstream /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=upstream --chown=10001:10001 /runtime/data/ /data/
COPY --from=upstream --chown=10001:10001 /runtime/config/ /config/
COPY deployment/beta/Caddyfile /etc/caddy/Caddyfile
COPY deployment/beta/gateway.caddy /etc/scrapetx/gateway.caddy
COPY deployment/beta/server-options.caddy /etc/scrapetx/server-options.caddy
ENV XDG_DATA_HOME=/data XDG_CONFIG_HOME=/config
USER 10001:10001
ENTRYPOINT ["/usr/bin/caddy"]
CMD ["run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
