# ResQMesh API

FastAPI and PostgreSQL/PostGIS backend shared by the Android app and operations website.

## Run locally

From the project root, run `docker compose up --build -d`. The API is available at
`http://localhost:8000`; interactive API docs are at `http://localhost:8000/docs`.
The Next.js dashboard reads `/dashboard/alerts` and `/dashboard/responders` from
this API. Android emulator requests use `10.0.2.2:8000`, which reaches the same
host port.

Sign-up is email-only. With `RESQMESH_DEMO_MODE=true` the generated email code is
returned in the `/auth/register` response (`demo_otp`) instead of being sent.
Outside demo mode, configure Gmail SMTP: set `SMTP_USER` (the Gmail address) and
`SMTP_PASSWORD` (a Google App Password); host and sender default to Gmail
(`smtp.gmail.com`, port 587, STARTTLS). `SMTP_HOST`, `SMTP_PORT` and `SMTP_FROM`
are optional overrides. An SMS provider (`SMS_PROVIDER`: `textbelt`, `fast2sms`,
or `twilio`) is no longer needed for sign-up. The included credentials and JWT
secret are for local demonstration only; configure strong secrets and HTTPS
before deploying publicly.

## Project flows

- Responder registration and verification: `POST /auth/register` sends one email
  code; `POST /auth/verify` accepts `otp` (email) and an optional `sms_otp` for
  older rows. Login: `POST /auth/login`.
- Unverified-phone recovery: `POST /auth/verify-phone-sms/request` sends the code
  to the user's email, then `POST /auth/verify-phone-sms/confirm` verifies it.
- Responder GPS and availability data: `PUT /responders/location`,
  `PUT /responders/availability`, and `GET /responders/nearby`.
- Emergency request: authenticated `POST /sos`; its record is immediately
  visible to the website through `GET /dashboard/alerts`.
- The dashboard lists every verified responder, including profiles that have
  not granted GPS permission yet. Nearby matching only includes responders with
  a saved location. Push, SMS, and Bluetooth mesh delivery need their separate
  provider/device integrations; this API currently records and matches alerts.
