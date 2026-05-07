# PRD - Autobusai.lt - Vairuotojų Grafikų Sistema

## Original Problem Statement
"sukurk man programa, vairuotoju darbo grafikams ir autobusu marsrutu planams bei uzimtumui tvarkyti, reikia ,kad butu galima realiuoju laiku keisti duomenis, o vairuotojai tik atsizymeti ivykdyta darba"

## Architecture
- **Backend**: FastAPI + Motor (MongoDB) with JWT auth, bcrypt password hashing
- **Frontend**: React 19 + React Router + Tailwind + Phosphor Icons, Axios
- **Real-time**: Polling (every 5-10s) on dashboards
- **Design**: Swiss & High-Contrast (light theme, monochrome with status colors)
- **Language**: Lithuanian UI

## User Personas
1. **Administratorius** - manages all entities, creates users, full CRUD
2. **Dispečeris** - real-time fleet overview, schedule management, no delete
3. **Vairuotojas** - mobile-first; sees own shifts, marks Pradėti / Atlikta, updates passenger count

## Core Requirements
- Multi-role auth (admin, dispatcher, driver)
- Buses (plate, model, capacity, status)
- Routes (name, code, stops with times, duration)
- Shifts (driver + bus + route + date + start/end time + status + occupancy)
- Real-time bus occupancy and shift status
- Driver completes shifts with single tap

## What's Implemented (Feb 2026)
- JWT email/password auth (login, register, logout, /me) with bcrypt
- Admin seed + sample dispatcher/driver users
- CRUD: /api/buses (with vehicle_type: bus/minibus/car), /api/routes, /api/shifts, /api/users
- **Orders module** (Užsakymai): full CRUD with pickup/delivery time+location, customer rekvizitai (name, company_code, vat_code, address, phone, email), price (admin-only visibility), airport flag, vehicle assignment, status lifecycle
- **Excel import** (/api/orders/import): parses .xlsx, auto-detects header row in each sheet, maps Lithuanian columns (Paėmimo data, Paimti iš, Vežti į, Mokėtojas, Kaina, Papildoma info, Automobilis, Vairuotojas), auto-detects airport orders by keyword (VNO, KUN, RIX, oro uostas)
- Driver actions: /shifts/:id/start, /complete, /occupancy
- Dashboard stats: buses/drivers/routes/shifts + order counts
- Role-based access enforced via FastAPI dependencies; price stripped from non-admin responses
- 6 admin sections (Apžvalga, Užsakymai, Vairuotojai, Autobusai, Maršrutai, Grafikai)
- Dispatcher: KPI hero + live shifts grid + autoparkas status + Užsakymai (be kainos)
- Driver mobile dashboard: today/upcoming/past shifts, large Pradėti / Atlikta buttons
- Real-time polling with flash animation on occupancy updates

## Test Credentials
See /app/memory/test_credentials.md

## Backlog (P1)
- Emergent Google Auth integration (user requested both auth options)
- Calendar/weekly grid view for schedules
- Push notifications when shift assigned
- CSV export of shifts and occupancy reports

## Backlog (P2)
- WebSocket real-time updates instead of polling
- GPS tracking integration
- SMS notifications via Twilio
- Multi-day recurring shift templates
- Mobile native apps (PWA setup)
