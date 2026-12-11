# RailSeat – Users and Passwords (local dev)

Database snapshot: 2026-12-11 — 1,007 users in total.

> These are demo credentials for the local development database only. Do not reuse them in production.

## Demo users (created by `seed_demo`)

| Email | Role | Password |
|---|---|---|
| admin@rail.test | ADMIN | `Admin@123` |
| ops@rail.test | OPS | `Ops@12345` |
| clerk@rail.test | CLERK | `Clerk@123` |
| p1@rail.test | PASSENGER | `Pass@123` |
| p2@rail.test | PASSENGER | `Pass@123` |
| p3@rail.test | PASSENGER | `Pass@123` |

Source: `backend/apps/core/management/commands/seed_demo.py`

## Load-test users (created by `seed_load_users`)

| Email | Role | Password |
|---|---|---|
| load0001@load.test … load1000@load.test (1,000 users) | PASSENGER | `Load@12345` |

`Load@12345` is the default password. It differs only if the users were seeded with `--password`.

Source: `backend/apps/core/management/commands/seed_load_users.py`

## Self-registered users

| Email | Role | Password |
|---|---|---|
| praneetpatilji@gmail.com | PASSENGER | Unknown (stored only as a hash) |

To reset a password:

```powershell
cd D:\railway\backend; ..\venv\Scripts\python.exe manage.py changepassword <email>
```
