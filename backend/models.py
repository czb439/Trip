"""SQLAlchemy models for shared travel data and per-user records."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

try:
    from .database import Base
except ImportError:  # Allows direct local debugging.
    from database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(320), unique=True, index=True, nullable=False)
    display_name = Column(String(80), nullable=False)
    password_hash = Column(String(500), nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    city_visits = relationship("CityVisit", back_populates="user", cascade="all, delete-orphan")
    spot_visits = relationship("SpotVisit", back_populates="user", cascade="all, delete-orphan")
    restaurants = relationship("Restaurant", back_populates="user", cascade="all, delete-orphan")
    photos = relationship("Photo", back_populates="user", cascade="all, delete-orphan")


class Province(Base):
    __tablename__ = "provinces"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(50), unique=True, nullable=False)
    code = Column(String(10), unique=True, nullable=False)

    cities = relationship("City", back_populates="province", cascade="all, delete-orphan")


class City(Base):
    __tablename__ = "cities"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(50), nullable=False)
    code = Column(String(10), unique=True, nullable=False)
    province_id = Column(Integer, ForeignKey("provinces.id"), nullable=False)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)

    province = relationship("Province", back_populates="cities")
    spots = relationship("ScenicSpot", back_populates="city", cascade="all, delete-orphan")
    visits = relationship("CityVisit", back_populates="city", cascade="all, delete-orphan")
    restaurants = relationship("Restaurant", back_populates="city", cascade="all, delete-orphan")
    photos = relationship("Photo", back_populates="city", cascade="all, delete-orphan")


class CityVisit(Base):
    __tablename__ = "city_visits"
    __table_args__ = (UniqueConstraint("user_id", "city_id", name="uq_city_visit_user_city"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    city_id = Column(Integer, ForeignKey("cities.id", ondelete="CASCADE"), nullable=False, index=True)
    is_visited = Column(Boolean, default=False, nullable=False)
    visited_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)

    user = relationship("User", back_populates="city_visits")
    city = relationship("City", back_populates="visits")


class ScenicSpot(Base):
    __tablename__ = "scenic_spots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(200), nullable=False)
    city_id = Column(Integer, ForeignKey("cities.id"), nullable=False)
    level = Column(String(10), nullable=False)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    description = Column(Text, nullable=True)

    city = relationship("City", back_populates="spots")
    visits = relationship("SpotVisit", back_populates="spot", cascade="all, delete-orphan")
    photos = relationship("Photo", back_populates="spot", cascade="all, delete-orphan")


class SpotVisit(Base):
    __tablename__ = "spot_visits"
    __table_args__ = (UniqueConstraint("user_id", "spot_id", name="uq_spot_visit_user_spot"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    spot_id = Column(Integer, ForeignKey("scenic_spots.id", ondelete="CASCADE"), nullable=False, index=True)
    is_visited = Column(Boolean, default=False, nullable=False)
    visited_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="spot_visits")
    spot = relationship("ScenicSpot", back_populates="visits")


class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    city_id = Column(Integer, ForeignKey("cities.id"), nullable=False)
    address = Column(String(500), nullable=True)
    category = Column(String(50), nullable=True)
    rating = Column(Integer, nullable=True)
    description = Column(Text, nullable=True)
    is_visited = Column(Boolean, default=False)
    visited_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="restaurants")
    city = relationship("City", back_populates="restaurants")
    photos = relationship("Photo", back_populates="restaurant", cascade="all, delete-orphan")


class Photo(Base):
    __tablename__ = "photos"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(500), nullable=False)
    original_name = Column(String(500), nullable=True)
    caption = Column(Text, nullable=True)
    storage_url = Column(String(2000), nullable=True)
    storage_key = Column(String(1000), nullable=True)
    city_id = Column(Integer, ForeignKey("cities.id"), nullable=True)
    spot_id = Column(Integer, ForeignKey("scenic_spots.id"), nullable=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id"), nullable=True)
    taken_at = Column(DateTime, nullable=True)
    uploaded_at = Column(DateTime, default=utc_now, nullable=False)

    user = relationship("User", back_populates="photos")
    city = relationship("City", back_populates="photos")
    spot = relationship("ScenicSpot", back_populates="photos")
    restaurant = relationship("Restaurant", back_populates="photos")
