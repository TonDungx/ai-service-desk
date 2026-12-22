FROM node:24-alpine AS build
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG API_URL=http://api:8103
ENV API_URL=$API_URL
RUN npm run build

FROM node:24-alpine
WORKDIR /srv
COPY --from=build /srv/.next/standalone ./
COPY --from=build /srv/.next/static ./.next/static
ENV PORT=3103 HOSTNAME=0.0.0.0
USER node
CMD ["node", "server.js"]
