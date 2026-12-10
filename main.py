import logging
import time
from datetime import datetime, timedelta

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func
from sqlalchemy.orm import Session

from advisories import ADVISORIES
from algo import cosine_similarity, merge_sorted
from db import get_db
from llm_client import extract_trip_query
from mock_llm import mock_embed
from models import Booking, Ledger, Route, Trip, User
from schemas import AISearchRequest, BookingCreate, StatusUpdate, UserLogin, UserRegister
from security import (
    create_access_token,
    get_current_user,
    hash_password,
    require_role,
    verify_password,
)
from seed_data import DESK_NOW, FMT

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("seatdesk")

app = FastAPI(title="SeatDesk API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500", "http://127.0.0.1:5500"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Process-Time"] = f"{elapsed_ms:.2f}ms"
    logger.info(
        "%s %s -> %s (%.2fms)",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    return response


# --- Helper Functions ---

def hours_until(departure_at: str, now: str) -> float:
    return (
        datetime.strptime(departure_at, FMT) - datetime.strptime(now, FMT)
    ).total_seconds() / 3600


def get_seats_left(db: Session, trip: Trip) -> int:
    booked = (
        db.query(func.coalesce(func.sum(Booking.seats), 0))
        .filter(Booking.trip_id == trip.id, Booking.status != "cancelled")
        .scalar()
    )
    return trip.total_seats - int(booked)


def serialize_trip(db: Session, trip: Trip) -> dict:
    route = db.get(Route, trip.route_id)
    return {
        "id": trip.id,
        "route_id": trip.route_id,
        "origin": route.origin if route else None,
        "destination": route.destination if route else None,
        "operator": trip.operator,
        "departure_at": trip.departure_at,
        "bus_type": trip.bus_type,
        "fare_inr": trip.fare_inr,
        "total_seats": trip.total_seats,
        "seats_left": get_seats_left(db, trip),
    }


def serialize_booking(b: Booking) -> dict:
    return {
        "id": b.id,
        "trip_id": b.trip_id,
        "passenger_id": b.passenger_id,
        "seats": b.seats,
        "amount_inr": b.amount_inr,
        "status": b.status,
        "created_at": b.created_at,
    }


def log_notification(booking_id: int) -> None:
    with open("notifications.log", "a", encoding="utf-8") as f:
        f.write(f"booking {booking_id}: held at {DESK_NOW}\n")


# --- All 16 Endpoints ---

# 1. GET /health
@app.get("/health")
def health():
    return {"status": "ok"}


# 2. POST /auth/register
@app.post("/auth/register", status_code=201)
def register(body: UserRegister, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == body.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        email=body.email,
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        role="passenger",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.role)
    return {
        "access_token": token,
        "token_type": "bearer",
    }


# 3. POST /auth/login
@app.post("/auth/login")
def login(body: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Wrong email or password")

    token = create_access_token(user.id, user.role)
    return {
        "access_token": token,
        "token_type": "bearer",
    }


# 4. GET /auth/me
@app.get("/auth/me")
def me(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
    }


# 5. GET /trips
@app.get("/trips")
def list_trips(
    origin: str | None = None,
    destination: str | None = None,
    bus_type: str | None = None,
    max_fare: int | None = Query(default=None, gt=0),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    q = db.query(Trip).join(Route).filter(Trip.departure_at >= DESK_NOW)

    if origin:
        q = q.filter(func.lower(Route.origin) == origin.strip().lower())
    if destination:
        q = q.filter(func.lower(Route.destination) == destination.strip().lower())
    if bus_type:
        q = q.filter(func.lower(Trip.bus_type) == bus_type.strip().lower())
    if max_fare is not None:
        q = q.filter(Trip.fare_inr <= max_fare)

    total = q.count()
    trips = (
        q.order_by(Trip.id.asc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    return {
        "items": [serialize_trip(db, t) for t in trips],
        "total": total,
        "page": page,
        "limit": limit,
    }


# 6. GET /trips/{trip_id}
@app.get("/trips/{trip_id}")
def get_trip(trip_id: int, db: Session = Depends(get_db)):
    trip = db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Unknown trip")
    return serialize_trip(db, trip)


# 7. POST /bookings
@app.post("/bookings", status_code=201)
def create_booking(
    body: BookingCreate,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role("passenger")),
    db: Session = Depends(get_db),
):
    trip = db.get(Trip, body.trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Unknown trip")
    if trip.departure_at < DESK_NOW:
        raise HTTPException(status_code=400, detail="Trip has already departed")

    seats_left = get_seats_left(db, trip)
    if body.seats > seats_left:
        raise HTTPException(
            status_code=400,
            detail=f"Only {seats_left} seats left on this trip",
        )

    booking = Booking(
        trip_id=trip.id,
        passenger_id=user.id,
        seats=body.seats,
        amount_inr=body.seats * trip.fare_inr,
        status="held",
        created_at=DESK_NOW,
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)

    background_tasks.add_task(log_notification, booking.id)
    return serialize_booking(booking)


# 8. GET /bookings
@app.get("/bookings")
def list_bookings(
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
    user: User = Depends(require_role("passenger", "operator")),
    db: Session = Depends(get_db),
):
    q = db.query(Booking)
    if user.role == "passenger":
        q = q.filter(Booking.passenger_id == user.id)
    if status:
        q = q.filter(Booking.status == status.strip().lower())

    total = q.count()
    bookings = (
        q.order_by(Booking.id.asc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    return {
        "items": [serialize_booking(b) for b in bookings],
        "total": total,
        "page": page,
        "limit": limit,
    }


# 9. POST /bookings/{booking_id}/pay
@app.post("/bookings/{booking_id}/pay")
def pay_booking(
    booking_id: int,
    user: User = Depends(require_role("passenger")),
    db: Session = Depends(get_db),
):
    booking = db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Unknown booking")
    if booking.passenger_id != user.id:
        raise HTTPException(status_code=403, detail="Not your booking")
    if booking.status != "held":
        raise HTTPException(status_code=400, detail="Booking is not in held status")

    booking.status = "confirmed"
    db.add(
        Ledger(
            booking_id=booking.id,
            entry_type="charge",
            amount_inr=booking.amount_inr,
        )
    )
    db.commit()
    db.refresh(booking)
    return serialize_booking(booking)


# 10. PATCH /bookings/{booking_id}/status
@app.patch("/bookings/{booking_id}/status")
def update_booking_status(
    booking_id: int,
    body: StatusUpdate,
    user: User = Depends(require_role("operator", "conductor")),
    db: Session = Depends(get_db),
):
    new_status = body.status.strip().lower()
    if new_status not in ("boarded", "completed"):
        raise HTTPException(status_code=422, detail="Status must be boarded or completed")

    booking = db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Unknown booking")

    valid_moves = {
        ("confirmed", "boarded"),
        ("boarded", "completed"),
    }
    if (booking.status, new_status) not in valid_moves:
        raise HTTPException(status_code=400, detail="Invalid status transition")

    booking.status = new_status
    db.commit()
    db.refresh(booking)
    return serialize_booking(booking)


# 11. POST /bookings/{booking_id}/cancel
@app.post("/bookings/{booking_id}/cancel")
def cancel_booking(
    booking_id: int,
    user: User = Depends(require_role("passenger")),
    db: Session = Depends(get_db),
):
    booking = db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Unknown booking")
    if booking.passenger_id != user.id:
        raise HTTPException(status_code=403, detail="Not your booking")
    if booking.status not in ("held", "confirmed"):
        raise HTTPException(status_code=400, detail="Booking is not cancellable")

    refund_inr = 0
    if booking.status == "confirmed":
        trip = db.get(Trip, booking.trip_id)
        h = hours_until(trip.departure_at, DESK_NOW)
        if h > 24:
            pct = 90
        elif h >= 12:
            pct = 50
        else:
            pct = 0

        refund_inr = booking.amount_inr * pct // 100
        if refund_inr > 0:
            db.add(
                Ledger(
                    booking_id=booking.id,
                    entry_type="refund",
                    amount_inr=refund_inr,
                )
            )

    booking.status = "cancelled"
    db.commit()

    return {
        "id": booking.id,
        "status": "cancelled",
        "refund_inr": refund_inr,
    }


# 12. GET /operator/summary
@app.get("/operator/summary")
def operator_summary(
    user: User = Depends(require_role("operator")),
    db: Session = Depends(get_db),
):
    total_charges = (
        db.query(func.coalesce(func.sum(Ledger.amount_inr), 0))
        .filter(Ledger.entry_type == "charge")
        .scalar()
    )
    total_refunds = (
        db.query(func.coalesce(func.sum(Ledger.amount_inr), 0))
        .filter(Ledger.entry_type == "refund")
        .scalar()
    )
    cutoff = (datetime.strptime(DESK_NOW, FMT) - timedelta(minutes=30)).strftime(FMT)
    stale_holds = (
        db.query(func.count(Booking.id))
        .filter(Booking.status == "held", Booking.created_at < cutoff)
        .scalar()
    )
    by_status = {
        st: db.query(func.count(Booking.id)).filter(Booking.status == st).scalar()
        for st in ("held", "confirmed", "boarded", "completed", "cancelled")
    }
    return {
        "desk_now": DESK_NOW,
        "gross_revenue_inr": int(total_charges),
        "total_refunds_inr": int(total_refunds),
        "net_revenue_inr": int(total_charges) - int(total_refunds),
        "stale_holds": int(stale_holds),
        "bookings_by_status": by_status,
    }


# 13. POST /operator/release-stale-holds
@app.post("/operator/release-stale-holds")
def release_stale_holds(
    user: User = Depends(require_role("operator")),
    db: Session = Depends(get_db),
):
    cutoff = (datetime.strptime(DESK_NOW, FMT) - timedelta(minutes=30)).strftime(FMT)
    stale = (
        db.query(Booking)
        .filter(Booking.status == "held", Booking.created_at < cutoff)
        .order_by(Booking.id.asc())
        .all()
    )
    released_ids = []
    for b in stale:
        b.status = "cancelled"
        released_ids.append(b.id)
    db.commit()
    return {"released": len(released_ids), "booking_ids": released_ids}


# 14. GET /routes/{route_id}/timetable (Part C)
@app.get("/routes/{route_id}/timetable")
def route_timetable(
    route_id: int,
    operator_a: str = Query(..., min_length=1),
    operator_b: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
):
    route = db.get(Route, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Unknown route")

    trips_a = (
        db.query(Trip)
        .filter(
            Trip.route_id == route_id,
            Trip.departure_at >= DESK_NOW,
            func.lower(Trip.operator) == operator_a.strip().lower(),
        )
        .order_by(Trip.departure_at.asc(), Trip.id.asc())
        .all()
    )
    trips_b = (
        db.query(Trip)
        .filter(
            Trip.route_id == route_id,
            Trip.departure_at >= DESK_NOW,
            func.lower(Trip.operator) == operator_b.strip().lower(),
        )
        .order_by(Trip.departure_at.asc(), Trip.id.asc())
        .all()
    )

    list_a = [serialize_trip(db, t) for t in trips_a]
    list_b = [serialize_trip(db, t) for t in trips_b]
    return merge_sorted(list_a, list_b, key=lambda x: (x["departure_at"], x["id"]))


# 15. POST /ai/search (Part C)
@app.post("/ai/search")
def ai_search(payload: AISearchRequest, db: Session = Depends(get_db)):
    try:
        parsed = extract_trip_query(payload.query)
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    q = db.query(Trip).join(Route).filter(Trip.departure_at >= DESK_NOW)

    if parsed.origin is not None:
        q = q.filter(func.lower(Route.origin) == parsed.origin.lower())
    if parsed.destination is not None:
        q = q.filter(func.lower(Route.destination) == parsed.destination.lower())
    if parsed.max_fare_inr is not None:
        q = q.filter(Trip.fare_inr <= parsed.max_fare_inr)
    if parsed.bus_type is not None:
        q = q.filter(func.lower(Trip.bus_type) == parsed.bus_type.lower())

    matches = q.order_by(Trip.id.asc()).limit(5).all()
    trips_out = [serialize_trip(db, t) for t in matches]

    return {
        "parsed": parsed.model_dump(),
        "total": len(trips_out),
        "trips": trips_out,
    }


# 16. GET /advisories/search (Part C)
@app.get("/advisories/search")
def search_advisories(
    q: str = Query(..., min_length=3),
    top_k: int = Query(3, ge=1, le=8),
):
    q_vec = mock_embed(q)
    scored = []
    for adv in ADVISORIES:
        adv_vec = mock_embed(f"{adv['title']} {adv['text']}")
        sim = cosine_similarity(q_vec, adv_vec)
        scored.append(
            {
                "id": adv["id"],
                "title": adv["title"],
                "raw_score": sim,
            }
        )

    scored.sort(key=lambda item: (-item["raw_score"], item["id"]))

    return [
        {
            "id": item["id"],
            "title": item["title"],
            "score": round(item["raw_score"], 4),
        }
        for item in scored[:top_k]
    ]
