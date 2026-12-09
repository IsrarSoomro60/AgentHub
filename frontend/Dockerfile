# Builds the dashboard and puts the finished files into an nginx image. nginx.conf (mounted by compose.prod.yml) serves
# them from /srv/app and forwards /api to the backend.
FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /srv/app
