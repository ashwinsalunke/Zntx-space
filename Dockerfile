FROM node:24-trixie-slim@sha256:83079001d4ca6bf276035aa1c7b819b9542fc87a858a4fdc52ccc014bbf92143 AS node-source

FROM node-source AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM node-source AS production-dependencies
WORKDIR /app
COPY package*.json ./
RUN npm ci --omit=dev --no-audit --no-fund

FROM node-source AS vina
WORKDIR /app
COPY package.json ./
COPY server/docking-runtime.js ./server/docking-runtime.js
COPY scripts/setup-docking.mjs ./scripts/setup-docking.mjs
RUN node scripts/setup-docking.mjs \
    && install -m 0755 .tools/vina/vina_*_linux_* /vina

FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS runtime
WORKDIR /app
ENV NODE_ENV=production HOST=0.0.0.0 PORT=5180
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends ca-certificates libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node-source /usr/local/bin/node /usr/local/bin/node
COPY package.json ./
COPY --from=production-dependencies /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
COPY server ./server
COPY shared ./shared
COPY fixtures/docking ./fixtures/docking
RUN install -d -m 0700 -o 1000 -g 1000 /app/.data
USER 1000:1000
EXPOSE 5180
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD node -e "fetch('http://127.0.0.1:5180/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "server/index.js"]

FROM runtime AS with-docking
COPY --from=vina /vina /usr/local/bin/vina
ENV DOCKING_VINA_PATH=/usr/local/bin/vina

FROM runtime AS standard
