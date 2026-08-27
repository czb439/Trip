"""Populate shared provinces, cities, and scenic spots."""

from sqlalchemy.exc import IntegrityError

try:
    from .database import Base, SessionLocal, engine
    from .models import City, Province, ScenicSpot
    from data.cities_data import CITIES, PROVINCES
    from data.spots_data import SPOTS
except ImportError:  # Backward compatibility for direct execution.
    import os
    import sys

    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_dir)
    from backend.database import Base, SessionLocal, engine
    from backend.models import City, Province, ScenicSpot
    from data.cities_data import CITIES, PROVINCES
    from data.spots_data import SPOTS


def seed() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.query(Province).count() > 0:
            print("Database already seeded. Skipping.")
            print(f"  Provinces: {db.query(Province).count()}")
            print(f"  Cities: {db.query(City).count()}")
            print(f"  Spots: {db.query(ScenicSpot).count()}")
            return

        try:
            print("Inserting shared travel reference data...")
            db.bulk_insert_mappings(
                Province,
                [
                    {"id": index, "name": info["name"], "code": code}
                    for index, (code, info) in enumerate(PROVINCES.items(), start=1)
                ],
            )
            db.flush()
            province_map = {
                province.code: province.id for province in db.query(Province).all()
            }

            city_rows = []
            for code, info in CITIES.items():
                province_id = province_map.get(info["province_code"])
                if not province_id:
                    continue
                city_rows.append(
                    {
                        "name": info["name"],
                        "code": code,
                        "province_id": province_id,
                        "lat": info.get("lat"),
                        "lng": info.get("lng"),
                    }
                )
            db.bulk_insert_mappings(City, city_rows)
            db.flush()
            city_map = {city.code: city.id for city in db.query(City).all()}

            spot_rows = [
                {
                    "name": spot["name"],
                    "city_id": city_map[spot["city_code"]],
                    "level": spot["level"],
                }
                for spot in SPOTS
                if spot["city_code"] in city_map
            ]
            db.bulk_insert_mappings(ScenicSpot, spot_rows)
            db.commit()
            print(
                f"Seeded {len(province_map)} provinces, "
                f"{len(city_map)} cities, and {len(spot_rows)} scenic spots."
            )
        except IntegrityError:
            db.rollback()
            # Parallel serverless cold starts may race on the first seed.
            if db.query(Province).count() == 0:
                raise
            print("Database was seeded by another process.")


if __name__ == "__main__":
    seed()
