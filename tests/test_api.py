import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend import main, storage
from backend.database import Base, get_db
from backend.models import City, Province, ScenicSpot


class TravelTrackerApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        root = Path(cls.temp_dir.name)
        cls.test_engine = create_engine(
            f"sqlite:///{(root / 'test.db').as_posix()}",
            connect_args={"check_same_thread": False},
        )
        cls.TestSession = sessionmaker(
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
            bind=cls.test_engine,
        )
        Base.metadata.create_all(bind=cls.test_engine)

        with cls.TestSession() as db:
            province = Province(name="测试省", code="99")
            db.add(province)
            db.flush()
            city = City(
                name="测试市",
                code="990100",
                province_id=province.id,
                lat=30.0,
                lng=120.0,
            )
            db.add(city)
            db.flush()
            db.add(ScenicSpot(name="测试景区", city_id=city.id, level="5A"))
            db.commit()

        def override_db():
            db = cls.TestSession()
            try:
                yield db
            finally:
                db.close()

        main.app.dependency_overrides[get_db] = override_db
        cls.original_upload_dir = storage.UPLOAD_DIR
        storage.UPLOAD_DIR = root / "uploads"
        storage.UPLOAD_DIR.mkdir()
        cls.client = TestClient(main.app)
        response = cls.client.post(
            "/api/auth/register",
            json={
                "email": "Owner@Example.COM",
                "password": "Correct-Horse-Battery-Staple",
                "display_name": "Owner",
            },
        )
        if response.status_code != 201:
            raise AssertionError(response.text)
        if response.json()["user"]["email"] != "owner@example.com":
            raise AssertionError(response.text)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        main.app.dependency_overrides.clear()
        storage.UPLOAD_DIR = cls.original_upload_dir
        cls.test_engine.dispose()
        cls.temp_dir.cleanup()

    def test_health_is_public_but_data_requires_login(self):
        anonymous = TestClient(main.app)
        self.assertEqual(anonymous.get("/api/health").status_code, 200)
        self.assertEqual(anonymous.get("/api/stats").status_code, 401)
        anonymous.close()

    def test_auth_login_logout(self):
        client = TestClient(main.app)
        bad = client.post(
            "/api/auth/login",
            json={
                "email": "owner@example.com",
                "password": "correct-horse-battery-staple",
            },
        )
        self.assertEqual(bad.status_code, 401)
        good = client.post(
            "/api/auth/login",
            json={
                "email": "OWNER@example.com",
                "password": "Correct-Horse-Battery-Staple",
            },
        )
        self.assertEqual(good.status_code, 200)
        self.assertEqual(client.get("/api/auth/me").json()["user"]["display_name"], "Owner")
        self.assertEqual(client.post("/api/auth/logout").status_code, 200)
        self.assertEqual(client.get("/api/auth/me").status_code, 401)
        client.close()

    def test_registration_rejects_email_with_different_case(self):
        response = self.client.post(
            "/api/auth/register",
            json={
                "email": "OWNER@EXAMPLE.COM",
                "password": "another-secure-password",
                "display_name": "Duplicate",
            },
        )
        self.assertEqual(response.status_code, 409)

    def test_health_and_stats(self):
        health = self.client.get("/api/health").json()
        self.assertEqual(health["status"], "ok")
        stats = self.client.get("/api/stats").json()
        self.assertEqual(stats["total_cities"], 1)
        self.assertEqual(stats["total_spots"], 1)

    def test_accounts_have_isolated_visits(self):
        city_id = self.client.get("/api/cities").json()[0]["id"]
        self.client.put(f"/api/cities/{city_id}/visit")

        other = TestClient(main.app)
        response = other.post(
            "/api/auth/register",
            json={
                "email": "other@example.com",
                "password": "another-secure-password",
                "display_name": "Other",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        other_city = other.get("/api/cities").json()[0]
        self.assertFalse(other_city["is_visited"])
        self.assertTrue(self.client.get("/api/cities").json()[0]["is_visited"])
        other.close()

    def test_spot_visit_also_marks_city_for_current_user(self):
        spot_id = self.client.get("/api/spots").json()[0]["id"]
        response = self.client.put(f"/api/spots/{spot_id}/visit")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["is_visited"])
        city = self.client.get("/api/cities").json()[0]
        self.assertTrue(city["is_visited"])

    def test_restaurant_validation(self):
        city_id = self.client.get("/api/cities").json()[0]["id"]
        bad_rating = self.client.post(
            "/api/restaurants", json={"name": "餐厅", "city_id": city_id, "rating": 6}
        )
        self.assertEqual(bad_rating.status_code, 422)
        blank_name = self.client.post(
            "/api/restaurants", json={"name": "   ", "city_id": city_id}
        )
        self.assertEqual(blank_name.status_code, 422)

    def test_photo_upload_content_and_delete(self):
        city_id = self.client.get("/api/cities").json()[0]["id"]
        png = b"\x89PNG\r\n\x1a\n" + b"test-image"
        response = self.client.post(
            "/api/photos",
            data={"city_id": city_id, "caption": "测试照片"},
            files={"file": ("photo.png", png, "image/png")},
        )
        self.assertEqual(response.status_code, 200, response.text)
        photo = response.json()
        self.assertTrue((storage.UPLOAD_DIR / photo["filename"]).exists())
        self.assertEqual(self.client.get("/api/photos").json()[0]["caption"], "测试照片")
        self.assertEqual(self.client.get(photo["url"]).content, png)
        self.assertEqual(self.client.delete(f"/api/photos/{photo['id']}").status_code, 200)
        self.assertFalse((storage.UPLOAD_DIR / photo["filename"]).exists())

    def test_photo_requires_a_real_target(self):
        png = b"\x89PNG\r\n\x1a\n" + b"test-image"
        response = self.client.post(
            "/api/photos", files={"file": ("photo.png", png, "image/png")}
        )
        self.assertEqual(response.status_code, 400)

    def test_photo_rejects_mismatched_content(self):
        city_id = self.client.get("/api/cities").json()[0]["id"]
        fake_png = b"GIF89a" + b"not-a-png"
        response = self.client.post(
            "/api/photos",
            data={"city_id": city_id},
            files={"file": ("photo.png", fake_png, "image/png")},
        )
        self.assertEqual(response.status_code, 400)

    def test_spot_photo_is_returned_in_city_detail(self):
        city_id = self.client.get("/api/cities").json()[0]["id"]
        spot_id = self.client.get("/api/spots").json()[0]["id"]
        png = b"\x89PNG\r\n\x1a\n" + b"spot-image"
        response = self.client.post(
            "/api/photos",
            data={"city_id": city_id, "spot_id": spot_id},
            files={"file": ("spot.png", png, "image/png")},
        )
        self.assertEqual(response.status_code, 200, response.text)
        photo_id = response.json()["id"]
        city = self.client.get(f"/api/cities/{city_id}").json()
        spot = next(item for item in city["spots"] if item["id"] == spot_id)
        self.assertEqual(spot["photo_count"], 1)
        self.assertEqual(spot["photos"][0]["id"], photo_id)
        self.client.delete(f"/api/photos/{photo_id}")

    def test_frontend_contains_account_screen_and_local_map_assets(self):
        html = self.client.get("/").text
        self.assertIn("/static/vendor/d3.v7.8.5.min.js", html)
        self.assertIn("/static/data/china-100000-full.json", html)
        self.assertIn("authScreen", html)
        self.assertIn("sidebarToggle", html)


if __name__ == "__main__":
    unittest.main()
