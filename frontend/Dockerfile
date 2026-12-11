# syntax=docker/dockerfile:1
# Frontend image: Vite build served by nginx (SPA fallback). The edge nginx in
# infra/nginx proxies "/" to this container and /api, /ws to the backend.

FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# the browser calls the same origin ("/api/v1", "/ws/..."), so no API URL is baked in
RUN npm run build

FROM nginx:alpine AS serve
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=15s --timeout=3s --retries=5 CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
