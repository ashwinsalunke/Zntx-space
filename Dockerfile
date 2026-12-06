FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:24-bookworm-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production HOST=0.0.0.0 PORT=5180
COPY package*.json ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade zlib1g libzstd1 libpam0g libpam-modules libpam-modules-bin libpam-runtime \
    && rm -rf /var/lib/apt/lists/*
RUN npm ci --omit=dev && npm cache clean --force \
    && rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx
COPY --from=build /app/dist ./dist
COPY server ./server
COPY shared ./shared
COPY fixtures/docking ./fixtures/docking
RUN mkdir -p /app/.data && chown node:node /app/.data
USER node
EXPOSE 5180
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD node -e "fetch('http://127.0.0.1:5180/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "server/index.js"]

FROM runtime AS with-docking
USER root
COPY scripts/setup-docking.mjs ./scripts/setup-docking.mjs
RUN node scripts/setup-docking.mjs \
    && install -m 0755 .tools/vina/vina_*_linux_* /usr/local/bin/vina \
    && rm -rf .tools scripts
ENV DOCKING_VINA_PATH=/usr/local/bin/vina
USER node

FROM runtime AS standard
