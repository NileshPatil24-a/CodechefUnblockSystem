# CodeChef Multi-Operator Assessment & Unblock System

An operations platform connecting **multiple support team WhatsApp sessions**, **FastAPI**, **PostgreSQL/SQLite**, **Playwright + MCP**, and a **React Dashboard**.

## Architecture

- `backend/` — Python FastAPI server, SQLAlchemy registry (`SupportOperator`, `College`, `Assessment`, `WhatsAppGroup`, `UnblockRequest`, `AuditLog`), message parser, multi-operator routing, Playwright automation (`mock` and `live` modes), and FastMCP server (`app/mcp/server.py`).
- `whatsapp-gateway/` — Node.js `whatsapp-web.js` multi-session gateway on port `3001`. Each support engineer gets an isolated `LocalAuth({ clientId: operator_key })` session, live QR code endpoint for the React UI, group discovery, and per-operator message sending.
- `frontend/` — React + Vite dashboard on port `5173` for managing support staff WhatsApp connections, college assessments (`https://www.codechef.com/manage/{code}?tab=contest_problems`), group-to-operator routing, live unblock queue, and audit logs.

## Quick Start

1. Backend dependencies (already installed in `myenv` if setup ran):
   ```powershell
   .\myenv\Scripts\pip.exe install -r backend\requirements.txt
   ```
   Optional for live browser mode:
   ```powershell
   .\myenv\Scripts\playwright.exe install chromium
   ```
2. Gateway & Frontend dependencies:
   ```powershell
   cd whatsapp-gateway; npm install
   cd ..\frontend; npm install
   ```
3. Run all services:
   ```powershell
   .\start-dev.ps1
   ```
4. Open `http://127.0.0.1:5173`, click **Seed Demo Data** (or add your real support operators and colleges), and pair each support person's WhatsApp via QR code in **Support & WhatsApp**.

## Switching to Live CodeChef Automation

Copy `backend/.env.example` to `backend/.env`, set `CODECHEF_MODE=live`, and click **CodeChef Login** next to each operator in the dashboard to sign in once with their persistent Chrome profile.
