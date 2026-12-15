FROM node:20-slim

ENV PUPPETEER_SKIP_CHROMIUM_DOWNLOAD=true \
    CHROME_PATH=/usr/bin/chromium

# Let apt resolve Chromium's exact OS shared libraries across Debian releases
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    ca-certificates \
    fonts-liberation \
    xdg-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY package*.json ./
RUN npm ci --omit=dev

COPY index.js ./

RUN mkdir -p /app/.wwebjs_auth /app/.wwebjs_cache

EXPOSE 3001

CMD ["node", "index.js"]
