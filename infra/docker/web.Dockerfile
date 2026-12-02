# React dashboard, served by nginx with /api proxied to dashboard-api.
FROM node:22-alpine AS build
WORKDIR /app

COPY dashboard/web/package.json /app/package.json
RUN npm install

COPY dashboard/web /app
RUN npm run build

FROM nginx:1.27-alpine
COPY infra/nginx/dashboard.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
