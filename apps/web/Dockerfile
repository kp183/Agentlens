# ── AgentLens Web — development image ────────────────────────────────────────
FROM node:20-slim

WORKDIR /app

# Copy manifests first for reproducible, cached dependency installation.
COPY package.json package-lock.json ./

RUN npm ci

# Source is mounted as a volume at runtime for hot reload
COPY . .

CMD ["npm", "run", "dev"]
