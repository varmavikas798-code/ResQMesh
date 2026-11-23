import json
import os
import random
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Header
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
SECRET = os.getenv("JWT_SECRET", "replace-this-demo-secret-before-deployment")
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
Session = sessionmaker(engine)
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

import base64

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
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

class Register(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    phone: str = Field(pattern=r"^\d{4,10}$")
    password: str = Field(min_length=6)
    qualification: Literal["Doctor", "Nurse", "Paramedic", "CPR Volunteer"]

class Verify(BaseModel):
    email: EmailStr
    otp: str = Field(pattern=r"^\d{6}$")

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

@contextmanager
def db():
    with engine.begin() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        c.execute(text("""CREATE TABLE IF NOT EXISTS users (
          id UUID PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
          phone TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, qualification TEXT NOT NULL,
          verified BOOLEAN NOT NULL DEFAULT FALSE, available BOOLEAN NOT NULL DEFAULT TRUE,
          fcm_token TEXT, location GEOGRAPHY(POINT,4326), created_at TIMESTAMPTZ NOT NULL DEFAULT now())"""))
        c.execute(text("""CREATE TABLE IF NOT EXISTS otps (
          email TEXT PRIMARY KEY, code TEXT NOT NULL, payload JSONB NOT NULL,
          expires_at TIMESTAMPTZ NOT NULL)"""))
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
    with db():
        pass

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

@app.get("/health")
def health():
    with db() as s: s.execute(text("SELECT PostGIS_Full_Version()"))
    return {"ok": True, "database": "PostgreSQL + PostGIS"}

@app.post("/auth/register")
def register(body: Register):
    email = body.email.lower()
    with db() as s:
        if s.execute(text("SELECT 1 FROM users WHERE email=:e OR phone=:p"), {"e": email, "p": body.phone}).first(): raise HTTPException(409, "Email or phone already registered")
        code = os.getenv("DEMO_OTP") or f"{random.randint(0,999999):06d}"
        payload = body.model_dump(exclude={"email"}); payload["password"] = pwd.hash(body.password)
        s.execute(text("INSERT INTO otps(email,code,payload,expires_at) VALUES(:e,:c,CAST(:p AS JSONB),now()+interval '10 minutes') ON CONFLICT(email) DO UPDATE SET code=:c,payload=CAST(:p AS JSONB),expires_at=now()+interval '10 minutes'"), {"e": email,"c": code,"p": json.dumps(payload)})
    return {"ok": True, "message": "Demo OTP issued", "demo_otp": code}

@app.post("/auth/verify")
def verify(body: Verify):
    with db() as s:
        row=s.execute(text("SELECT code,payload FROM otps WHERE email=:e AND expires_at>now()"), {"e":body.email.lower()}).mappings().first()
        if not row or row["code"] != body.otp: raise HTTPException(400,"OTP invalid or expired")
        p=row["payload"]; uid=uuid4()
        s.execute(text("INSERT INTO users(id,name,email,phone,password_hash,qualification,verified) VALUES(:id,:n,:e,:p,:h,:q,true)"), {"id":uid,"n":p["name"],"e":body.email.lower(),"p":p["phone"],"h":p["password"],"q":p["qualification"]})
        s.execute(text("DELETE FROM otps WHERE email=:e"), {"e":body.email.lower()})
    return {"token":token(uid),"user":{"id":str(uid),"name":p["name"],"email":body.email.lower(),"phone":p["phone"],"phone_verified":False,"qualification":p["qualification"]}}

@app.post("/auth/login")
def login(body: Login):
    with db() as s: row=s.execute(text("SELECT id,password_hash,name,email,phone,phone_verified,qualification FROM users WHERE email=:e AND verified"), {"e":body.email.lower()}).mappings().first()
    if not row or not pwd.verify(body.password,row["password_hash"]): raise HTTPException(401,"Incorrect email or password")
    return {"token":token(row["id"]),"user":{k:row[k] for k in ("id","name","email","phone","phone_verified","qualification")}}

@app.get("/me")
def me(user=Depends(current_user)): return user

def mark_phone_verified(uid: str, phone: str):
    with db() as s:
        if s.execute(text("SELECT 1 FROM users WHERE phone=:p AND id<>:id"), {"p":phone,"id":uid}).first():
            raise HTTPException(409, "This phone number belongs to another account")
        s.execute(text("UPDATE users SET phone=:p, phone_verified=true WHERE id=:id"), {"p":phone,"id":uid})
    return {"ok": True, "phone": phone, "phone_verified": True}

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
    if os.getenv("DEMO_PHONE_VERIFY", "true").lower() not in ("1", "true", "yes"):
        raise HTTPException(404, "Not found")
    code = f"{random.randint(0,999999):06d}"
    phone = body.phone if body.phone.startswith("+") else "+" + body.phone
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
    if os.getenv("DEMO_PHONE_VERIFY", "true").lower() not in ("1", "true", "yes"):
        raise HTTPException(404, "Not found")
    return confirm_phone_otp(user["id"], user["email"], body.otp)

@app.post("/auth/verify-phone-sms/request")
def sms_phone_request(body: DemoPhoneRequest, user=Depends(current_user)):
    if os.getenv("SELF_SMS_VERIFY", "true").lower() not in ("1", "true", "yes"):
        raise HTTPException(404, "Not found")
    code = f"{random.randint(0,999999):06d}"
    phone = body.phone if body.phone.startswith("+") else "+" + body.phone
    store_phone_otp(user["email"], code, phone)
    return {"ok": True, "otp": code}

@app.post("/auth/verify-phone-sms/confirm")
def sms_phone_confirm(body: DemoPhoneConfirm, user=Depends(current_user)):
    if os.getenv("SELF_SMS_VERIFY", "true").lower() not in ("1", "true", "yes"):
        raise HTTPException(404, "Not found")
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

@app.get("/responders/nearby")
def nearby(lat: float, lon: float, radius_m: int=3000, user=Depends(current_user)):
    with db() as s:
        rows=s.execute(text("""SELECT id,name,qualification,CASE WHEN phone_verified THEN phone ELSE '' END AS phone,ST_Y(location::geometry) latitude,ST_X(location::geometry) longitude,
          round((ST_Distance(location,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography)/1000)::numeric,2) distance_km
          FROM users WHERE verified AND available AND location IS NOT NULL AND id<>:uid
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
        print(f"Failed to send push to {str(token)[:12]}...: {e}")
        return f"failed: {e}"

@app.post("/sos")
def create_sos(body: SOS, user=Depends(current_user)):
    aid=uuid4()
    with db() as s:
        s.execute(text("INSERT INTO alerts(id,user_id,message,location) VALUES(:id,:uid,:m,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography)"), {"id":aid,"uid":user["id"],"m":body.message,"lon":body.longitude,"lat":body.latitude})
        responders=s.execute(text("""SELECT id,name,qualification,CASE WHEN phone_verified THEN phone ELSE '' END AS phone,fcm_token,ST_Y(location::geometry) latitude,ST_X(location::geometry) longitude,
          round((ST_Distance(location,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography)/1000)::numeric,2) distance_km
          FROM users WHERE verified AND available AND location IS NOT NULL AND id<>:uid
          AND ST_DWithin(location,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography,3000) ORDER BY location <-> ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography"""), {"uid":user["id"],"lon":body.longitude,"lat":body.latitude}).mappings().all()
    
    # Trigger Instant Push Notifications to all nearby responders
    push_results = {}
    for r in responders:
        if r.get("fcm_token"):
            push_results[str(r.get("name", r["id"]))] = send_push_notification(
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

    return {"id":str(aid),"status":"active","created_at":datetime.now(timezone.utc).isoformat(),"responders_notified":len(responders),"responders":[dict(x) for x in responders],"push_results":push_results,"delivery":"Push notifications via Firebase"}

@app.get("/dashboard/alerts")
def dashboard_alerts(limit: int=100):
    with db() as s: rows=s.execute(text("""SELECT a.id,a.message,a.status,a.created_at,u.name reporter,
      ST_Y(a.location::geometry) latitude,ST_X(a.location::geometry) longitude,
      (SELECT count(*) FROM users r WHERE r.verified AND r.available AND r.location IS NOT NULL AND r.id<>a.user_id AND ST_DWithin(r.location,a.location,3000)) responder_count
      FROM alerts a JOIN users u ON u.id=a.user_id ORDER BY a.created_at DESC LIMIT :n"""), {"n":min(limit,500)}).mappings().all()
    return [dict(x) for x in rows]

@app.post("/admin/delete-accounts")
def admin_delete_accounts(body: DeleteAccounts, user=Depends(current_user)):
    allowed = {
        e.strip().lower()
        for e in os.getenv("ADMIN_EMAILS", "smsverify@resqmesh-demo.org").split(",")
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
def dashboard_responders():
    # Show every verified responder profile in the operations dashboard. Location
    # is optional: a newly registered responder should still appear before GPS is
    # granted, while nearby matching continues to require a real saved location.
    with db() as s: rows=s.execute(text("""SELECT id,name,email,phone,qualification,available,
      (fcm_token IS NOT NULL AND fcm_token <> '') push_ready,
      ST_Y(location::geometry) latitude,ST_X(location::geometry) longitude
      FROM users WHERE verified ORDER BY created_at DESC""")).mappings().all()
    return [dict(x) for x in rows]
