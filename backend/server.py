from dotenv import load_dotenv
from pathlib import Path
ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request, Response, UploadFile, File
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import io
import re
import logging
import bcrypt
import jwt
import uuid
from openpyxl import load_workbook
from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional, Literal
from datetime import datetime, timezone, timedelta, date as date_cls, time as time_cls

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

JWT_ALGORITHM = "HS256"

def get_jwt_secret() -> str:
    return os.environ["JWT_SECRET"]


# ---- Models ----
Role = Literal["admin", "dispatcher", "driver"]
ShiftStatus = Literal["scheduled", "in_progress", "completed", "cancelled"]
BusStatus = Literal["active", "maintenance", "idle"]
VehicleType = Literal["bus", "minibus", "car"]
OrderStatus = Literal["new", "confirmed", "in_progress", "completed", "cancelled"]


class UserPublic(BaseModel):
    id: str
    email: str
    name: str
    role: Role
    phone: Optional[str] = None


class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: Role = "driver"
    phone: Optional[str] = None


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class Bus(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    plate_number: str
    model: str
    capacity: int
    vehicle_type: VehicleType = "bus"
    status: BusStatus = "idle"
    notes: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class BusIn(BaseModel):
    plate_number: str
    model: str
    capacity: int
    vehicle_type: VehicleType = "bus"
    status: BusStatus = "idle"
    notes: Optional[str] = None


class RouteStop(BaseModel):
    name: str
    time: str  # HH:MM


class Route(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    code: str
    stops: List[RouteStop] = []
    duration_min: int = 0
    notes: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class RouteIn(BaseModel):
    name: str
    code: str
    stops: List[RouteStop] = []
    duration_min: int = 0
    notes: Optional[str] = None


class Shift(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    driver_id: str
    driver_name: str
    bus_id: Optional[str] = None
    bus_plate: Optional[str] = None
    route_id: Optional[str] = None
    route_name: Optional[str] = None
    date: str  # YYYY-MM-DD
    start_time: str  # HH:MM
    end_time: str
    status: ShiftStatus = "scheduled"
    passengers: int = 0
    notes: Optional[str] = None
    completed_at: Optional[str] = None
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class ShiftIn(BaseModel):
    driver_id: str
    bus_id: Optional[str] = None
    route_id: Optional[str] = None
    date: str
    start_time: str
    end_time: str
    notes: Optional[str] = None


class ShiftUpdate(BaseModel):
    bus_id: Optional[str] = None
    route_id: Optional[str] = None
    date: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    status: Optional[ShiftStatus] = None
    notes: Optional[str] = None


class OccupancyUpdate(BaseModel):
    passengers: int


# ---- Order Models ----
class CustomerInfo(BaseModel):
    name: str = ""
    company_code: Optional[str] = None
    vat_code: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None


class Order(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    order_number: Optional[str] = None
    pickup_date: str  # YYYY-MM-DD
    pickup_time: Optional[str] = None  # HH:MM
    delivery_time: Optional[str] = None
    pickup_location: str
    delivery_location: str
    customer: CustomerInfo = Field(default_factory=CustomerInfo)
    is_airport: bool = False
    vehicle_type: Optional[VehicleType] = None
    seats: Optional[int] = None
    bus_id: Optional[str] = None
    bus_plate: Optional[str] = None
    driver_id: Optional[str] = None
    driver_name: Optional[str] = None
    shift_id: Optional[str] = None
    price: Optional[float] = None  # admin only on read
    status: OrderStatus = "new"
    notes: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class OrderIn(BaseModel):
    order_number: Optional[str] = None
    pickup_date: str
    pickup_time: Optional[str] = None
    delivery_time: Optional[str] = None
    pickup_location: str
    delivery_location: str
    customer: CustomerInfo = Field(default_factory=CustomerInfo)
    is_airport: bool = False
    vehicle_type: Optional[VehicleType] = None
    seats: Optional[int] = None
    bus_id: Optional[str] = None
    driver_id: Optional[str] = None
    shift_id: Optional[str] = None
    price: Optional[float] = None
    status: OrderStatus = "new"
    notes: Optional[str] = None


class OrderUpdate(BaseModel):
    order_number: Optional[str] = None
    pickup_date: Optional[str] = None
    pickup_time: Optional[str] = None
    delivery_time: Optional[str] = None
    pickup_location: Optional[str] = None
    delivery_location: Optional[str] = None
    customer: Optional[CustomerInfo] = None
    is_airport: Optional[bool] = None
    vehicle_type: Optional[VehicleType] = None
    seats: Optional[int] = None
    bus_id: Optional[str] = None
    driver_id: Optional[str] = None
    shift_id: Optional[str] = None
    price: Optional[float] = None
    status: Optional[OrderStatus] = None
    notes: Optional[str] = None


# ---- Auth helpers ----
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


def create_access_token(user_id: str, email: str, role: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
        "type": "access",
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


async def get_current_user(request: Request) -> dict:
    token = request.cookies.get("access_token")
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Neprisijungta")
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
        user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
        if not user:
            raise HTTPException(status_code=401, detail="Vartotojas nerastas")
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Sesija pasibaigė")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Netinkamas žetonas")


def require_roles(*roles):
    async def checker(user: dict = Depends(get_current_user)):
        if user["role"] not in roles:
            raise HTTPException(status_code=403, detail="Neturite teisių")
        return user
    return checker


# ---- App ----
app = FastAPI()
api_router = APIRouter(prefix="/api")


def set_auth_cookie(response: Response, token: str):
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7 * 24 * 3600,
        path="/",
    )


@api_router.get("/")
async def root():
    return {"message": "Autobusai API"}


# ---- Auth ----
@api_router.post("/auth/register")
async def register(data: RegisterIn, response: Response):
    email = data.email.lower()
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=400, detail="Toks el. paštas jau egzistuoja")
    user = {
        "id": str(uuid.uuid4()),
        "email": email,
        "name": data.name,
        "role": data.role,
        "phone": data.phone,
        "password_hash": hash_password(data.password),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.users.insert_one(user)
    token = create_access_token(user["id"], user["email"], user["role"])
    set_auth_cookie(response, token)
    return {
        "id": user["id"], "email": user["email"], "name": user["name"],
        "role": user["role"], "phone": user.get("phone"), "token": token,
    }


@api_router.post("/auth/login")
async def login(data: LoginIn, response: Response):
    email = data.email.lower()
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(data.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Neteisingas el. paštas arba slaptažodis")
    token = create_access_token(user["id"], user["email"], user["role"])
    set_auth_cookie(response, token)
    return {
        "id": user["id"], "email": user["email"], "name": user["name"],
        "role": user["role"], "phone": user.get("phone"), "token": token,
    }


@api_router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie("access_token", path="/")
    return {"ok": True}


@api_router.get("/auth/me")
async def me(user: dict = Depends(get_current_user)):
    return user


# ---- Users ----
@api_router.get("/users")
async def list_users(user: dict = Depends(require_roles("admin", "dispatcher"))):
    users = await db.users.find({}, {"_id": 0, "password_hash": 0}).to_list(1000)
    return users


@api_router.get("/users/drivers")
async def list_drivers(user: dict = Depends(require_roles("admin", "dispatcher"))):
    drivers = await db.users.find({"role": "driver"}, {"_id": 0, "password_hash": 0}).to_list(1000)
    return drivers


@api_router.delete("/users/{user_id}")
async def delete_user(user_id: str, user: dict = Depends(require_roles("admin"))):
    await db.users.delete_one({"id": user_id})
    return {"ok": True}


# ---- Buses ----
@api_router.get("/buses", response_model=List[Bus])
async def list_buses(user: dict = Depends(get_current_user)):
    items = await db.buses.find({}, {"_id": 0}).to_list(1000)
    return items


@api_router.post("/buses", response_model=Bus)
async def create_bus(data: BusIn, user: dict = Depends(require_roles("admin", "dispatcher"))):
    bus = Bus(**data.model_dump())
    await db.buses.insert_one(bus.model_dump())
    return bus


@api_router.put("/buses/{bus_id}", response_model=Bus)
async def update_bus(bus_id: str, data: BusIn, user: dict = Depends(require_roles("admin", "dispatcher"))):
    existing = await db.buses.find_one({"id": bus_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Autobusas nerastas")
    update = data.model_dump()
    await db.buses.update_one({"id": bus_id}, {"$set": update})
    existing.update(update)
    return existing


@api_router.delete("/buses/{bus_id}")
async def delete_bus(bus_id: str, user: dict = Depends(require_roles("admin"))):
    await db.buses.delete_one({"id": bus_id})
    return {"ok": True}


# ---- Routes ----
@api_router.get("/routes", response_model=List[Route])
async def list_routes(user: dict = Depends(get_current_user)):
    items = await db.routes.find({}, {"_id": 0}).to_list(1000)
    return items


@api_router.post("/routes", response_model=Route)
async def create_route(data: RouteIn, user: dict = Depends(require_roles("admin", "dispatcher"))):
    r = Route(**data.model_dump())
    await db.routes.insert_one(r.model_dump())
    return r


@api_router.put("/routes/{route_id}", response_model=Route)
async def update_route(route_id: str, data: RouteIn, user: dict = Depends(require_roles("admin", "dispatcher"))):
    existing = await db.routes.find_one({"id": route_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Maršrutas nerastas")
    update = data.model_dump()
    await db.routes.update_one({"id": route_id}, {"$set": update})
    existing.update(update)
    return existing


@api_router.delete("/routes/{route_id}")
async def delete_route(route_id: str, user: dict = Depends(require_roles("admin"))):
    await db.routes.delete_one({"id": route_id})
    return {"ok": True}


# ---- Shifts ----
async def _enrich_shift(shift_dict: dict) -> dict:
    return shift_dict


@api_router.get("/shifts", response_model=List[Shift])
async def list_shifts(date: Optional[str] = None, user: dict = Depends(get_current_user)):
    q = {}
    if date:
        q["date"] = date
    items = await db.shifts.find(q, {"_id": 0}).sort("date", 1).to_list(2000)
    return items


@api_router.get("/shifts/my", response_model=List[Shift])
async def my_shifts(user: dict = Depends(get_current_user)):
    items = await db.shifts.find({"driver_id": user["id"]}, {"_id": 0}).sort("date", 1).to_list(1000)
    return items


@api_router.post("/shifts", response_model=Shift)
async def create_shift(data: ShiftIn, user: dict = Depends(require_roles("admin", "dispatcher"))):
    driver = await db.users.find_one({"id": data.driver_id}, {"_id": 0})
    if not driver:
        raise HTTPException(status_code=404, detail="Vairuotojas nerastas")
    bus = None
    if data.bus_id:
        bus = await db.buses.find_one({"id": data.bus_id}, {"_id": 0})
    route = None
    if data.route_id:
        route = await db.routes.find_one({"id": data.route_id}, {"_id": 0})
    shift = Shift(
        driver_id=driver["id"],
        driver_name=driver["name"],
        bus_id=bus["id"] if bus else None,
        bus_plate=bus["plate_number"] if bus else None,
        route_id=route["id"] if route else None,
        route_name=route["name"] if route else None,
        date=data.date,
        start_time=data.start_time,
        end_time=data.end_time,
        notes=data.notes,
    )
    await db.shifts.insert_one(shift.model_dump())
    return shift


@api_router.put("/shifts/{shift_id}", response_model=Shift)
async def update_shift(shift_id: str, data: ShiftUpdate, user: dict = Depends(require_roles("admin", "dispatcher"))):
    existing = await db.shifts.find_one({"id": shift_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Pamaina nerasta")
    update = {k: v for k, v in data.model_dump().items() if v is not None}
    if "bus_id" in update:
        bus = await db.buses.find_one({"id": update["bus_id"]}, {"_id": 0})
        update["bus_plate"] = bus["plate_number"] if bus else None
    if "route_id" in update:
        route = await db.routes.find_one({"id": update["route_id"]}, {"_id": 0})
        update["route_name"] = route["name"] if route else None
    update["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.shifts.update_one({"id": shift_id}, {"$set": update})
    existing.update(update)
    return existing


@api_router.post("/shifts/{shift_id}/complete", response_model=Shift)
async def complete_shift(shift_id: str, user: dict = Depends(get_current_user)):
    existing = await db.shifts.find_one({"id": shift_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Pamaina nerasta")
    if user["role"] == "driver" and existing["driver_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Tai ne jūsų pamaina")
    update = {
        "status": "completed",
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.shifts.update_one({"id": shift_id}, {"$set": update})
    existing.update(update)
    return existing


@api_router.post("/shifts/{shift_id}/start", response_model=Shift)
async def start_shift(shift_id: str, user: dict = Depends(get_current_user)):
    existing = await db.shifts.find_one({"id": shift_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Pamaina nerasta")
    if user["role"] == "driver" and existing["driver_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Tai ne jūsų pamaina")
    update = {"status": "in_progress", "updated_at": datetime.now(timezone.utc).isoformat()}
    await db.shifts.update_one({"id": shift_id}, {"$set": update})
    existing.update(update)
    return existing


@api_router.post("/shifts/{shift_id}/occupancy", response_model=Shift)
async def update_occupancy(shift_id: str, data: OccupancyUpdate, user: dict = Depends(get_current_user)):
    existing = await db.shifts.find_one({"id": shift_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Pamaina nerasta")
    if user["role"] == "driver" and existing["driver_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Tai ne jūsų pamaina")
    update = {"passengers": data.passengers, "updated_at": datetime.now(timezone.utc).isoformat()}
    await db.shifts.update_one({"id": shift_id}, {"$set": update})
    existing.update(update)
    return existing


@api_router.delete("/shifts/{shift_id}")
async def delete_shift(shift_id: str, user: dict = Depends(require_roles("admin", "dispatcher"))):
    await db.shifts.delete_one({"id": shift_id})
    return {"ok": True}


# ---- Dashboard ----
@api_router.get("/dashboard/stats")
async def dashboard_stats(user: dict = Depends(get_current_user)):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    total_buses = await db.buses.count_documents({})
    active_buses = await db.buses.count_documents({"status": "active"})
    total_drivers = await db.users.count_documents({"role": "driver"})
    total_routes = await db.routes.count_documents({})
    today_shifts = await db.shifts.count_documents({"date": today})
    in_progress = await db.shifts.count_documents({"date": today, "status": "in_progress"})
    completed = await db.shifts.count_documents({"date": today, "status": "completed"})
    scheduled = await db.shifts.count_documents({"date": today, "status": "scheduled"})

    # avg occupancy of in-progress shifts
    pipeline = [
        {"$match": {"date": today, "status": "in_progress"}},
        {"$lookup": {"from": "buses", "localField": "bus_id", "foreignField": "id", "as": "bus"}},
        {"$unwind": {"path": "$bus", "preserveNullAndEmptyArrays": True}},
    ]
    avg_occ = 0
    count = 0
    async for s in db.shifts.aggregate(pipeline):
        cap = (s.get("bus") or {}).get("capacity") or 0
        if cap > 0:
            avg_occ += (s.get("passengers", 0) / cap) * 100
            count += 1
    avg_occupancy = round(avg_occ / count, 1) if count > 0 else 0

    total_orders = await db.orders.count_documents({})
    pending_orders = await db.orders.count_documents({"status": {"$in": ["new", "confirmed"]}})

    return {
        "total_buses": total_buses,
        "active_buses": active_buses,
        "total_drivers": total_drivers,
        "total_routes": total_routes,
        "today_shifts": today_shifts,
        "in_progress": in_progress,
        "completed": completed,
        "scheduled": scheduled,
        "avg_occupancy": avg_occupancy,
        "total_orders": total_orders,
        "pending_orders": pending_orders,
    }


# ---- Orders ----
def _strip_price_for_role(order: dict, user: dict) -> dict:
    if user["role"] != "admin":
        order = {**order}
        order.pop("price", None)
    return order


async def _enrich_order_refs(data: dict) -> dict:
    update = {}
    if data.get("bus_id"):
        bus = await db.buses.find_one({"id": data["bus_id"]}, {"_id": 0})
        update["bus_plate"] = bus["plate_number"] if bus else None
    elif "bus_id" in data and data["bus_id"] is None:
        update["bus_plate"] = None
    if data.get("driver_id"):
        drv = await db.users.find_one({"id": data["driver_id"]}, {"_id": 0})
        update["driver_name"] = drv["name"] if drv else None
    elif "driver_id" in data and data["driver_id"] is None:
        update["driver_name"] = None
    return update


@api_router.get("/orders")
async def list_orders(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    is_airport: Optional[bool] = None,
    status: Optional[str] = None,
    user: dict = Depends(require_roles("admin", "dispatcher")),
):
    q = {}
    if date_from or date_to:
        q["pickup_date"] = {}
        if date_from:
            q["pickup_date"]["$gte"] = date_from
        if date_to:
            q["pickup_date"]["$lte"] = date_to
    if is_airport is not None:
        q["is_airport"] = is_airport
    if status:
        q["status"] = status
    items = await db.orders.find(q, {"_id": 0}).sort("pickup_date", -1).to_list(5000)
    return [_strip_price_for_role(o, user) for o in items]


@api_router.get("/orders/my")
async def my_orders(user: dict = Depends(get_current_user)):
    items = await db.orders.find({"driver_id": user["id"]}, {"_id": 0}).sort("pickup_date", 1).to_list(1000)
    return [_strip_price_for_role(o, user) for o in items]


@api_router.post("/orders")
async def create_order(data: OrderIn, user: dict = Depends(require_roles("admin", "dispatcher"))):
    payload = data.model_dump()
    if user["role"] != "admin":
        payload["price"] = None
    order = Order(**payload)
    refs = await _enrich_order_refs(order.model_dump())
    doc = order.model_dump()
    doc.update(refs)
    await db.orders.insert_one(doc)
    doc.pop("_id", None)
    return _strip_price_for_role(doc, user)


@api_router.put("/orders/{order_id}")
async def update_order(order_id: str, data: OrderUpdate, user: dict = Depends(require_roles("admin", "dispatcher"))):
    existing = await db.orders.find_one({"id": order_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Užsakymas nerastas")
    update = {k: v for k, v in data.model_dump(exclude_unset=True).items()}
    if user["role"] != "admin":
        update.pop("price", None)
    if "customer" in update and update["customer"] is not None:
        update["customer"] = update["customer"]
    refs = await _enrich_order_refs(update)
    update.update(refs)
    update["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.orders.update_one({"id": order_id}, {"$set": update})
    existing.update(update)
    return _strip_price_for_role(existing, user)


@api_router.delete("/orders/{order_id}")
async def delete_order(order_id: str, user: dict = Depends(require_roles("admin"))):
    await db.orders.delete_one({"id": order_id})
    return {"ok": True}


# ---- Excel Import ----
def _norm(s):
    if s is None:
        return ""
    return str(s).strip().lower()


def _to_time_str(v):
    if v is None or v == "":
        return None
    if isinstance(v, time_cls):
        return v.strftime("%H:%M")
    if isinstance(v, datetime):
        return v.strftime("%H:%M")
    s = str(v).strip()
    if ":" in s:
        return s[:5]
    return None


def _to_date_str(v):
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date_cls):
        return v.strftime("%Y-%m-%d")
    return None


HEADER_ALIASES = {
    "automobilis": "vehicle",
    "vairuotojas": "driver",
    "data": "date",
    "paėmimo data": "date",
    "pamaina": "shift",
    "grafikas": "shift",
    "paėmimo laikas": "pickup_time",
    "pickup": "pickup_time",
    "pristatymo laikas": "delivery_time",
    "darbas": "delivery_time",
    "vietų": "seats",
    "paėmimo vieta": "pickup_location",
    "paimti iš": "pickup_location",
    "from": "pickup_location",
    "pristatymo vieta": "delivery_location",
    "vežti į": "delivery_location",
    "to": "delivery_location",
    "mokėtojas": "customer_name",
    "invoice to": "customer_name",
    "kaina": "price",
    "papildoma info": "notes",
}


def _detect_header_row(ws):
    for r in range(1, min(11, ws.max_row + 1)):
        try:
            row = next(ws.iter_rows(min_row=r, max_row=r, values_only=True))
        except StopIteration:
            break
        row_norm = [_norm(c) for c in row]
        mapping = {}
        for idx, val in enumerate(row_norm):
            if val in HEADER_ALIASES:
                mapping[HEADER_ALIASES[val]] = idx
        if "date" in mapping and ("pickup_location" in mapping or "delivery_location" in mapping):
            return r, mapping
    return None, None


# Default column layout used when a sheet has no header row.
# Based on user's Excel: A=Automobilis, B=Vairuotojas, C=Data,
# E=Pamaina, F=Paėmimo laikas, G=Pristatymo laikas, H=Vietų,
# I=Paėmimo vieta, J=Pristatymo vieta, K=Mokėtojas, M=Kaina, N=Papildoma info
DEFAULT_MAPPING = {
    "vehicle": 0,
    "driver": 1,
    "date": 2,
    "shift": 4,
    "pickup_time": 5,
    "delivery_time": 6,
    "seats": 7,
    "pickup_location": 8,
    "delivery_location": 9,
    "customer_name": 10,
    "price": 12,
    "notes": 13,
}


def _looks_like_data_row(row):
    if not row or len(row) < 10:
        return False
    c2 = row[2] if len(row) > 2 else None
    if not isinstance(c2, (datetime, date_cls)):
        return False
    c8 = row[8] if len(row) > 8 else None
    c9 = row[9] if len(row) > 9 else None
    return (isinstance(c8, str) and c8.strip()) or (isinstance(c9, str) and c9.strip())


def _detect_default_mapping(ws):
    for r in range(1, min(11, ws.max_row + 1)):
        try:
            row = next(ws.iter_rows(min_row=r, max_row=r, values_only=True))
        except StopIteration:
            break
        if _looks_like_data_row(row):
            return r, DEFAULT_MAPPING
    return None, None


AIRPORT_KEYWORDS = ["vno", "kun", "kaunas oro", "vilniaus oro", "rix", "riga oro", "airport", "oro uostas"]


def _is_airport(pickup, delivery):
    text = f"{pickup or ''} {delivery or ''}".lower()
    return any(k in text for k in AIRPORT_KEYWORDS)


@api_router.post("/orders/import")
async def import_orders_excel(
    file: UploadFile = File(...),
    user: dict = Depends(require_roles("admin")),
):
    content = await file.read()
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Nepavyko nuskaityti Excel failo: {e}")

    imported = 0
    skipped = 0
    sheets_info = []

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        header_row, mapping = _detect_header_row(ws)
        # Fallback to default month-sheet layout if no header detected
        if not mapping:
            header_row, mapping = _detect_default_mapping(ws)
            if mapping:
                # When using default layout, header_row is the first data row, so subtract 1
                header_row = header_row - 1
        if not mapping:
            sheets_info.append({"sheet": sheet_name, "imported": 0, "skipped": ws.max_row, "reason": "Antraštė ar duomenų struktūra neatpažinta"})
            continue

        sheet_imported = 0
        sheet_skipped = 0
        for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
            def get(key):
                idx = mapping.get(key)
                return row[idx] if idx is not None and idx < len(row) else None

            pickup_date = _to_date_str(get("date"))
            pickup_loc = get("pickup_location")
            delivery_loc = get("delivery_location")

            if not pickup_date or (not pickup_loc and not delivery_loc):
                sheet_skipped += 1
                continue

            pickup_loc = str(pickup_loc).strip() if pickup_loc else ""
            delivery_loc = str(delivery_loc).strip() if delivery_loc else ""

            price_raw = get("price")
            price = None
            if price_raw is not None:
                try:
                    price = float(price_raw)
                except (ValueError, TypeError):
                    price = None

            seats_raw = get("seats")
            seats = None
            if seats_raw is not None:
                try:
                    seats = int(float(seats_raw))
                except (ValueError, TypeError):
                    seats = None

            customer_name_raw = get("customer_name")
            customer_name = str(customer_name_raw).strip() if customer_name_raw else ""

            vehicle_code = get("vehicle")
            driver_name = get("driver")
            bus = None
            if vehicle_code:
                vc = str(vehicle_code).strip()
                if vc and not all(ch in ".? " for ch in vc):
                    bus = await db.buses.find_one({"plate_number": {"$regex": f"^{re.escape(vc)}", "$options": "i"}}, {"_id": 0})

            driver_user = None
            if driver_name:
                dn = str(driver_name).strip()
                if dn and not all(ch in ".? " for ch in dn):
                    driver_user = await db.users.find_one({"name": {"$regex": re.escape(dn), "$options": "i"}, "role": "driver"}, {"_id": 0})

            order = {
                "id": str(uuid.uuid4()),
                "order_number": None,
                "pickup_date": pickup_date,
                "pickup_time": _to_time_str(get("pickup_time")),
                "delivery_time": _to_time_str(get("delivery_time")),
                "pickup_location": pickup_loc,
                "delivery_location": delivery_loc,
                "customer": {"name": customer_name, "company_code": None, "vat_code": None, "address": None, "phone": None, "email": None},
                "is_airport": _is_airport(pickup_loc, delivery_loc),
                "vehicle_type": None,
                "seats": seats,
                "bus_id": bus["id"] if bus else None,
                "bus_plate": bus["plate_number"] if bus else (str(vehicle_code).strip() if vehicle_code else None),
                "driver_id": driver_user["id"] if driver_user else None,
                "driver_name": driver_user["name"] if driver_user else (str(driver_name).strip() if driver_name else None),
                "shift_id": None,
                "price": price,
                "status": "new",
                "notes": str(get("notes")).strip() if get("notes") else None,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            await db.orders.insert_one(order)
            sheet_imported += 1

        imported += sheet_imported
        skipped += sheet_skipped
        sheets_info.append({"sheet": sheet_name, "imported": sheet_imported, "skipped": sheet_skipped})

    return {"imported": imported, "skipped": skipped, "sheets": sheets_info}


# ---- Startup ----
@app.on_event("startup")
async def startup_event():
    await db.users.create_index("email", unique=True)
    await db.users.create_index("id", unique=True)
    await db.buses.create_index("id", unique=True)
    await db.routes.create_index("id", unique=True)
    await db.shifts.create_index("id", unique=True)
    await db.shifts.create_index([("date", 1), ("driver_id", 1)])
    await db.orders.create_index("id", unique=True)
    await db.orders.create_index([("pickup_date", -1)])

    admin_email = os.environ.get("ADMIN_EMAIL", "admin@autobusai.lt")
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    existing = await db.users.find_one({"email": admin_email})
    if not existing:
        await db.users.insert_one({
            "id": str(uuid.uuid4()),
            "email": admin_email,
            "name": "Administratorius",
            "role": "admin",
            "phone": None,
            "password_hash": hash_password(admin_password),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    elif not verify_password(admin_password, existing["password_hash"]):
        await db.users.update_one(
            {"email": admin_email},
            {"$set": {"password_hash": hash_password(admin_password)}}
        )

    # Seed sample dispatcher and driver
    for email, name, role, pw in [
        ("dispeceris@autobusai.lt", "Dispečeris Jonas", "dispatcher", "dispatch123"),
        ("vairuotojas@autobusai.lt", "Vairuotojas Petras", "driver", "driver123"),
    ]:
        if not await db.users.find_one({"email": email}):
            await db.users.insert_one({
                "id": str(uuid.uuid4()),
                "email": email,
                "name": name,
                "role": role,
                "phone": "+37060000000",
                "password_hash": hash_password(pw),
                "created_at": datetime.now(timezone.utc).isoformat(),
            })


@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()


app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_origin_regex=".*",
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

