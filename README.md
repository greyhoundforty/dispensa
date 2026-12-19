# Pantry v0.1
Single-household grocery management prototype. No expenses or external APIs.

## Start
Copy `.env.example` to `.env`, set a unique password, then run `docker compose up --build -d`. Open http://localhost:8000. Docker binds to loopback for safety. For household devices, configure a trusted HTTPS reverse proxy and set PANTRY_SECURE_COOKIE=1; do not expose the development HTTP server publicly. All members currently share one password and have equal access. Back up the SQLite volume using SQLite's backup command or stop the service before copying the database.

Without Docker: install requirements in a virtual environment, set PANTRY_PASSWORD in your shell, and run `uvicorn app:app` from this directory.

## Features
Master list, store filters, remembered item defaults, package counts and sizes, editable store schedules and aisle category ordering, checkout history, shared SQLite data and periodic refresh. Checkout records checked items only and schedules the next trip relative to today. Monthly is currently a 30-day interval. Initial trip dates are today; configure them in Stores. No sample groceries are inserted.

## Limitations
Vanilla HTML/JS and direct SQLite instead of React/SQLAlchemy to minimize setup. Shared password rather than individual accounts or invitations. No offline writes, real-time sockets, per-store package catalog, recipes, pantry inventory, or smart restocking yet. PWA manifest included; installation depends on browser and HTTPS. No production security audit. Use a trusted private network or authenticated HTTPS proxy. The history view displays the latest 200 purchases. Schema migrations are not yet implemented.
