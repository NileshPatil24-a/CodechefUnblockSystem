# Start all three services in separate PowerShell windows (Backend, WhatsApp Gateway, React Frontend)
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; & '$root\myenv\Scripts\uvicorn.exe' main:app --reload --reload-dir app --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\whatsapp-gateway'; npm start"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm run dev"

Write-Host "Started:"
Write-Host "  - FastAPI Backend:     http://127.0.0.1:8000/docs"
Write-Host "  - WhatsApp Gateway:    http://127.0.0.1:3001/health"
Write-Host "  - React Ops Dashboard: http://127.0.0.1:5173"
