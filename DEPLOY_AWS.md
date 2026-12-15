# AWS EC2 + Docker + CI/CD Deployment Guide

This setup runs all 3 services in Docker (`frontend` Nginx + `backend` FastAPI/Playwright + `whatsapp-gateway` Node/Chromium) with persistent volumes so your WhatsApp QR pairings, CodeChef profiles, and accounts survive redeploys.

## 1. Launch an AWS EC2 Instance
1. Open **AWS EC2 → Launch Instance**:
   - **OS:** Ubuntu Server 24.04 LTS (or 22.04 LTS)
   - **Instance type:** `t3a.medium` (4 GB RAM, recommended) or `t3.micro` (1 GB RAM Free Tier — requires adding 3 GB swap in step 2)
   - **Storage:** 20–30 GB `gp3` SSD
   - **Security Group Inbound Rules:**
     - `22` (SSH) → Your IP
     - `80` (HTTP) → `0.0.0.0/0`
     - `443` (HTTPS) → `0.0.0.0/0`
     - *(Do **not** open `8000` or `3001`; Nginx proxies `/api/` internally.)*
2. Attach an **Elastic IP** so the server IP stays fixed.

## 2. First-Time Setup on EC2 (SSH in once)
```bash
# Install Docker + Docker Compose plugin
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu
newgrp docker

# (Required if using t3.micro 1 GB RAM Free Tier) Add 3 GB swap
sudo fallocate -l 3G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Prepare app directory & environment file
sudo mkdir -p /opt/codechef-ops
sudo chown ubuntu:ubuntu /opt/codechef-ops
```

Copy `.env.docker.example` to `/opt/codechef-ops/.env` and fill in your values (`GHCR_OWNER`, `GEMINI_API_KEY`, `JWT_SECRET_KEY`, `CORS_ORIGINS`).

## 3. Configure GitHub Secrets for Auto CI/CD
In your GitHub repo **Settings → Secrets and variables → Actions → New repository secret**:
- `EC2_HOST` — Your EC2 public / Elastic IP
- `EC2_USER` — `ubuntu`
- `EC2_SSH_KEY` — Full contents of your EC2 `.pem` private key
- `GHCR_READ_TOKEN` — *(Only needed if your GitHub repo/packages are private: a GitHub PAT with `read:packages`)*

Every push to `main` will automatically:
1. Run `pytest tests/test_api.py`, `node --check index.js`, and `npm run build`
2. Build & push `backend`, `gateway`, and `frontend` Docker images to `ghcr.io`
3. SSH into EC2, pull the new images, restart containers with persistent volumes intact, and check `/health`

## 4. Enable HTTPS (Recommended for Mobile)
Point a domain/subdomain `A` record to your EC2 Elastic IP, then install Caddy or Certbot on the host (or put Cloudflare Proxy/Tunnel in front of port `80`).

## 5. Test Docker Locally First (Optional)
```bash
docker compose up -d --build
```
Then open `http://localhost`.
