# Dev image: `next dev` with the source bind-mounted by docker compose.
# A production image (next build + standalone output) comes with the VPS deploy in Phase 7.
FROM node:22-alpine

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
EXPOSE 3000
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0"]
