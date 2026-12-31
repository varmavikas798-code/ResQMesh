# Secure demo setup

Configure these server environment variables before deploying:

- `JWT_SECRET`: a random secret of at least 32 characters. Changing it invalidates existing sessions.
- `DASHBOARD_API_KEY`: a separate random secret of at least 32 characters, identical on FastAPI and Next.js.
- `DASHBOARD_PASSWORD`: a unique password of at least 16 characters on Next.js. Sign in as `admin` over HTTPS.
- `SMTP_HOST`, `SMTP_PORT` (default 587; use 465 for implicit TLS), `SMTP_FROM`, `SMTP_USER`, `SMTP_PASSWORD`: TLS SMTP for email OTP. Gmail with an App Password works for free.
- `SMS_PROVIDER` (`textbelt` default): `textbelt` uses the free public key `textbelt` (1 SMS/day) or `TEXTBELT_API_KEY`; `fast2sms` uses `FAST2SMS_API_KEY` (+ optional `FAST2SMS_ROUTE`, default `otp`); `twilio` uses `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`. Set `DEFAULT_COUNTRY_CODE` (default `+91`) for local numbers.
- `FIREBASE_KEY_PATH` or `FIREBASE_SERVICE_ACCOUNT_JSON`: Firebase Admin credentials for push notifications. Firebase Phone Auth is optional now that mobile OTP is sent by the backend.
- `RESQMESH_API_URL`: backend HTTPS URL on Next.js.

Keep secrets in hosting environment settings. `RESQMESH_DEMO_MODE=true` exposes demo codes; use only on an isolated development instance. Existing accounts marked verified before this change were not necessarily verified by a real provider. Review or reverify them before enabling real dispatch.

## Registration with email-only OTP (free)

1. Registration sends one email OTP through Gmail SMTP. No SMS code is generated or sent, and the app OTP screen asks only for the email code. The account is created with `phone_verified=false`; the phone number stays unverified until the phone verify step.
2. Gmail SMTP setup: turn on 2-Step Verification on the Google account, create a Google App Password, then set `SMTP_USER` (the Gmail address) and `SMTP_PASSWORD` (the 16-character App Password). Host and sender default to Gmail (`smtp.gmail.com`, port 587, STARTTLS). `SMTP_HOST`, `SMTP_PORT` and `SMTP_FROM` are optional overrides. Gmail allows about 500 emails per day.
3. Make sure the server can reach the internet on port 587. If port 587 is blocked, set `SMTP_PORT=465` for implicit TLS.
4. Set `RESQMESH_DEMO_MODE=false` on the server. In demo mode (`true`), the code is returned in the register response (`demo_otp`) and shown on the app screen instead of being sent.
5. The phone verify step after sign-up also sends its code to the user's email (same Gmail SMTP), so no SMS provider is needed at all. `SMS_PROVIDER` is still used only for legacy SMS code paths.
6. Optional Firebase push: set `FIREBASE_SERVICE_ACCOUNT_JSON` (base64 service account JSON) or `FIREBASE_KEY_PATH`.
7. Rebuild the Android app and register with a real email to confirm delivery.

The dashboard uses HTTP Basic authentication over HTTPS. Configure the same API key on both services before deploying them together. Free hosting can sleep; do not rely on this prototype for emergency dispatch.

Legacy BLE dispatch is disabled in `SosMesh.kt`: advertisements lack cryptographic authentication and unique event IDs. Implement provisioning, authenticated event IDs and replay protection before enabling it. Validate the replacement on physical devices.
