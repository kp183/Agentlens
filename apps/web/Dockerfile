# ── AgentLens Web — development image ────────────────────────────────────────
FROM node:20-slim

WORKDIR /app

# Copy manifests first for reproducible, cached dependency installation.
COPY package.json package-lock.json ./

RUN npm ci

# Include source in the image so the documented Compose stack starts without a large Windows bind mount.
COPY . .

CMD ["npm", "run", "dev"]
