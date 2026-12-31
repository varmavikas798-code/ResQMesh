import base64
import json
import os
import secrets
import hmac
import smtplib
import time
import threading
import urllib.request
import urllib.parse
from email.message import EmailMessage
from sqlalchemy.exc import IntegrityError
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Header, Request, Query
from fastapi.middleware.cors import CORSMiddleware
from jose import jwt, JWTError
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
import firebase_admin
from firebase_admin import auth as fb_auth, credentials, messaging

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://resqmesh:resqmesh_demo@localhost:5432/resqmesh")
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    if "?" not in DATABASE_URL:
        DATABASE_URL += "?sslmode=require"
SECRET = os.getenv("JWT_SECRET", "")
if len(SECRET) < 32:
    raise RuntimeError("JWT_SECRET must contain at least 32 characters")
DEMO_MODE = os.getenv("RESQMESH_DEMO_MODE", "false").lower() == "true"
def dashboard_access(x_dashboard_key: str | None = Header(default=None)):
    key = os.getenv("DASHBOARD_API_KEY", "")
    if len(key) < 32 or not x_dashboard_key or not hmac.compare_digest(key, x_dashboard_key):
        raise HTTPException(401, "Dashboard access required")

DEFAULT_COUNTRY_CODE = os.getenv("DEFAULT_COUNTRY_CODE", "+91")
EMAIL_OTP_TTL_MINUTES = 10


def normalize_phone(phone: str) -> str:
    raw = "".join(ch for ch in phone if ch.isdigit() or ch == "+")
    if raw.startswith("+"):
        return raw
    digits = raw.lstrip("0")
    country = DEFAULT_COUNTRY_CODE.lstrip("+")
    if country and digits.startswith(country) and len(digits) == len(country) + 10:
        return "+" + digits
    return DEFAULT_COUNTRY_CODE + digits


def phone_variants(phone: str) -> list[str]:
    normalized = normalize_phone(phone)
    digits = normalized.lstrip("+")
    national = digits[-10:] if len(digits) > 10 else digits
    return sorted({phone, normalized, digits, national})


def send_email_code(email: str, code: str):
    # Gmail SMTP works with just SMTP_USER (the Gmail address) and
    # SMTP_PASSWORD (a Google App Password). Host and sender default to Gmail.
    user = os.getenv("SMTP_USER", "")
    password = os.getenv("SMTP_PASSWORD", "")
    host = os.getenv("SMTP_HOST") or ("smtp.gmail.com" if user else "")
    sender = os.getenv("SMTP_FROM") or user
    if not host or not sender:
        raise HTTPException(503, "Email verification is not configured")
    port = int(os.getenv("SMTP_PORT") or "587")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, email, "ResQMesh verification code"
    msg.set_content(
        f"Your ResQMesh verification code is {code}. "
        f"It expires in {EMAIL_OTP_TTL_MINUTES} minutes. Do not share it."
    )
    try:
        smtp = smtplib.SMTP_SSL(host, port, timeout=15) if port == 465 else smtplib.SMTP(host, port, timeout=15)
        with smtp:
            if port != 465:
                smtp.starttls()
            if user:
                smtp.login(user, password)
            smtp.send_message(msg)
    except Exception:
        raise HTTPException(503, "Could not deliver verification email")


def _post_form(url: str, fields: dict[str, str], headers: dict[str, str] | None = None) -> dict:
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(fields).encode(),
        headers=headers or {},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode() or "{}")


