# Container image for Azure Container Apps.
# Session data is not in the image: the app reads the Parquet dataset from
# Azure Blob storage (PARQUET_BLOB_URL, set on the Container App) with DuckDB
# and caches the files it needs on local disk. public/ only holds small caches.

FROM node:22-bookworm-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:22-bookworm-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build \
    # Output tracing copies public/ into the bundle too; it is copied below.
    && rm -rf .next/standalone/public

FROM node:22-bookworm-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    DATA_SOURCE=parquet \
    PARQUET_CACHE_DIR=/tmp/f1-parquet
RUN groupadd --system app && useradd --system --gid app app
COPY --from=build --chown=app:app /app/.next/standalone ./
COPY --from=build --chown=app:app /app/.next/static ./.next/static
COPY --from=build --chown=app:app /app/public ./public
USER app
EXPOSE 3000
CMD ["node", "server.js"]
