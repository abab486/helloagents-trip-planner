# Frontend build: Vite static files served by nginx, /api proxied to the API.
FROM node:20-alpine AS build

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .

# In Docker, use relative URLs so nginx can proxy /api and /health.
ARG VITE_API_BASE_URL=/
# 高德 JS Key 在编译期写进产物；不传则地图降级，不影响行程正文
ARG VITE_AMAP_WEB_JS_KEY=
ARG VITE_AMAP_SECURITY_JS_CODE=
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
ENV VITE_AMAP_WEB_JS_KEY=$VITE_AMAP_WEB_JS_KEY
ENV VITE_AMAP_SECURITY_JS_CODE=$VITE_AMAP_SECURITY_JS_CODE
RUN npm run build

FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