def send_sms_code(phone: str, code: str):
    provider = os.getenv("SMS_PROVIDER", "textbelt").strip().lower()
    message = f"ResQMesh verification code: {code}. Valid for {EMAIL_OTP_TTL_MINUTES} minutes. Do not share it."
    try:
        if provider == "textbelt":
            data = _post_form(
                "https://textbelt.com/text",
                {"phone": normalize_phone(phone), "message": message, "key": os.getenv("TEXTBELT_API_KEY", "textbelt")},
            )
            if not data.get("success"):
                raise RuntimeError(str(data.get("error") or "Textbelt rejected the message"))
        elif provider == "fast2sms":
            key = os.getenv("FAST2SMS_API_KEY", "")
            if not key:
                raise RuntimeError("FAST2SMS_API_KEY is not set")
            digits = normalize_phone(phone).lstrip("+")
            country = DEFAULT_COUNTRY_CODE.lstrip("+")
            if country and digits.startswith(country):
                digits = digits[len(country):]
            payload = json.dumps({
                "route": os.getenv("FAST2SMS_ROUTE", "otp"),
                "variables_values": code,
                "numbers": digits,
            }).encode()
            request = urllib.request.Request(
                "https://www.fast2sms.com/dev/bulkV2",
                data=payload,
                headers={"authorization": key, "Content-Type": "application/json", "accept": "*/*"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                data = json.loads(response.read().decode() or "{}")
            if not data.get("return"):
                raise RuntimeError(str(data.get("message") or "Fast2SMS rejected the message"))
        elif provider == "twilio":
            sid = os.getenv("TWILIO_ACCOUNT_SID", "")
            auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
            sender = os.getenv("TWILIO_FROM_NUMBER", "")
            if not sid or not auth_token or not sender:
                raise RuntimeError("Twilio credentials are not set")
            basic = base64.b64encode(f"{sid}:{auth_token}".encode()).decode()
            _post_form(
                f"https://api.twilio.com/2010-04-01/Accounts/{urllib.parse.quote(sid)}/Messages.json",
                {"To": normalize_phone(phone), "From": sender, "Body": message},
                {"Authorization": f"Basic {basic}"},
            )
        else:
            raise RuntimeError(f"Unsupported SMS provider: {provider}")
    except HTTPException:
        raise
    except Exception:
        print(f"SMS delivery failed via {provider}")
        raise HTTPException(503, "Could not deliver verification SMS")


engine = create_engine(DATABASE_URL, pool_pre_ping=True)
Session = sessionmaker(engine)
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Firebase Initialization
try:
    _b64 = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
    if _b64:
        cred = credentials.Certificate(json.loads(base64.b64decode(_b64)))
        firebase_admin.initialize_app(cred)
    elif os.path.exists(os.getenv("FIREBASE_KEY_PATH", "")):
        cred = credentials.Certificate(os.getenv("FIREBASE_KEY_PATH"))
        firebase_admin.initialize_app(cred)
    else:
        print("Firebase not configured (no key found) - push disabled")
except Exception as e:
    print(f"Firebase init failed: {e}")

app = FastAPI(title="ResQMesh API", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","), allow_credentials=False, allow_methods=["GET", "POST", "PUT"], allow_headers=["Authorization", "Content-Type", "X-Dashboard-Key"])

_attempts = {}
_lock = threading.Lock()
@app.middleware("http")
async def limit_auth(request: Request, call_next):
    if request.url.path.startswith("/auth/"):
        key = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with _lock:
            if len(_attempts) > 10000:
                _attempts.clear()
            start, count = _attempts.get(key, (now, 0))
            if now - start >= 60: start, count = now, 0
            if count >= 20:
                return __import__('fastapi').responses.JSONResponse({"detail": "Too many attempts"}, status_code=429)
            _attempts[key] = (start, count + 1)
    return await call_next(request)

class Register(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    phone: str = Field(pattern=r"^\+?\d{4,15}$")
    password: str = Field(min_length=6)
    qualification: Literal["Doctor", "Nurse", "Paramedic", "CPR Volunteer"]

class Verify(BaseModel):
    email: EmailStr
    otp: str = Field(pattern=r"^\d{6}$")
    sms_otp: str | None = Field(default=None, pattern=r"^\d{6}$")

class VerifyPhone(BaseModel):
    id_token: str

class DemoPhoneRequest(BaseModel):
    phone: str = Field(pattern=r"^\+?\d{8,15}$")

class DemoPhoneConfirm(BaseModel):
    otp: str = Field(pattern=r"^\d{6}$")

class Login(BaseModel):
    email: EmailStr
    password: str

class Location(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)

class Availability(BaseModel):
    available: bool

class FcmToken(BaseModel):
    fcm_token: str

class DeleteAccounts(BaseModel):
    emails: list[EmailStr] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)

class SOS(Location):
    message: str = Field(default="Emergency assistance needed", max_length=500)

def initialize_schema():
    with engine.begin() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        c.execute(text("""CREATE TABLE IF NOT EXISTS users (
          id UUID PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
          phone TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, qualification TEXT NOT NULL,
          verified BOOLEAN NOT NULL DEFAULT FALSE, available BOOLEAN NOT NULL DEFAULT TRUE,
          fcm_token TEXT, location GEOGRAPHY(POINT,4326), created_at TIMESTAMPTZ NOT NULL DEFAULT now())"""))
        c.execute(text("""CREATE TABLE IF NOT EXISTS otps (
          email TEXT PRIMARY KEY, code TEXT NOT NULL, sms_code TEXT,
          payload JSONB NOT NULL, expires_at TIMESTAMPTZ NOT NULL,
          sent_at TIMESTAMPTZ NOT NULL DEFAULT now())"""))
        c.execute(text("ALTER TABLE otps ADD COLUMN IF NOT EXISTS sms_code TEXT"))
        c.execute(text("ALTER TABLE otps ADD COLUMN IF NOT EXISTS sent_at TIMESTAMPTZ NOT NULL DEFAULT now()"))
        c.execute(text("""CREATE TABLE IF NOT EXISTS alerts (
          id UUID PRIMARY KEY, user_id UUID REFERENCES users(id), message TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'active', location GEOGRAPHY(POINT,4326) NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT now())"""))
        c.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone_verified BOOLEAN NOT NULL DEFAULT FALSE"))
        c.execute(text("""CREATE TABLE IF NOT EXISTS phone_otps (
          email TEXT PRIMARY KEY, code TEXT NOT NULL, phone TEXT NOT NULL,
          expires_at TIMESTAMPTZ NOT NULL)"""))
        c.execute(text("""CREATE TABLE IF NOT EXISTS phone_otp_codes (
          id BIGSERIAL PRIMARY KEY, email TEXT NOT NULL, code TEXT NOT NULL,
          phone TEXT NOT NULL, expires_at TIMESTAMPTZ NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT now())"""))
        c.execute(text("CREATE INDEX IF NOT EXISTS phone_otp_codes_email_idx ON phone_otp_codes(email)"))
        c.execute(text("CREATE INDEX IF NOT EXISTS users_location_gix ON users USING GIST(location)"))
        c.execute(text("CREATE INDEX IF NOT EXISTS alerts_location_gix ON alerts USING GIST(location)"))

@contextmanager
def db():
    session = Session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

@app.on_event("startup")
def startup():
    initialize_schema()

def current_user(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Sign in required")
    try:
        uid = jwt.decode(authorization[7:], SECRET, algorithms=["HS256"])["sub"]
    except (JWTError, KeyError):
        raise HTTPException(401, "Invalid session")
    with db() as s:
        user = s.execute(text("SELECT id,name,email,phone,phone_verified,qualification,available, ST_Y(location::geometry) lat, ST_X(location::geometry) lon FROM users WHERE id=:id AND verified"), {"id": uid}).mappings().first()
    if not user: raise HTTPException(401, "Account not found")
    return dict(user)

def token(uid):
    return jwt.encode({"sub": str(uid), "exp": datetime.now(timezone.utc)+timedelta(days=7)}, SECRET, algorithm="HS256")

def public_responder(row):
    return {key: value for key, value in dict(row).items() if key != "fcm_token"}

@app.get("/health")
def health():
    with db() as s: s.execute(text("SELECT PostGIS_Full_Version()"))
    return {"ok": True, "database": "PostgreSQL + PostGIS"}

@app.post("/auth/register")
def register(body: Register):
    email = body.email.lower()
    phone = normalize_phone(body.phone)
    phones = phone_variants(body.phone)
    with db() as s:
        if s.execute(
            text("SELECT 1 FROM users WHERE email=:e OR phone = ANY(CAST(:phones AS text[]))"),
            {"e": email, "phones": phones},
        ).first():
            raise HTTPException(409, "Email or phone already registered")
        if s.execute(
            text("SELECT 1 FROM otps WHERE email=:e AND sent_at > now() - interval '30 seconds'"),
            {"e": email},
        ).first():
            raise HTTPException(429, "Please wait before requesting another code")
        code = f"{secrets.randbelow(1000000):06d}"
        # Email-only sign-up: no SMS code is generated or sent. The sms_code
        # column stays for older rows and the optional sms_otp check in verify.
        if not DEMO_MODE:
            send_email_code(email, code)
        payload = body.model_dump(exclude={"email"})
        payload["phone"] = phone
        payload["password"] = pwd.hash(body.password)
        s.execute(text("""INSERT INTO otps(email,code,sms_code,payload,expires_at,sent_at)
          VALUES(:e,:c,NULL,CAST(:p AS JSONB),now()+interval '10 minutes',now())
          ON CONFLICT(email) DO UPDATE SET code=:c,sms_code=NULL,payload=CAST(:p AS JSONB),
          expires_at=now()+interval '10 minutes',sent_at=now()"""),
          {"e": email, "c": code, "p": json.dumps(payload)})
    return {
        "ok": True,
        "message": "Verification code sent to email",
        **({"demo_otp": code} if DEMO_MODE else {}),
    }

@app.post("/auth/verify")
def verify(body: Verify):
    with db() as s:
        row = s.execute(
            text("SELECT code,sms_code,payload FROM otps WHERE email=:e AND expires_at>now()"),
            {"e": body.email.lower()},
        ).mappings().first()
        if not row or row["code"] != body.otp:
            raise HTTPException(400, "Email OTP invalid or expired")
        phone_verified = False
        if body.sms_otp is not None:
            if not row["sms_code"] or row["sms_code"] != body.sms_otp:
                raise HTTPException(400, "Mobile OTP invalid or expired")
            phone_verified = True
        p = row["payload"]
        uid = uuid4()
        try:
            s.execute(
                text("""INSERT INTO users(id,name,email,phone,password_hash,qualification,verified,phone_verified)
                  VALUES(:id,:n,:e,:p,:h,:q,true,:pv)"""),
                {"id": uid, "n": p["name"], "e": body.email.lower(), "p": p["phone"],
                 "h": p["password"], "q": p["qualification"], "pv": phone_verified},
            )
        except IntegrityError:
            raise HTTPException(409, "Email or phone already registered")
        s.execute(text("DELETE FROM otps WHERE email=:e"), {"e": body.email.lower()})
    return {
        "token": token(uid),
        "user": {
            "id": str(uid), "name": p["name"], "email": body.email.lower(),
            "phone": p["phone"], "phone_verified": phone_verified,
            "qualification": p["qualification"],
        },
    }

@app.post("/auth/login")
def login(body: Login):
    with db() as s: row=s.execute(text("SELECT id,password_hash,name,email,phone,phone_verified,qualification FROM users WHERE email=:e AND verified"), {"e":body.email.lower()}).mappings().first()
    if not row or not pwd.verify(body.password,row["password_hash"]): raise HTTPException(401,"Incorrect email or password")
    return {"token":token(row["id"]),"user":{k:row[k] for k in ("id","name","email","phone","phone_verified","qualification")}}

@app.get("/me")
def me(user=Depends(current_user)): return user

def mark_phone_verified(uid: str, phone: str):
    normalized = normalize_phone(phone)
    phones = phone_variants(phone)
    with db() as s:
        if s.execute(
            text("SELECT 1 FROM users WHERE phone = ANY(CAST(:phones AS text[])) AND id<>:id"),
            {"phones": phones, "id": uid},
        ).first():
            raise HTTPException(409, "This phone number belongs to another account")
        s.execute(text("UPDATE users SET phone=:p, phone_verified=true WHERE id=:id"), {"p": normalized, "id": uid})
    return {"ok": True, "phone": normalized, "phone_verified": True}

@app.post("/auth/verify-phone")
def verify_phone(body: VerifyPhone, user=Depends(current_user)):
    try:
        decoded = fb_auth.verify_id_token(body.id_token)
    except Exception:
        raise HTTPException(400, "Phone verification code is invalid or expired")
    phone = decoded.get("phone_number", "")
    if not phone.startswith("+") or len(phone) < 8:
        raise HTTPException(400, "Verification token has no phone number")
    return mark_phone_verified(user["id"], phone)

@app.post("/auth/verify-phone-demo/request")
def demo_phone_request(body: DemoPhoneRequest, user=Depends(current_user)):
    if not DEMO_MODE:
        raise HTTPException(404, "Not found")
    code = f"{secrets.randbelow(1000000):06d}"
    phone = normalize_phone(body.phone)
    store_phone_otp(user["email"], code, phone)
    return {"ok": True, "demo_otp": code}

def store_phone_otp(email: str, code: str, phone: str):
    with db() as s:
        s.execute(text("DELETE FROM phone_otp_codes WHERE expires_at<=now()"))
        s.execute(text("""INSERT INTO phone_otp_codes(email,code,phone,expires_at)
          VALUES(:e,:c,:p,now()+interval '10 minutes')"""), {"e":email,"c":code,"p":phone})

def confirm_phone_otp(uid: str, email: str, otp: str):
    with db() as s:
        rows = s.execute(text("""SELECT code,phone FROM phone_otp_codes
          WHERE email=:e AND expires_at>now() ORDER BY id DESC LIMIT 3"""), {"e":email}).mappings().all()
        match = next((row for row in rows if row["code"] == otp), None)
        if match is None:
            raise HTTPException(400, "OTP invalid or expired")
        phone = match["phone"]
        s.execute(text("DELETE FROM phone_otp_codes WHERE email=:e"), {"e":email})
    return mark_phone_verified(uid, phone)

@app.post("/auth/verify-phone-demo/confirm")
def demo_phone_confirm(body: DemoPhoneConfirm, user=Depends(current_user)):
    if not DEMO_MODE:
        raise HTTPException(404, "Not found")
    return confirm_phone_otp(user["id"], user["email"], body.otp)

@app.post("/auth/verify-phone-sms/request")
def sms_phone_request(body: DemoPhoneRequest, user=Depends(current_user)):
    phone = normalize_phone(body.phone)
    with db() as s:
        if s.execute(
            text("SELECT 1 FROM phone_otp_codes WHERE email=:e AND created_at > now() - interval '30 seconds'"),
            {"e": user["email"]},
        ).first():
            raise HTTPException(429, "Please wait before requesting another code")
    code = f"{secrets.randbelow(1000000):06d}"
    # Email-only flow: send the phone verification code to the user's email.
    if not DEMO_MODE:
        send_email_code(user["email"], code)
    store_phone_otp(user["email"], code, phone)
    return {
        "ok": True,
        "message": "Verification code sent to email",
        **({"otp": code, "demo_otp": code} if DEMO_MODE else {}),
    }

@app.post("/auth/verify-phone-sms/confirm")
def sms_phone_confirm(body: DemoPhoneConfirm, user=Depends(current_user)):
    return confirm_phone_otp(user["id"], user["email"], body.otp)

@app.put("/responders/location")
def set_location(body: Location, user=Depends(current_user)):
    with db() as s: s.execute(text("UPDATE users SET location=ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography WHERE id=:id"), {"lon":body.longitude,"lat":body.latitude,"id":user["id"]})
    return {"ok":True}

@app.put("/responders/availability")
def set_availability(body: Availability, user=Depends(current_user)):
    with db() as s:
        s.execute(text("UPDATE users SET available=:available WHERE id=:id"), {"available":body.available,"id":user["id"]})
    return {"ok":True,"available":body.available}

@app.put("/fcm/token")
def update_fcm_token(body: FcmToken | None = None, legacy: str | None = Header(default=None, alias="token"), user=Depends(current_user)):
    # The Android app posts the device token in the JSON body; some older
    # integrations used a raw header. Accept both so token sync never fails.
    token = (body.fcm_token if body else None) or legacy
    if not token: raise HTTPException(400, "Token missing")
    with db() as s:
        s.execute(text("UPDATE users SET fcm_token=:t WHERE id=:id"), {"t": token, "id": user["id"]})
    return {"ok": True}

@app.post("/fcm/unregister")
def unregister_fcm(user=Depends(current_user)):
    with db() as s:
        s.execute(text("UPDATE users SET fcm_token=NULL WHERE id=:id"), {"id": user["id"]})
    return {"ok": True}

@app.get("/responders/nearby")
def nearby(lat: float=Query(ge=-90, le=90), lon: float=Query(ge=-180, le=180), radius_m: int=Query(default=3000, ge=1, le=10000), user=Depends(current_user)):
    with db() as s:
        rows=s.execute(text("""SELECT id,name,qualification,CASE WHEN phone_verified THEN phone ELSE '' END AS phone,ST_Y(location::geometry) latitude,ST_X(location::geometry) longitude,
          round((ST_Distance(location,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography)/1000)::numeric,2) distance_km
          FROM users WHERE verified AND phone_verified AND available AND location IS NOT NULL AND id<>:uid
          AND ST_DWithin(location,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography,:radius) ORDER BY location <-> ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography"""), {"lon":lon,"lat":lat,"radius":min(radius_m,10000),"uid":user["id"]}).mappings().all()
    return [dict(x) for x in rows]

def send_push_notification(token: str, title: str, body: str, extra: dict | None = None) -> str:
    try:
        # Data-only message: the Android app's ResQFirebaseMessagingService
        # receives it in ALL app states and renders the full-screen alarm.
        data = {"title": title, "body": body, "type": "sos"}
        if extra:
            data.update({k: str(v) for k, v in extra.items()})
        message = messaging.Message(
            data=data,
            token=token,
            android=messaging.AndroidConfig(priority='high')
        )
        messaging.send(message)
        return "sent"
    except Exception as e:
        print(f"Push delivery failed: {type(e).__name__}")
        return "failed"

@app.post("/sos")
def create_sos(body: SOS, user=Depends(current_user)):
    if not user["phone_verified"]:
        raise HTTPException(403, "Verify your phone before sending an online SOS")
    aid=uuid4()
    with db() as s:
        s.execute(text("INSERT INTO alerts(id,user_id,message,location) VALUES(:id,:uid,:m,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography)"), {"id":aid,"uid":user["id"],"m":body.message,"lon":body.longitude,"lat":body.latitude})
        responders=s.execute(text("""SELECT id,name,qualification,CASE WHEN phone_verified THEN phone ELSE '' END AS phone,fcm_token,ST_Y(location::geometry) latitude,ST_X(location::geometry) longitude,
          round((ST_Distance(location,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography)/1000)::numeric,2) distance_km
          FROM users WHERE verified AND phone_verified AND available AND location IS NOT NULL AND id<>:uid
          AND ST_DWithin(location,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography,3000) ORDER BY location <-> ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography"""), {"uid":user["id"],"lon":body.longitude,"lat":body.latitude}).mappings().all()
    
    # Trigger Instant Push Notifications to all nearby responders
    push_results = {}
    for r in responders:
        if r.get("fcm_token"):
            push_results[str(r["id"])] = send_push_notification(
                r["fcm_token"],
                "🚨 EMERGENCY SOS!",
                f"{user['name']} needs urgent help {r['distance_km']} km away!",
                extra={
                    "emergency_lat": body.latitude,
                    "emergency_lon": body.longitude,
                    "requester": user["name"],
                    "distance_km": r["distance_km"],
                    "sos_id": str(aid),
                }
            )

    safe = [public_responder(r) for r in responders]
    return {"id":str(aid),"status":"active","created_at":datetime.now(timezone.utc).isoformat(),"responders_notified":sum(v == "sent" for v in push_results.values()),"responders":safe,"push_results":push_results,"delivery":"Push requests submitted; device receipt unconfirmed"}

@app.get("/dashboard/alerts")
def dashboard_alerts(limit: int=Query(default=100, ge=1, le=500), access=Depends(dashboard_access)):
    with db() as s: rows=s.execute(text("""SELECT a.id,a.message,a.status,a.created_at,u.name reporter,
      ST_Y(a.location::geometry) latitude,ST_X(a.location::geometry) longitude,
      (SELECT count(*) FROM users r WHERE r.verified AND r.available AND r.location IS NOT NULL AND r.id<>a.user_id AND ST_DWithin(r.location,a.location,3000)) responder_count
      FROM alerts a JOIN users u ON u.id=a.user_id ORDER BY a.created_at DESC LIMIT :n"""), {"n":min(limit,500)}).mappings().all()
    return [dict(x) for x in rows]

@app.post("/admin/delete-accounts")
def admin_delete_accounts(body: DeleteAccounts, user=Depends(current_user)):
    allowed = {
        e.strip().lower()
        for e in os.getenv("ADMIN_EMAILS", "").split(",")
        if e.strip()
    }
    if user["email"].lower() not in allowed:
        raise HTTPException(403, "Admin access required")
    emails = sorted({str(e).lower() for e in body.emails})
    phones = sorted({p.strip() for p in body.phones if p.strip()})
    if not emails and not phones:
        raise HTTPException(400, "Provide emails or phones")
    with db() as s:
        s.execute(text("""DELETE FROM alerts WHERE user_id IN (
          SELECT id FROM users WHERE email = ANY(CAST(:e AS text[])) OR phone = ANY(CAST(:p AS text[])))"""),
          {"e": emails, "p": phones})
        deleted = s.execute(text("""DELETE FROM users
          WHERE email = ANY(CAST(:e AS text[])) OR phone = ANY(CAST(:p AS text[]))"""),
          {"e": emails, "p": phones}).rowcount
        s.execute(text("DELETE FROM otps WHERE email = ANY(CAST(:e AS text[]))"), {"e": emails})
        s.execute(text("DELETE FROM phone_otp_codes WHERE email = ANY(CAST(:e AS text[]))"), {"e": emails})
        s.execute(text("DELETE FROM phone_otps WHERE email = ANY(CAST(:e AS text[]))"), {"e": emails})
    return {"ok": True, "deleted": deleted, "emails": emails, "phones": phones}

@app.get("/dashboard/responders")
def dashboard_responders(access=Depends(dashboard_access)):
    # Show every verified responder profile in the operations dashboard. Location
    # is optional: a newly registered responder should still appear before GPS is
    # granted, while nearby matching continues to require a real saved location.
    with db() as s: rows=s.execute(text("""SELECT id,name,email,phone,qualification,available,
      (fcm_token IS NOT NULL AND fcm_token <> '') push_ready,
      ST_Y(location::geometry) latitude,ST_X(location::geometry) longitude
      FROM users WHERE verified ORDER BY created_at DESC""")).mappings().all()
    return [dict(x) for x in rows]
