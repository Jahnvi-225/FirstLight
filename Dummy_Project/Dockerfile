# ---- build stage ----
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json* ./
COPY tsconfig.json ./
RUN npm install
COPY prisma ./prisma
COPY src ./src
RUN npx prisma generate && npm run build \
  && mkdir -p dist/modules/docs \
  && cp src/modules/docs/openapi.yaml dist/modules/docs/openapi.yaml

# ---- runtime stage ----
FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
RUN apk add --no-cache openssl
COPY package.json package-lock.json* ./
RUN npm install --omit=dev
COPY prisma ./prisma
COPY --from=build /app/node_modules/.prisma ./node_modules/.prisma
COPY --from=build /app/dist ./dist
COPY prisma ./prisma
COPY src ./src
RUN npm install tsx --no-save || true
EXPOSE 3000
# Migrate + seed on boot (demo-friendly), then start API
CMD ["sh", "-c", "npx prisma migrate deploy && npx tsx prisma/seed.ts; node dist/server.js"]
