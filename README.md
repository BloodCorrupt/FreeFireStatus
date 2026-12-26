# Free Fire Status Panel

A protected web dashboard for monitoring Free Fire friend list online status and in-game activity (Lobby, In Match, In Squad, Custom Room) via Free Fire's login + TCP status protocol.

## Features
- **Web UI Upload**: Upload `guest100067.dat`, `.txt`, or `.json` files directly from the browser and store credentials in the database.
- **Account Switcher**: Save multiple guest accounts and switch the active TCP connection on the fly.
- **Multi-Database Support**: Compatible with **SQLite**, **PostgreSQL**, and **MySQL** via `DATABASE_URL`.
- **Protected Dashboard**: Cookie-based JWT authentication (`ADMIN_USERNAME` & `ADMIN_PASSWORD`).
- **Railway Ready**: Includes `Dockerfile`, `Procfile`, `railway.json`, and `/health` endpoint.

## Local Development (SQLite)
1. Copy `.env.example` to `.env` and adjust `ADMIN_PASSWORD` / `SESSION_SECRET`.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the server:
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
4. Open `http://localhost:8000`, sign in, and upload `guest100067.dat`.

## Deploying to Railway
1. Push this repository to GitHub and create a new Railway project from the repo.
2. Add a **PostgreSQL** or **MySQL** plugin in Railway (Railway automatically injects `DATABASE_URL`).
3. Set environment variables in Railway:
   - `ADMIN_USERNAME`
   - `ADMIN_PASSWORD`
   - `SESSION_SECRET`
   - Optional: `FF_RELEASE_VERSION`, `FF_CLIENT_VERSION`, `FF_CLIENT_VERSION_CODE`, `FF_LOGIN_URL`
4. Railway will build using `Dockerfile` and check `/health`.
