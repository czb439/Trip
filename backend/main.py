"""Travel Tracker FastAPI application."""

import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .auth import (
    clear_session_cookie,
    get_current_user,
    hash_password,
    normalize_email,
    set_session_cookie,
    verify_password,
)
from .database import Base, database_backend, engine, get_db
from .migrations import apply_compatibility_migrations
from .models import (
    City,
    CityVisit,
    Photo,
    Province,
    Restaurant,
    ScenicSpot,
    SpotVisit,
    User,
)
from .seed import seed
from .storage import (
    UPLOAD_DIR,
    delete_photo as delete_stored_photo,
    get_blob_stream,
    local_photo_path,
    save_photo,
    uses_blob_storage,
)


Base.metadata.create_all(bind=engine)
apply_compatibility_migrations(engine)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
DEFAULT_UPLOAD_MB = "4" if os.getenv("VERCEL") else "10"
MAX_UPLOAD_BYTES = int(os.getenv("TRAVEL_TRACKER_MAX_UPLOAD_MB", DEFAULT_UPLOAD_MB)) * 1024 * 1024
REGISTRATION_ENABLED = os.getenv("REGISTRATION_ENABLED", "true").lower() not in {
    "0",
    "false",
    "no",
    "off",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def timestamp(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Fast, idempotent bulk seeding makes a fresh Neon database usable on its
    # first cold start. Existing databases are left untouched.
    seed()
    yield


app = FastAPI(title="Travel Tracker API", version="2.0.0", lifespan=lifespan)

cors_origins = [
    origin.strip()
    for origin in os.getenv("TRAVEL_TRACKER_CORS_ORIGINS", "").split(",")
    if origin.strip()
]
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )


# ---------------------------------------------------------------------------
# Request schemas


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("display_name")
    @classmethod
    def strip_display_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Display name cannot be blank")
        return value


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class CityUpdate(BaseModel):
    is_visited: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=10000)


class RestaurantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    city_id: int = Field(gt=0)
    address: Optional[str] = Field(default=None, max_length=500)
    category: Optional[str] = Field(default=None, max_length=50)
    rating: Optional[int] = Field(default=None, ge=1, le=5)
    description: Optional[str] = Field(default=None, max_length=5000)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value

    @field_validator("address", "category", "description")
    @classmethod
    def strip_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        return value or None


# ---------------------------------------------------------------------------
# Shared helpers


def user_payload(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
    }


def city_visit_for(db: Session, user_id: int, city_id: int) -> CityVisit:
    visit = db.query(CityVisit).filter_by(user_id=user_id, city_id=city_id).first()
    if not visit:
        visit = CityVisit(user_id=user_id, city_id=city_id, is_visited=False)
        db.add(visit)
    return visit


def spot_visit_for(db: Session, user_id: int, spot_id: int) -> SpotVisit:
    visit = db.query(SpotVisit).filter_by(user_id=user_id, spot_id=spot_id).first()
    if not visit:
        visit = SpotVisit(user_id=user_id, spot_id=spot_id, is_visited=False)
        db.add(visit)
    return visit


def photo_url(photo: Photo) -> str:
    return f"/api/photos/{photo.id}/content"


def photo_summary(photo: Photo) -> dict:
    return {
        "id": photo.id,
        "url": photo_url(photo),
        "caption": photo.caption,
    }


def require_city(db: Session, city_id: int) -> City:
    city = db.get(City, city_id)
    if not city:
        raise HTTPException(status_code=404, detail="City not found")
    return city


# ---------------------------------------------------------------------------
# Health and authentication


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "version": app.version,
        "database": database_backend(),
        "storage": "vercel-blob" if uses_blob_storage() else (
            "not-configured" if os.getenv("VERCEL") else "local"
        ),
    }


@app.get("/api/auth/me")
def auth_me(current_user: User = Depends(get_current_user)):
    return {"user": user_payload(current_user)}


