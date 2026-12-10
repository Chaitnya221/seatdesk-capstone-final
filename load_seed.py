import bcrypt

from db import Base, SessionLocal, engine
from models import Booking, Ledger, Route, Trip, User
from seed_data import build


def load():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    data = build()
    password_hash = bcrypt.hashpw(
        data["demo_password"].encode("utf-8"), bcrypt.gensalt()
    ).decode("utf-8")

    with SessionLocal() as db:
        for u in data["users"]:
            db.add(
                User(
                    id=u["id"],
                    email=u["email"],
                    password_hash=password_hash,
                    full_name=u["full_name"],
                    role=u["role"],
                )
            )

        for r in data["routes"]:
            db.add(Route(**r))

        for t in data["trips"]:
            db.add(Trip(**t))

        for b in data["bookings"]:
            db.add(Booking(**b))

        for l in data["ledger"]:
            db.add(Ledger(**l))

        db.commit()

    print(
        f"loaded: users={len(data['users'])} "
        f"routes={len(data['routes'])} "
        f"trips={len(data['trips'])} "
        f"bookings={len(data['bookings'])} "
        f"ledger={len(data['ledger'])}"
    )


if __name__ == "__main__":
    load()