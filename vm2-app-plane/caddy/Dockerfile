# Stage 1: Build static React/Vite operational UI
FROM node:20-alpine AS builder

WORKDIR /app

ARG VITE_API_BASE_URL=/api
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
# Guard Node heap during Vite/TypeScript build on 4 GB RAM hosts
ENV NODE_OPTIONS="--max-old-space-size=1024"

COPY frontend-ops/package.json frontend-ops/package-lock.json* ./
RUN npm install --no-audit --no-fund

COPY frontend-ops/tsconfig.json frontend-ops/tsconfig.node.json frontend-ops/vite.config.ts frontend-ops/tailwind.config.js frontend-ops/postcss.config.js frontend-ops/index.html ./
COPY frontend-ops/public ./public
COPY frontend-ops/src ./src

RUN npm run build

# Stage 2: Serve static assets directly from Caddy gateway (no Nginx container)
FROM caddy:2.11.9-alpine

COPY --from=builder /app/dist /srv/frontend