@app.post("/api/auth/register", status_code=201)
def register(
    data: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    if db.query(User).count() > 0 and not REGISTRATION_ENABLED:
        raise HTTPException(status_code=403, detail="New registrations are disabled")
    try:
        email = normalize_email(data.email)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    try:
        password_hash = hash_password(data.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    user = User(email=email, display_name=data.display_name, password_hash=password_hash)
    db.add(user)
    try:
        db.flush()
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists") from exc
    set_session_cookie(response, request, user.id)
    return {"user": user_payload(user)}


@app.post("/api/auth/login")
def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    try:
        email = normalize_email(data.email)
    except ValueError:
        email = ""
    user = db.query(User).filter(User.email == email).first() if email else None
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect")
    set_session_cookie(response, request, user.id)
    return {"user": user_payload(user)}


@app.post("/api/auth/logout")
def logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Statistics and shared geography with user-specific visit overlays


@app.get("/api/stats")
def get_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    visited_cities = db.query(CityVisit).filter_by(
        user_id=current_user.id, is_visited=True
    ).count()
    visited_spots = db.query(SpotVisit).filter_by(
        user_id=current_user.id, is_visited=True
    ).count()
    visited_provinces = (
        db.query(func.count(func.distinct(City.province_id)))
        .join(CityVisit, CityVisit.city_id == City.id)
        .filter(CityVisit.user_id == current_user.id, CityVisit.is_visited.is_(True))
        .scalar()
        or 0
    )
    province_totals = dict(
        db.query(City.province_id, func.count(City.id)).group_by(City.province_id).all()
    )
    province_visits = dict(
        db.query(City.province_id, func.count(CityVisit.id))
        .join(CityVisit, CityVisit.city_id == City.id)
        .filter(CityVisit.user_id == current_user.id, CityVisit.is_visited.is_(True))
        .group_by(City.province_id)
        .all()
    )
    provinces = db.query(Province).order_by(Province.code).all()
    return {
        "total_provinces": len(provinces),
        "total_cities": db.query(City).count(),
        "visited_cities": visited_cities,
        "visited_provinces": visited_provinces,
        "total_spots": db.query(ScenicSpot).count(),
        "visited_spots": visited_spots,
        "total_photos": db.query(Photo).filter(Photo.user_id == current_user.id).count(),
        "total_restaurants": db.query(Restaurant).filter(Restaurant.user_id == current_user.id).count(),
        "visited_restaurants": db.query(Restaurant).filter(
            Restaurant.user_id == current_user.id,
            Restaurant.is_visited.is_(True),
        ).count(),
        "province_stats": [
            {
                "name": province.name,
                "code": province.code,
                "total": province_totals.get(province.id, 0),
                "visited": province_visits.get(province.id, 0),
            }
            for province in provinces
        ],
    }


@app.get("/api/provinces")
def list_provinces(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    city_counts = dict(
        db.query(City.province_id, func.count(City.id)).group_by(City.province_id).all()
    )
    visit_counts = dict(
        db.query(City.province_id, func.count(CityVisit.id))
        .join(CityVisit, CityVisit.city_id == City.id)
        .filter(CityVisit.user_id == current_user.id, CityVisit.is_visited.is_(True))
        .group_by(City.province_id)
        .all()
    )
    return [
        {
            "id": province.id,
            "name": province.name,
            "code": province.code,
            "city_count": city_counts.get(province.id, 0),
            "visited_count": visit_counts.get(province.id, 0),
        }
        for province in db.query(Province).order_by(Province.code).all()
    ]


@app.get("/api/provinces/{province_id}")
def get_province(
    province_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    province = db.get(Province, province_id)
    if not province:
        raise HTTPException(status_code=404, detail="Province not found")
    cities = db.query(City).filter(City.province_id == province_id).order_by(City.code).all()
    city_ids = [city.id for city in cities]
    visits = {
        visit.city_id: visit
        for visit in db.query(CityVisit).filter(
            CityVisit.user_id == current_user.id,
            CityVisit.city_id.in_(city_ids),
        ).all()
    } if city_ids else {}
    spot_counts = dict(
        db.query(ScenicSpot.city_id, func.count(ScenicSpot.id))
        .filter(ScenicSpot.city_id.in_(city_ids))
        .group_by(ScenicSpot.city_id)
        .all()
    ) if city_ids else {}
    visited_spot_counts = dict(
        db.query(ScenicSpot.city_id, func.count(SpotVisit.id))
        .join(SpotVisit, SpotVisit.spot_id == ScenicSpot.id)
        .filter(
            ScenicSpot.city_id.in_(city_ids),
            SpotVisit.user_id == current_user.id,
            SpotVisit.is_visited.is_(True),
        )
        .group_by(ScenicSpot.city_id)
        .all()
    ) if city_ids else {}
    return {
        "id": province.id,
        "name": province.name,
        "code": province.code,
        "cities": [
            {
                "id": city.id,
                "name": city.name,
                "code": city.code,
                "lat": city.lat,
                "lng": city.lng,
                "is_visited": bool(visits.get(city.id) and visits[city.id].is_visited),
                "visited_at": timestamp(visits[city.id].visited_at) if city.id in visits else None,
                "spot_count": spot_counts.get(city.id, 0),
                "visited_spot_count": visited_spot_counts.get(city.id, 0),
            }
            for city in cities
        ],
    }


@app.get("/api/cities")
def list_cities(
    province_id: Optional[int] = None,
    visited: Optional[bool] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(City)
    if province_id:
        query = query.filter(City.province_id == province_id)
    if search:
        query = query.filter(City.name.contains(search))
    cities = query.options(selectinload(City.province)).order_by(City.code).all()
    city_ids = [city.id for city in cities]
    visits = {
        row.city_id: row
        for row in db.query(CityVisit).filter(
            CityVisit.user_id == current_user.id,
            CityVisit.city_id.in_(city_ids),
        ).all()
    } if city_ids else {}
    spot_counts = dict(
        db.query(ScenicSpot.city_id, func.count(ScenicSpot.id))
        .filter(ScenicSpot.city_id.in_(city_ids))
        .group_by(ScenicSpot.city_id)
        .all()
    ) if city_ids else {}

    result = []
    for city in cities:
        visit = visits.get(city.id)
        is_visited = bool(visit and visit.is_visited)
        if visited is not None and is_visited != visited:
            continue
        result.append(
            {
                "id": city.id,
                "name": city.name,
                "code": city.code,
                "province_id": city.province_id,
                "province_name": city.province.name if city.province else "",
                "lat": city.lat,
                "lng": city.lng,
                "is_visited": is_visited,
                "visited_at": timestamp(visit.visited_at) if visit else None,
                "notes": visit.notes if visit else None,
                "spot_count": spot_counts.get(city.id, 0),
            }
        )
    return result


@app.get("/api/cities/{city_id}")
def get_city(
    city_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    city = (
        db.query(City)
        .options(selectinload(City.province))
        .filter(City.id == city_id)
        .first()
    )
    if not city:
        raise HTTPException(status_code=404, detail="City not found")
    city_visit = db.query(CityVisit).filter_by(
        user_id=current_user.id, city_id=city_id
    ).first()
    spots = (
        db.query(ScenicSpot)
        .filter(ScenicSpot.city_id == city_id)
        .order_by(ScenicSpot.level.desc(), ScenicSpot.name)
        .all()
    )
    spot_ids = [spot.id for spot in spots]
    spot_visits = {
        row.spot_id: row
        for row in db.query(SpotVisit).filter(
            SpotVisit.user_id == current_user.id,
            SpotVisit.spot_id.in_(spot_ids),
        ).all()
    } if spot_ids else {}
    restaurants = (
        db.query(Restaurant)
        .filter(Restaurant.user_id == current_user.id, Restaurant.city_id == city_id)
        .order_by(Restaurant.visited_at.desc().nullslast(), Restaurant.name)
        .all()
    )
    restaurant_ids = [restaurant.id for restaurant in restaurants]
    photos = (
        db.query(Photo)
        .filter(Photo.user_id == current_user.id, Photo.city_id == city_id)
        .order_by(Photo.uploaded_at.desc())
        .all()
    )
    spot_photos: dict[int, list[Photo]] = {}
    restaurant_photos: dict[int, list[Photo]] = {}
    city_photos = []
    for photo in photos:
        if photo.spot_id:
            spot_photos.setdefault(photo.spot_id, []).append(photo)
        elif photo.restaurant_id:
            restaurant_photos.setdefault(photo.restaurant_id, []).append(photo)
        else:
            city_photos.append(photo)

    return {
        "id": city.id,
        "name": city.name,
        "code": city.code,
        "province_id": city.province_id,
        "province_name": city.province.name if city.province else "",
        "lat": city.lat,
        "lng": city.lng,
        "is_visited": bool(city_visit and city_visit.is_visited),
        "visited_at": timestamp(city_visit.visited_at) if city_visit else None,
        "notes": city_visit.notes if city_visit else None,
        "spots": [
            {
                "id": spot.id,
                "name": spot.name,
                "level": spot.level,
                "lat": spot.lat,
                "lng": spot.lng,
                "description": spot.description,
                "is_visited": bool(
                    spot.id in spot_visits and spot_visits[spot.id].is_visited
                ),
                "visited_at": timestamp(spot_visits[spot.id].visited_at)
                if spot.id in spot_visits
                else None,
                "photo_count": len(spot_photos.get(spot.id, [])),
                "photos": [
                    photo_summary(photo)
                    for photo in spot_photos.get(spot.id, [])[:4]
                ],
            }
            for spot in spots
        ],
        "restaurants": [
            {
                "id": restaurant.id,
                "name": restaurant.name,
                "address": restaurant.address,
                "category": restaurant.category,
                "rating": restaurant.rating,
                "description": restaurant.description,
                "is_visited": bool(restaurant.is_visited),
                "visited_at": timestamp(restaurant.visited_at),
                "photo_count": len(restaurant_photos.get(restaurant.id, [])),
                "photos": [
                    photo_summary(photo)
                    for photo in restaurant_photos.get(restaurant.id, [])[:4]
                ],
            }
            for restaurant in restaurants
        ],
        "photos": [
            {
                "id": photo.id,
                "filename": photo.filename,
                "original_name": photo.original_name,
                "caption": photo.caption,
                "taken_at": timestamp(photo.taken_at),
                "uploaded_at": timestamp(photo.uploaded_at),
                "url": photo_url(photo),
            }
            for photo in city_photos
        ],
    }


@app.put("/api/cities/{city_id}")
def update_city(
    city_id: int,
    data: CityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    require_city(db, city_id)
    visit = city_visit_for(db, current_user.id, city_id)
    if data.is_visited is not None:
        visit.is_visited = data.is_visited
        visit.visited_at = utc_now() if data.is_visited else None
    if data.notes is not None:
        visit.notes = data.notes
    db.commit()
    return {"ok": True, "is_visited": bool(visit.is_visited)}


@app.put("/api/cities/{city_id}/visit")
def toggle_city_visit(
    city_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    require_city(db, city_id)
    visit = city_visit_for(db, current_user.id, city_id)
    visit.is_visited = not bool(visit.is_visited)
    visit.visited_at = utc_now() if visit.is_visited else None
    db.commit()
    return {"ok": True, "is_visited": visit.is_visited}


# ---------------------------------------------------------------------------
# Scenic spots


@app.get("/api/spots")
def list_spots(
    city_id: Optional[int] = None,
    level: Optional[str] = None,
    visited: Optional[bool] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(ScenicSpot)
    if city_id:
        query = query.filter(ScenicSpot.city_id == city_id)
    if level:
        query = query.filter(ScenicSpot.level == level)
    if search:
        query = query.filter(ScenicSpot.name.contains(search))
    if visited is True:
        query = query.join(SpotVisit, SpotVisit.spot_id == ScenicSpot.id).filter(
            SpotVisit.user_id == current_user.id,
            SpotVisit.is_visited.is_(True),
        )
    spots = (
        query.options(selectinload(ScenicSpot.city).selectinload(City.province))
        .order_by(ScenicSpot.level.desc(), ScenicSpot.name)
        .limit(500)
        .all()
    )
    spot_ids = [spot.id for spot in spots]
    visits = {
        row.spot_id: row
        for row in db.query(SpotVisit).filter(
            SpotVisit.user_id == current_user.id,
            SpotVisit.spot_id.in_(spot_ids),
        ).all()
    } if spot_ids else {}
    result = []
    for spot in spots:
        visit = visits.get(spot.id)
        is_visited = bool(visit and visit.is_visited)
        if visited is not None and is_visited != visited:
            continue
        result.append(
            {
                "id": spot.id,
                "name": spot.name,
                "level": spot.level,
                "city_id": spot.city_id,
                "city_name": spot.city.name if spot.city else "",
                "province_name": spot.city.province.name
                if spot.city and spot.city.province
                else "",
                "lat": spot.lat,
                "lng": spot.lng,
                "description": spot.description,
                "is_visited": is_visited,
                "visited_at": timestamp(visit.visited_at) if visit else None,
            }
        )
    return result


@app.put("/api/spots/{spot_id}/visit")
def toggle_spot_visit(
    spot_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    spot = db.get(ScenicSpot, spot_id)
    if not spot:
        raise HTTPException(status_code=404, detail="Spot not found")
    visit = spot_visit_for(db, current_user.id, spot_id)
    visit.is_visited = not bool(visit.is_visited)
    visit.visited_at = utc_now() if visit.is_visited else None
    if visit.is_visited:
        city_visit = city_visit_for(db, current_user.id, spot.city_id)
        city_visit.is_visited = True
        city_visit.visited_at = city_visit.visited_at or utc_now()
    db.commit()
    return {"ok": True, "is_visited": visit.is_visited}


# ---------------------------------------------------------------------------
# Photos


IMAGE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


def detect_image_type(content: bytes) -> Optional[str]:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def validate_photo_target(
    db: Session,
    user_id: int,
    city_id: Optional[int],
    spot_id: Optional[int],
    restaurant_id: Optional[int],
) -> tuple[Optional[int], Optional[int], Optional[int]]:
    if spot_id and restaurant_id:
        raise HTTPException(status_code=400, detail="A photo cannot belong to both a spot and a restaurant")
    if not any((city_id, spot_id, restaurant_id)):
        raise HTTPException(status_code=400, detail="Choose a city, scenic spot, or restaurant for the photo")
    city = db.get(City, city_id) if city_id else None
    if city_id and not city:
        raise HTTPException(status_code=404, detail="City not found")
    if spot_id:
        spot = db.get(ScenicSpot, spot_id)
        if not spot:
            raise HTTPException(status_code=404, detail="Scenic spot not found")
        if city and spot.city_id != city.id:
            raise HTTPException(status_code=400, detail="Scenic spot does not belong to the selected city")
        city_id = spot.city_id
    if restaurant_id:
        restaurant = db.query(Restaurant).filter(
            Restaurant.id == restaurant_id,
            Restaurant.user_id == user_id,
        ).first()
        if not restaurant:
            raise HTTPException(status_code=404, detail="Restaurant not found")
        if city and restaurant.city_id != city.id:
            raise HTTPException(status_code=400, detail="Restaurant does not belong to the selected city")
        city_id = restaurant.city_id
    return city_id, spot_id, restaurant_id


@app.post("/api/photos")
async def upload_photo(
    file: UploadFile = File(...),
    caption: str = Form(default=""),
    city_id: Optional[int] = Form(default=None),
    spot_id: Optional[int] = Form(default=None),
    restaurant_id: Optional[int] = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if file.content_type not in IMAGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only JPEG, PNG, GIF, WebP images allowed")
    if os.getenv("VERCEL") and not uses_blob_storage():
        raise HTTPException(status_code=503, detail="Vercel Blob is not configured")
    city_id, spot_id, restaurant_id = validate_photo_target(
        db, current_user.id, city_id, spot_id, restaurant_id
    )
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Image file is empty")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Image exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit",
        )
    detected_type = detect_image_type(content)
    if detected_type != file.content_type:
        raise HTTPException(status_code=400, detail="Image content does not match its file type")
    caption = caption.strip()
    if len(caption) > 2000:
        raise HTTPException(status_code=422, detail="Caption is too long")

    filename = f"{uuid.uuid4().hex}{IMAGE_EXTENSIONS[detected_type]}"
    storage_key, storage_url = await save_photo(
        current_user.id, filename, content, detected_type
    )
    try:
        photo = Photo(
            user_id=current_user.id,
            filename=filename,
            original_name=(file.filename or "")[:500] or None,
            caption=caption or None,
            storage_key=storage_key,
            storage_url=storage_url,
            city_id=city_id,
            spot_id=spot_id,
            restaurant_id=restaurant_id,
        )
        db.add(photo)
        db.commit()
    except Exception:
        db.rollback()
        await delete_stored_photo(storage_url, filename)
        raise
    return {
        "id": photo.id,
        "filename": filename,
        "url": photo_url(photo),
        "caption": photo.caption,
    }


@app.get("/api/photos/{photo_id}/content")
async def photo_content(
    photo_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    photo = db.query(Photo).filter(
        Photo.id == photo_id,
        Photo.user_id == current_user.id,
    ).first()
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")
    if photo.storage_url:
        if not uses_blob_storage():
            raise HTTPException(status_code=503, detail="Cloud photo storage is not configured")
        result = await get_blob_stream(photo.storage_url)
        if result is None or result.status_code != 200:
            raise HTTPException(status_code=404, detail="Photo file not found")
        return StreamingResponse(
            result.stream,
            media_type=result.blob.content_type or "application/octet-stream",
            headers={"Cache-Control": "private, max-age=3600"},
        )
    try:
        path = local_photo_path(photo.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not path.exists():
        raise HTTPException(status_code=404, detail="Photo file not found")
    return FileResponse(path)


@app.get("/api/photos")
def list_photos(
    city_id: Optional[int] = None,
    spot_id: Optional[int] = None,
    restaurant_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Photo).filter(Photo.user_id == current_user.id)
    if city_id:
        query = query.filter(Photo.city_id == city_id)
    if spot_id:
        query = query.filter(Photo.spot_id == spot_id)
    if restaurant_id:
        query = query.filter(Photo.restaurant_id == restaurant_id)
    photos = query.options(
        selectinload(Photo.city),
        selectinload(Photo.spot),
        selectinload(Photo.restaurant),
    ).order_by(Photo.uploaded_at.desc()).all()
    return [
        {
            "id": photo.id,
            "filename": photo.filename,
            "original_name": photo.original_name,
            "caption": photo.caption,
            "city_id": photo.city_id,
            "spot_id": photo.spot_id,
            "restaurant_id": photo.restaurant_id,
            "city_name": photo.city.name if photo.city else None,
            "spot_name": photo.spot.name if photo.spot else None,
            "restaurant_name": photo.restaurant.name if photo.restaurant else None,
            "taken_at": timestamp(photo.taken_at),
            "uploaded_at": timestamp(photo.uploaded_at),
            "url": photo_url(photo),
        }
        for photo in photos
    ]


@app.delete("/api/photos/{photo_id}")
async def delete_photo(
    photo_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    photo = db.query(Photo).filter(
        Photo.id == photo_id,
        Photo.user_id == current_user.id,
    ).first()
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")
    await delete_stored_photo(photo.storage_url, photo.filename)
    db.delete(photo)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Restaurants


@app.get("/api/restaurants")
def list_restaurants(
    city_id: Optional[int] = None,
    visited: Optional[bool] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Restaurant).filter(Restaurant.user_id == current_user.id)
    if city_id:
        query = query.filter(Restaurant.city_id == city_id)
    if visited is not None:
        query = query.filter(Restaurant.is_visited == visited)
    if category:
        query = query.filter(Restaurant.category == category)
    if search:
        query = query.filter(Restaurant.name.contains(search))
    restaurants = query.options(
        selectinload(Restaurant.city).selectinload(City.province)
    ).order_by(Restaurant.visited_at.desc().nullslast(), Restaurant.name).all()
    ids = [restaurant.id for restaurant in restaurants]
    photos_by_restaurant: dict[int, list[Photo]] = {}
    if ids:
        for photo in db.query(Photo).filter(
            Photo.user_id == current_user.id,
            Photo.restaurant_id.in_(ids),
        ).order_by(Photo.uploaded_at.desc()).all():
            photos_by_restaurant.setdefault(photo.restaurant_id, []).append(photo)
    return [
        {
            "id": restaurant.id,
            "name": restaurant.name,
            "city_id": restaurant.city_id,
            "city_name": restaurant.city.name if restaurant.city else "",
            "province_name": restaurant.city.province.name
            if restaurant.city and restaurant.city.province
            else "",
            "address": restaurant.address,
            "category": restaurant.category,
            "rating": restaurant.rating,
            "description": restaurant.description,
            "is_visited": bool(restaurant.is_visited),
            "visited_at": timestamp(restaurant.visited_at),
            "photo_count": len(photos_by_restaurant.get(restaurant.id, [])),
            "photos": [
                photo_summary(photo)
                for photo in photos_by_restaurant.get(restaurant.id, [])[:4]
            ],
        }
        for restaurant in restaurants
    ]


@app.post("/api/restaurants")
def create_restaurant(
    data: RestaurantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    require_city(db, data.city_id)
    restaurant = Restaurant(
        user_id=current_user.id,
        name=data.name,
        city_id=data.city_id,
        address=data.address,
        category=data.category,
        rating=data.rating,
        description=data.description,
        is_visited=True,
        visited_at=utc_now(),
    )
    db.add(restaurant)
    city_visit = city_visit_for(db, current_user.id, data.city_id)
    city_visit.is_visited = True
    city_visit.visited_at = city_visit.visited_at or utc_now()
    db.commit()
    return {"ok": True, "id": restaurant.id}


@app.put("/api/restaurants/{restaurant_id}/visit")
def toggle_restaurant_visit(
    restaurant_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    restaurant = db.query(Restaurant).filter(
        Restaurant.id == restaurant_id,
        Restaurant.user_id == current_user.id,
    ).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    restaurant.is_visited = not bool(restaurant.is_visited)
    restaurant.visited_at = utc_now() if restaurant.is_visited else None
    db.commit()
    return {"ok": True, "is_visited": restaurant.is_visited}


@app.delete("/api/restaurants/{restaurant_id}")
async def delete_restaurant(
    restaurant_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    restaurant = db.query(Restaurant).filter(
        Restaurant.id == restaurant_id,
        Restaurant.user_id == current_user.id,
    ).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    photos = db.query(Photo).filter(
        Photo.user_id == current_user.id,
        Photo.restaurant_id == restaurant_id,
    ).all()
    for photo in photos:
        await delete_stored_photo(photo.storage_url, photo.filename)
        db.delete(photo)
    db.delete(restaurant)
    db.commit()
    return {"ok": True}


@app.put("/api/restaurants/{restaurant_id}")
def update_restaurant(
    restaurant_id: int,
    data: RestaurantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    restaurant = db.query(Restaurant).filter(
        Restaurant.id == restaurant_id,
        Restaurant.user_id == current_user.id,
    ).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    require_city(db, data.city_id)
    restaurant.name = data.name
    restaurant.city_id = data.city_id
    restaurant.address = data.address
    restaurant.category = data.category
    restaurant.rating = data.rating
    restaurant.description = data.description
    db.commit()
    return {"ok": True, "id": restaurant.id}


# ---------------------------------------------------------------------------
# Map data


@app.get("/api/map/cities")
def map_cities(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cities = db.query(City).options(selectinload(City.province)).filter(
        City.lat.isnot(None), City.lng.isnot(None)
    ).all()
    city_ids = [city.id for city in cities]
    visits = {
        row.city_id: row
        for row in db.query(CityVisit).filter(
            CityVisit.user_id == current_user.id,
            CityVisit.city_id.in_(city_ids),
        ).all()
    } if city_ids else {}
    spot_counts = dict(
        db.query(ScenicSpot.city_id, func.count(ScenicSpot.id))
        .filter(ScenicSpot.city_id.in_(city_ids))
        .group_by(ScenicSpot.city_id)
        .all()
    ) if city_ids else {}
    return [
        {
            "id": city.id,
            "name": city.name,
            "code": city.code,
            "province_name": city.province.name if city.province else "",
            "lat": city.lat,
            "lng": city.lng,
            "is_visited": bool(city.id in visits and visits[city.id].is_visited),
            "spot_count": spot_counts.get(city.id, 0),
        }
        for city in cities
    ]


# ---------------------------------------------------------------------------
# Frontend


@app.get("/")
async def serve_frontend():
    return FileResponse(FRONTEND_DIR / "index.html")


if FRONTEND_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
