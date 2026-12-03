"""Integration checks against an isolated schema in a PostgreSQL test database."""
from base64 import b64encode
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
import os
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from PIL import Image
from openpyxl import load_workbook
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import PASSWORD_HASHER, now
from app.db.models import Account, AuthSession, Payment, Screenshot, Surveillance
from app.db.session import get_db
from app.main import app

ORIGIN = "http://localhost:5173"


@pytest.fixture
def database(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a disposable PostgreSQL test database.")
    schema = "pp_test_" + uuid4().hex
    base = create_engine(url)
    with base.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})

    def sessions():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("JWT_SECRET", token_urlsafe(48))
    monkeypatch.setenv("APP_ORIGINS", f'["{ORIGIN}"]')
    get_settings.cache_clear()
    app.dependency_overrides[get_db] = sessions
    try:
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        yield engine
    finally:
        app.dependency_overrides.pop(get_db, None)
        get_settings.cache_clear()
        engine.dispose()
        with base.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        base.dispose()


def test_role_ownership_and_revocation(database):
    secret = token_urlsafe(24)
    with Session(database) as db:
        admin = Account(login_id="ADMIN", full_name="Integration Admin", email="admin@example.com",
                        role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        db.add(admin)
        db.commit()

    headers = {"Origin": ORIGIN}
    with TestClient(app, headers=headers) as admin_client, TestClient(app, headers=headers) as assessor_client:
        assert assessor_client.get("/api/v1/surveillance").status_code == 401
        assert admin_client.post("/api/v1/auth/login", headers={"Origin": "https://example.com"},
                                 json={"login_id": "ADMIN", "password": secret}).status_code == 403
        assert admin_client.post("/api/v1/auth/login", json={"login_id": "admin", "password": secret}).status_code == 200
        assert admin_client.post("/api/v1/auth/login", json={"login_id": " ADMIN@EXAMPLE.COM ", "password": secret}).status_code == 200
        assessor_payload = {"full_name": "Test Assessor", "assessor_id": "assessor-a", "email": "assessor@example.com",
                            "phone": "+919000000001", "active": True, "password": secret}
        created = admin_client.post("/api/v1/assessors", json=assessor_payload)
        assert created.status_code == 201
        first_id = created.json()["id"]
        assert "password_hash" not in created.json() and "password" not in created.json()
        assert admin_client.post("/api/v1/assessors", json={**assessor_payload, "assessor_id": "ASSESSOR-A"}).status_code == 409
        assert admin_client.post("/api/v1/assessors", json={**assessor_payload, "assessor_id": "assessor-b"}).status_code == 409
        second = admin_client.post("/api/v1/assessors", json={**assessor_payload, "assessor_id": "assessor-b", "email": "other@example.com"})
        assert second.status_code == 201
        second_id = second.json()["id"]
        assert assessor_client.post("/api/v1/auth/login", json={"email": "assessor@example.com", "password": "wrong-password"}).status_code == 401

        with Session(database, expire_on_commit=False) as db:
            accounts = list(db.scalars(select(Account).where(Account.role == "assessor").order_by(Account.login_id)))
            assert all(account.password_hash.startswith("$argon2id$") for account in accounts)
            rows = [Surveillance(assessor_id=account.id, zed_id=f"ZED-{index}", company="Test company",
                                 date=date.today(), status="Open") for index, account in enumerate(accounts)]
            payments = [Payment(assessor_id=account.id, amount=Decimal("100"), reference=f"PAY-{index}",
                                date=date.today(), status="Paid") for index, account in enumerate(accounts)]
            db.add_all(rows + payments)
            db.flush()
            images = [Screenshot(surveillance_id=row.id, content_type="image/png", content=f"test bytes {index}".encode())
                      for index, row in enumerate(rows)]
            db.add_all(images)
            db.commit()

        login = assessor_client.post("/api/v1/auth/login", json={"email": " ASSESSOR@Example.com ", "password": secret})
        assert login.status_code == 200
        assert "HttpOnly" in login.headers["set-cookie"] and "SameSite=strict" in login.headers["set-cookie"]
        assert assessor_client.get("/api/v1/assessors").status_code == 403
        for admin_path in ("projects", "invoices", "activity", "dashboard"):
            assert assessor_client.get(f"/api/v1/{admin_path}").status_code == 403
            assert admin_client.get(f"/api/v1/{admin_path}").status_code == 200
        assert assessor_client.post("/api/v1/assessors", json=assessor_payload).status_code == 403
        for path, resources in (("surveillance", rows), ("payments", payments), ("screenshots", images)):
            own_path, other_path = [f"/api/v1/{path}/{row.id}" for row in resources]
            assert assessor_client.get(own_path).status_code == 200
            assert assessor_client.get(other_path).status_code == 404
            assert admin_client.get(other_path).status_code == 200
            if path != "screenshots":
                listing = assessor_client.get(f"/api/v1/{path}", params={"assessor_id": second_id})
                assert [row["assessor_id"] for row in listing.json()] == [first_id]
                assert len(admin_client.get(f"/api/v1/{path}").json()) == 2

        old_token = assessor_client.cookies.get("pp_session")
        assert assessor_client.post("/api/v1/auth/logout").status_code == 204
        assessor_client.cookies.set("pp_session", old_token)
        assert assessor_client.get("/api/v1/auth/me").status_code == 401
        assessor_client.cookies.clear()
        assert assessor_client.post("/api/v1/auth/login", json={"login_id": "assessor-a", "password": secret}).status_code == 200
        with Session(database) as db:
            account = db.scalar(select(Account).where(Account.login_id == "ASSESSOR-A"))
            server_session = db.scalar(select(AuthSession).where(AuthSession.account_id == account.id))
            server_session.expires_at = now() - timedelta(seconds=1)
            db.commit()
        assert assessor_client.get("/api/v1/auth/me").status_code == 401
        assert assessor_client.post("/api/v1/auth/login", json={"login_id": "assessor-a", "password": secret}).status_code == 200
        assert admin_client.patch(f"/api/v1/assessors/{first_id}/status", json={"active": False}).status_code == 200
        assert assessor_client.get("/api/v1/auth/me").status_code == 401
        assert assessor_client.post("/api/v1/auth/login", json={"login_id": "assessor-a", "password": secret}).status_code == 401


def test_assessor_signup_can_sign_in_immediately(database):
    password = token_urlsafe(24)
    with Session(database) as db:
        db.add(Account(login_id="ADMIN", full_name="Integration Admin", email="admin@example.com",
                       role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(password)))
        db.commit()

    payload = {"full_name": "Applicant", "email": "applicant@example.com", "password": password}
    with TestClient(app, headers={"Origin": ORIGIN}) as applicant, TestClient(app, headers={"Origin": ORIGIN}) as admin:
        assert applicant.post("/api/v1/auth/register", json={**payload, "role": "administrator"}).status_code == 422
        assert applicant.post("/api/v1/auth/register", json={**payload, "email": "ADMIN@example.com"}).status_code == 409
        receipt = applicant.post("/api/v1/auth/register", json=payload)
        assert receipt.status_code == 201
        login = {"email": payload["email"], "password": password}
        session = applicant.post("/api/v1/auth/login", json=login)
        assert session.status_code == 200 and session.json()["user"]["role"] == "assessor"
        assert applicant.get("/api/v1/assessors").status_code == 403
        assert applicant.post("/api/v1/auth/register", json={**payload, "email": "APPLICANT@example.com"}).status_code == 409
        assert admin.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": password}).status_code == 200
        account = admin.get("/api/v1/assessors").json()[0]
        assert account["active"] and not account["registration_pending"]
        assert account["phone"] is None and account["login_id"] == receipt.json()["login_id"]
        assert admin.patch(f"/api/v1/assessors/{account['id']}/status", json={"active": False}).status_code == 200
        assert applicant.get("/api/v1/auth/me").status_code == 401
        assert applicant.post("/api/v1/auth/register", json=payload).status_code == 409


def test_signup_upgrade_activates_pending_without_reactivating_disabled_accounts(database):
    password_hash = PASSWORD_HASHER.hash(token_urlsafe(24))
    with Session(database, expire_on_commit=False) as db:
        accounts = [
            Account(login_id=login, full_name=login, email=email, role="assessor",
                    active=active, registration_pending=pending, password_hash=password_hash)
            for login, email, active, pending in (
                ("PENDING", "pending@example.com", False, True),
                ("DISABLED", "disabled@example.com", False, False),
                ("CONFLICT", "DISABLED@example.com", False, True),
                ("ACTIVE", "active@example.com", True, False),
            )
        ]
        db.add_all(accounts)
        db.commit()

    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with database.begin() as connection:
        config.attributes["connection"] = connection
        # The new revision changes account data only.
        command.stamp(config, "0011_workspace_controls")
        command.upgrade(config, "head")

    with Session(database) as db:
        actual = {account.login_id: (account.active, account.registration_pending) for account in db.scalars(select(Account))}
    assert actual == {
        "PENDING": (True, False), "DISABLED": (False, False),
        "CONFLICT": (False, False), "ACTIVE": (True, False),
    }


def test_surveillance_intake_saves_original_and_rolls_back_duplicates(database):
    secret = token_urlsafe(24)
    with Session(database) as db:
        db.add(Account(login_id="ADMIN", full_name="Integration Admin", email="admin@example.com",
                       role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(secret)))
        db.commit()

    original = BytesIO()
    Image.new("RGB", (3, 3), "green").save(original, format="PNG")
    with TestClient(app, headers={"Origin": ORIGIN}) as admin, TestClient(app, headers={"Origin": ORIGIN}) as assessor:
        assert admin.post("/api/v1/auth/login", json={"login_id": "ADMIN", "password": secret}).status_code == 200
        new_assessor = admin.post("/api/v1/assessors", json={"assessor_id": "A-01", "full_name": "Test Assessor",
            "email": "assessor@example.com", "phone": "+919000000001", "active": True, "password": secret})
        assert new_assessor.status_code == 201
        assert assessor.post("/api/v1/auth/login", json={"login_id": "A-01", "password": secret}).status_code == 200

        fields = {"assessor_id": new_assessor.json()["id"], "zed_id": "ZED-2026-1", "company": "Test Company",
                  "location": "Pune", "surveillance_date": "2026-11-20", "completion_status": "completed",
                  "screenshot_base64": b64encode(original.getvalue()).decode()}
        endpoint = "/api/v1/surveillance"
        assert assessor.post(endpoint, json=fields).status_code == 403
        invalid = admin.post(endpoint, json={**fields, "screenshot_base64": "bm90IGFuIGltYWdl"})
        assert invalid.status_code == 422
        created = admin.post(endpoint, json=fields)
        assert created.status_code == 201
        record = created.json()
        assert record["verification_status"] == "pending"
        assert record["uploaded_at"] and record["original_screenshot_id"] in record["screenshots"]

        different_image = BytesIO()
        Image.new("RGB", (3, 3), "blue").save(different_image, format="PNG")
        duplicate_id = admin.post(endpoint, json={**fields, "zed_id": "  zed/2026-1 ",
                                  "screenshot_base64": b64encode(different_image.getvalue()).decode()})
        assert duplicate_id.status_code == 409
        duplicate_details = duplicate_id.json()["detail"]
        assert duplicate_details["code"] == "duplicate_zed_ids"
        assert duplicate_details["checks"][0]["original"]["verification_status"] == "pending"
        duplicate_file = admin.post(endpoint, json={**fields, "zed_id": "ZED-2026-2"})
        assert duplicate_file.status_code == 409
        assert duplicate_file.json()["detail"]["code"] == "duplicate_screenshot"
        assert [row["id"] for row in assessor.get(endpoint).json()] == [record["id"]]
        image = assessor.get(f"/api/v1/screenshots/{record['original_screenshot_id']}")
        assert image.status_code == 200 and image.content == original.getvalue()
        assert sum(entry["action"] == "surveillance.created" for entry in admin.get("/api/v1/activity").json()) == 1
        logs = admin.get("/api/v1/workspace/duplicates").json()
        assert {entry["action"] for entry in logs} == {"surveillance.duplicate_screenshot", "surveillance.duplicate_ids"}
        assert all(entry["count"] == 1 and entry["actor_id"] == "ADMIN" for entry in logs)
        assert len(admin.get("/api/v1/workspace/duplicates?kind=screenshot").json()) == 1
        assert image.headers["cache-control"] == "no-store" and image.headers["x-content-type-options"] == "nosniff"


def test_assessor_directory_profile_and_filtered_excel(database):
    secret = token_urlsafe(24)
    with Session(database) as db:
        db.add(Account(login_id="ADMIN", full_name="Integration Admin", email="admin@example.com",
                       role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(secret)))
        db.commit()

    with TestClient(app, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/login", json={"login_id": "ADMIN", "password": secret}).status_code == 200
        payload = {"assessor_id": "north-01", "full_name": "Test Assessor", "email": "assessor@example.com",
                   "phone": "+919000000001", "active": True, "password": secret}
        response = client.post("/api/v1/assessors", json=payload)
        assert response.status_code == 201
        assessor_id = response.json()["id"]
        endpoint = f"/api/v1/assessors/{assessor_id}"
        edited = client.patch(endpoint, json={"assessor_id": "north-02", "full_name": "Edited Assessor",
                                              "email": payload["email"], "phone": payload["phone"]})
        assert edited.status_code == 200 and edited.json()["login_id"] == "NORTH-02"

        project = client.post("/api/v1/projects", json={"project_code": "AUD-01", "name": "North audit",
                                                        "client_name": "Test Company", "status": "active"}).json()
        assert client.post(f"{endpoint}/projects", json={"project_id": project["id"]}).status_code == 201
        assert client.post(f"{endpoint}/projects", json={"project_id": project["id"]}).status_code == 409

        from uuid import UUID
        with Session(database, expire_on_commit=False) as db:
            owner = UUID(assessor_id)
            full = Surveillance(assessor_id=owner, zed_id="ZED-FULL", company="=1+1", location="Pune",
                                date=date(2026, 11, 24), status="completed", outcome="full")
            nc = Surveillance(assessor_id=owner, zed_id="ZED-NC", company="Other", location="Mumbai",
                              date=date(2026, 11, 25), status="completed", outcome="nc")
            db.add_all([full, nc, Payment(assessor_id=owner, reference="PENDING-01", amount=Decimal("42.50"),
                                         currency="INR", date=date(2026, 11, 24), status="pending")])
            db.flush()
            screenshot = Screenshot(surveillance_id=full.id, content_type="image/png", content=b"profile fixture")
            db.add(screenshot)
            db.commit()

        assert client.patch(f"{endpoint}/surveillance/{full.id}/project", json={"project_id": project["id"]}).status_code == 200
        directory = client.get("/api/v1/assessors", params={"search": "north-02"}).json()
        assert len(directory) == 1 and directory[0]["total_zed_ids"] == 2
        assert directory[0]["full_completed"] == directory[0]["nc_count"] == 1
        assert directory[0]["outstanding"] == [{"currency": "INR", "amount": "42.50"}]
        assert client.get("/api/v1/assessors", params={"search": "Edited"}).json()[0]["id"] == assessor_id

        params = {"project": project["id"], "start": "2026-11-24", "end": "2026-11-24", "location": "Pune", "completion": "completed"}
        profile = client.get(endpoint, params=params)
        assert profile.status_code == 200
        details = profile.json()
        assert details["locations"] == ["Pune"] and details["totals"]["completed_zed_ids"] == 1
        assert details["surveillance"][0]["screenshots"] == [str(screenshot.id)]
        assert details["surveillance"][0]["project_name"] == "North audit"
        assert details["payments"] == []  # The outstanding entry has no project link.
        assert details["assessor"]["outstanding"] == directory[0]["outstanding"]

        downloaded = client.get(f"{endpoint}/report.xlsx", params=params)
        assert downloaded.status_code == 200
        with BytesIO(downloaded.content) as data:
            workbook = load_workbook(data, read_only=True)
            assert workbook.sheetnames == ["Assessor", "Outstanding balance", "Surveillance", "Screenshots", "Audit projects", "Payments"]
            rows = list(workbook["Surveillance"].rows)
            assert len(rows) == 2 and rows[1][1].value == "ZED-FULL"
            assert rows[1][2].value == "=1+1" and rows[1][2].data_type == "s"
            workbook.close()



def test_ocr_preview_and_confirmation_use_real_images_and_assessor_ownership(database, tmp_path):
    from PIL import ImageDraw, ImageFont
    from sqlalchemy import func

    from app.core.zed_ocr import recognize
    from app.core.zed_ocr_engine import OcrUnavailable
    from app.db.models import ActivityLog, Assessor

    image = Image.new("RGB", (1100, 275), "white")
    draw = ImageDraw.Draw(image)
    for font_name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(font_name, 35)
            break
        except OSError:
            continue
    else:
        font = ImageFont.load_default(size=35)
    for y, cells in [
        (20, ("ZED ID", "Location", "Surveillance Date", "Status")),
        (95, ("ZED-10231", "Aurangabad", "24/11/2026", "Full")),
        (170, ("ZED-10232", "Pune", "25/11/2026", "NC")),
    ]:
        for x, cell in zip((30, 265, 515, 890), cells):
            draw.text((x, y), cell, fill="black", font=font)
    output = BytesIO()
    image.save(output, "PNG")
    original = output.getvalue()
    try:
        recognized = recognize(original, get_settings())
    except OcrUnavailable:
        pytest.skip("Install Tesseract or enable English Windows OCR to run the real OCR integration test.")
    assert [(row["zed_id"], row["location"], row["date"], row["outcome"]) for row in recognized] == [
        ("ZED-10231", "Aurangabad", "2026-11-24", "full"), ("ZED-10232", "Pune", "2026-11-25", "nc"),
    ]

    password = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        accounts = [Account(login_id=login_id, full_name=login_id, email=f"{login_id.lower()}@example.com",
                            role=role, active=True,
                            password_hash=PASSWORD_HASHER.hash(password))
                    for login_id, role in [("OCR-ADMIN", "administrator"), ("OCR-OWNER", "assessor"), ("OCR-OTHER", "assessor")]]
        db.add_all(accounts)
        db.flush()
        db.add_all(Assessor(user_id=account.id) for account in accounts[1:])
        db.commit()

    image_fields = {"screenshot_base64": b64encode(original).decode()}
    invalid_image = {"screenshot_base64": b64encode(b"plain text").decode()}
    prefix = "/api/v1/surveillance/ocr"
    with TestClient(app, headers={"Origin": ORIGIN}) as owner, TestClient(app, headers={"Origin": ORIGIN}) as other, \
         TestClient(app, headers={"Origin": ORIGIN}) as admin:
        assert owner.post(f"{prefix}/preview", json=image_fields).status_code == 401
        for client, account in zip((admin, owner, other), accounts):
            assert client.post("/api/v1/auth/login", json={"login_id": account.login_id, "password": password}).status_code == 200
        assert admin.post(f"{prefix}/preview", json=image_fields).status_code == 403
        assert owner.post(f"{prefix}/preview", json=invalid_image).status_code == 422
        preview = owner.post(f"{prefix}/preview", json=image_fields)
        assert preview.status_code == 200, preview.json()
        data = preview.json()
        assert data["assessor_id"] == accounts[1].login_id
        rows = [{key: value for key, value in row.items() if key != "confidence"} for row in data["rows"]]
        payload = {**image_fields, "review_ticket": data["review_ticket"], "verified": True, "rows": rows}
        with Session(database) as db:
            assert db.scalar(select(func.count()).select_from(Surveillance)) == 0
            assert db.scalar(select(func.count()).select_from(Screenshot)) == 0
        assert owner.post(f"{prefix}/confirm", json={**payload, "verified": False}).status_code == 422
        assert owner.post(f"{prefix}/confirm", json={**payload, "assessor_id": str(accounts[2].id)}).status_code == 422
        assert other.post(f"{prefix}/confirm", json=payload).status_code == 422
        changed_bytes = BytesIO()
        image.save(changed_bytes, "JPEG")
        assert owner.post(f"{prefix}/confirm", json={**payload, "screenshot_base64": b64encode(changed_bytes.getvalue()).decode()}).status_code == 422
        saved = owner.post(f"{prefix}/confirm", json=payload)
        assert saved.status_code == 201, saved.json()
        persisted = saved.json()
        assert len(persisted["record_ids"]) == 2
        screenshot_id = persisted["screenshot_id"]
        for record_id in persisted["record_ids"]:
            path = f"/api/v1/surveillance/{record_id}"
            record = owner.get(path).json()
            assert record["assessor_id"] == str(accounts[1].id)
            assert record["verification_status"] == "verified"
            assert record["company"] is None
            assert record["original_screenshot_id"] == screenshot_id
            assert record["screenshots"] == [screenshot_id]
            assert other.get(path).status_code == 404
            assert admin.get(path).status_code == 200
        assert owner.get(f"/api/v1/screenshots/{screenshot_id}").content == original
        assert other.get(f"/api/v1/screenshots/{screenshot_id}").status_code == 404

        renamed = tmp_path / "renamed-original.png"
        renamed.write_bytes(original)
        renamed_fields = {"screenshot_base64": b64encode(renamed.read_bytes()).decode()}
        duplicate_image = owner.post(f"{prefix}/preview", json=renamed_fields)
        assert duplicate_image.status_code == 409
        assert duplicate_image.json()["detail"]["code"] == "duplicate_screenshot"
        assert duplicate_image.json()["detail"]["uploaded_at"]
        assert other.post(f"{prefix}/preview", json=renamed_fields).json()["detail"]["uploaded_at"] is None
        assert owner.post(f"{prefix}/confirm", json=payload).status_code == 409

        probe = {"zed_ids": ["ZED 10231", " zed–10232  ", "010231", "10231", "ZED/10231", "  "]}
        checked = owner.post(f"{prefix}/check", json=probe)
        assert [row["status"] for row in checked.json()] == ["duplicate", "duplicate", "available", "available", "duplicate", "blank"]
        assert checked.json()[0]["original"]["record_id"] == persisted["record_ids"][0]
        assert checked.json()[0]["original"]["uploaded_at"]
        assert checked.json()[0]["original"]["verification_status"] == "verified"
        assert admin.post(f"{prefix}/check", json=probe).json() == checked.json()
        other_checks = other.post(f"{prefix}/check", json=probe).json()
        assert other_checks[0]["status"] == "duplicate" and all(row["original"] is None for row in other_checks)

        cropped = image.crop((18, 7, 1080, 245))
        cropped_bytes = BytesIO()
        cropped.save(cropped_bytes, "PNG")
        cropped_fields = {"screenshot_base64": b64encode(cropped_bytes.getvalue()).decode()}
        cropped_preview = owner.post(f"{prefix}/preview", json=cropped_fields)
        assert cropped_preview.status_code == 200, cropped_preview.json()
        cropped_data = cropped_preview.json()
        assert [row["status"] for row in cropped_data["duplicate_checks"]] == ["duplicate", "duplicate"]

        cropped_rows = [{key: value for key, value in row.items() if key != "confidence"} for row in cropped_data["rows"]]
        crop_confirm = {**cropped_fields, "review_ticket": cropped_data["review_ticket"], "verified": True, "rows": cropped_rows}
        assert owner.post(f"{prefix}/confirm", json=crop_confirm).status_code == 409

        modified = cropped.copy()
        modified_draw = ImageDraw.Draw(modified)
        modified_draw.rectangle((0, 155, 240, 220), fill="white")
        modified_draw.text((12, 163), "ZED-10233", fill="black", font=font)
        mixed_bytes = BytesIO()
        modified.save(mixed_bytes, "PNG")
        mixed_fields = {"screenshot_base64": b64encode(mixed_bytes.getvalue()).decode()}
        mixed_preview = owner.post(f"{prefix}/preview", json=mixed_fields)
        assert mixed_preview.status_code == 200, mixed_preview.json()
        mixed_data = mixed_preview.json()
        assert [row["status"] for row in mixed_data["duplicate_checks"]] == ["duplicate", "available"]
        mixed_rows = [{key: value for key, value in row.items() if key != "confidence"} for row in mixed_data["rows"]]
        mixed_rows.append({**mixed_rows[1], "zed_id": "zed / 10233", "candidate": None})
        live_check = owner.post(f"{prefix}/check", json={"zed_ids": [row["zed_id"] for row in mixed_rows]})
        assert [row["status"] for row in live_check.json()] == ["duplicate", "available", "repeat"]
        mixed_saved = owner.post(f"{prefix}/confirm", json={**mixed_fields, "review_ticket": mixed_data["review_ticket"],
                                 "verified": True, "rows": mixed_rows})
        assert mixed_saved.status_code == 201, mixed_saved.json()
        mixed = mixed_saved.json()
        assert len(mixed["record_ids"]) == 1
        assert [entry["status"] for entry in mixed["skipped"]] == ["duplicate", "repeat"]
        assert owner.get(f"/api/v1/surveillance/{mixed['record_ids'][0]}").json()["zed_id"] == "ZED-10233"
        assert owner.get(f"/api/v1/screenshots/{mixed['screenshot_id']}").content == mixed_bytes.getvalue()
        assert admin.get(f"/api/v1/assessors/{accounts[1].id}/report.xlsx").status_code == 200
        with Session(database) as db:
            assert db.scalar(select(func.count()).select_from(Screenshot)) == 2
            assert db.scalar(select(func.count()).select_from(Surveillance)) == 3
            assert db.scalar(select(func.count()).select_from(ActivityLog).where(ActivityLog.action == "surveillance.ocr_confirmed")) == 3




@pytest.mark.parametrize("identical", [True, False], ids=["same-screenshot", "overlapping-zed-ids"])
def test_concurrent_ocr_confirmations_obey_both_unique_keys(database, monkeypatch, identical):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.api.v1.routes import ocr
    from app.db.models import ActivityLog, Assessor, SurveillanceScreenshot

    password = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        accounts = [Account(login_id=f"RACE-{index}", full_name=f"Assessor {index}",
                            email=f"race-{index}@example.com", role="assessor", active=True,
                            password_hash=PASSWORD_HASHER.hash(password))
                    for index in range(2)]
        db.add_all(accounts)
        db.flush()
        db.add_all(Assessor(user_id=account.id) for account in accounts)
        db.commit()

    monkeypatch.setattr(ocr, "recognize", lambda *_: [])
    original_insert = ocr.insert
    both_ready = Barrier(2)

    def concurrent_insert(*args, **kwargs):
        both_ready.wait(timeout=10)
        return original_insert(*args, **kwargs)

    monkeypatch.setattr(ocr, "insert", concurrent_insert)
    prefix = "/api/v1/surveillance/ocr"
    sides = [["ZED-801"], ["ZED-802"]] if identical else [
        ["ZED 801", "ZED-802"], ["zed/801", "ZED-803"],
    ]
    clients = [TestClient(app, headers={"Origin": ORIGIN}) for _ in accounts]
    payloads = []
    try:
        for index, client in enumerate(clients):
            assert client.post("/api/v1/auth/login", json={"login_id": accounts[index].login_id, "password": password}).status_code == 200
            data = BytesIO()
            Image.new("RGB", (200, 80), "white" if identical or index == 0 else "black").save(data, "PNG")
            image = {"screenshot_base64": b64encode(data.getvalue()).decode()}
            preview = client.post(f"{prefix}/preview", json=image)
            assert preview.status_code == 200, preview.json()
            payloads.append({**image, "review_ticket": preview.json()["review_ticket"], "verified": True, "rows": [
                {"zed_id": zed_id, "location": "Pune", "date": "2026-11-24", "completion_status": "completed", "outcome": "full"}
                for zed_id in sides[index]
            ]})
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(client.post, f"{prefix}/confirm", json=payload)
                       for client, payload in zip(clients, payloads, strict=True)]
            responses = [future.result(timeout=25) for future in futures]
        if identical:
            assert sorted(response.status_code for response in responses) == [201, 409]
            rejected = next(response.json()["detail"] for response in responses if response.status_code == 409)
            assert rejected["code"] == "duplicate_screenshot" and rejected["uploaded_at"] is None
        else:
            assert [response.status_code for response in responses] == [201, 201]
            skipped = [entry for response in responses for entry in response.json()["skipped"]]
            assert len(skipped) == 1
            assert skipped[0] == {"zed_id": "ZED-801", "status": "duplicate", "original": None}
    finally:
        for client in clients:
            client.close()

    with Session(database) as db:
        expected_records = 1 if identical else 3
        records = db.scalars(select(Surveillance)).all()
        assert len(records) == expected_records
        assert len(db.scalars(select(Screenshot)).all()) == (1 if identical else 2)
        assert len(db.scalars(select(SurveillanceScreenshot)).all()) == expected_records
        assert len(db.scalars(select(ActivityLog).where(ActivityLog.action == "surveillance.ocr_confirmed")).all()) == expected_records
        if not identical:
            assert {record.zed_id_key for record in records} == {"ZED-801", "ZED-802", "ZED-803"}



def test_surveillance_management_filters_edits_and_audit_log(database):
    from app.db.models import ActivityLog, Assessor, SurveillanceScreenshot

    secret = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        administrator = Account(login_id="MANAGER", full_name="Records Manager", email="manager@example.com",
                                role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        owner = Account(login_id="PUNE-12", full_name="Farah Khan", email="farah@example.com",
                        role="assessor", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        other = Account(login_id="MUM-34", full_name="Ajay Rao", email="ajay@example.com",
                        role="assessor", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        db.add_all([administrator, owner, other])
        db.flush()
        db.add_all([Assessor(user_id=owner.id), Assessor(user_id=other.id)])
        db.flush()
        record = Surveillance(assessor_id=owner.id, zed_id="ZED-8001", location="Pune", company="Metro Forge",
                              date=date(2026, 9, 20), status="pending")
        peer = Surveillance(assessor_id=other.id, zed_id="ZED-8002", location="Mumbai",
                            date=date(2026, 9, 21), status="completed", outcome="full")
        earlier = Surveillance(assessor_id=owner.id, zed_id="ZED-8003", location="Pune",
                               date=date(2026, 9, 19), status="completed", outcome="nc")
        db.add_all([record, peer, earlier])
        db.flush()
        original = Screenshot(surveillance_id=record.id, uploaded_by=owner.id, content_type="image/png", content=b"original")
        db.add(original)
        db.flush()
        db.add(SurveillanceScreenshot(record_id=record.id, screenshot_id=original.id))
        db.flush()
        record.original_screenshot_id = original.id
        db.commit()

    endpoint = "/api/v1/surveillance"
    path = f"{endpoint}/{record.id}"
    with TestClient(app, headers={"Origin": ORIGIN}) as admin, TestClient(app, headers={"Origin": ORIGIN}) as assessor:
        for client, account in [(admin, administrator), (assessor, owner)]:
            assert client.post("/api/v1/auth/login", json={"login_id": account.login_id, "password": secret}).status_code == 200

        combined = admin.get(f"{endpoint}/manage").json()
        assert combined["total"] == 3
        assert [row["zed_id"] for row in combined["rows"]] == ["ZED-8002", "ZED-8001", "ZED-8003"]
        assert combined["rows"][1]["assessor_name"] == "Farah Khan"
        assert combined["rows"][1]["assessor_login_id"] == "PUNE-12"
        assert combined["rows"][1]["original_screenshot_id"] == str(original.id)
        paged = admin.get(f"{endpoint}/manage", params={"sort": "assessor_name", "direction": "desc", "limit": 1, "offset": 2}).json()
        assert paged["total"] == 3 and paged["rows"][0]["assessor_name"] == "Ajay Rao"
        for term in ["ZED/8001", "Metro Forge", "Farah", "PUNE-12"]:
            assert str(record.id) in [row["id"] for row in admin.get(f"{endpoint}/manage", params={"search": term}).json()["rows"]]
        filtered = admin.get(f"{endpoint}/manage", params={"assessor_id": owner.id, "location": "pune",
                            "start": "2026-09-19", "end": "2026-09-19", "status": "nc"}).json()
        assert filtered["total"] == 1 and filtered["rows"][0]["id"] == str(earlier.id)
        assert admin.get(f"{endpoint}/manage", params={"status": "unclassified"}).json()["total"] == 1
        assert admin.get(f"{endpoint}/manage", params={"start": "2026-09-21", "end": "2026-09-20"}).status_code == 422
        assert len(admin.get(f"{endpoint}/manage/assessors").json()) == 2

        assert assessor.get(f"{endpoint}/manage").json()["total"] == 2
        assert assessor.get(f"{endpoint}/manage", params={"assessor_id": other.id}).json() == {"rows": [], "total": 0}
        assert assessor.get(f"{endpoint}/manage", params={"search": "Ajay"}).json()["total"] == 0
        assert assessor.get(f"{endpoint}/manage/assessors").status_code == 403
        assert assessor.patch(f"{endpoint}/{peer.id}", json={"outcome": "nc"}).status_code == 404
        assert assessor.patch(path, json={"assessor_id": str(other.id)}).status_code == 422
        assert assessor.patch(path, json={"outcome": "incorrect"}).status_code == 422
        assert assessor.patch(path, json={"outcome": "full"}, headers={"Origin": "https://example.com"}).status_code == 403

        first = assessor.patch(path, json={"outcome": "nc"})
        assert first.status_code == 200 and first.json()["status"] == "completed" and first.json()["outcome"] == "nc"
        assert assessor.patch(path, json={"outcome": "nc"}).status_code == 200
        duplicate = admin.patch(path, json={"zed_id": "zed/8002", "outcome": "full"})
        assert duplicate.status_code == 409 and admin.get(path).json()["outcome"] == "nc"
        edited = admin.patch(path, json={"zed_id": "ZED-8081", "location": "Pimpri", "company": None,
                                        "surveillance_date": "2026-09-22", "outcome": "full"})
        assert edited.status_code == 200
        updated = edited.json()
        assert (updated["zed_id"], updated["location"], updated["company"], updated["date"], updated["outcome"]) == (
            "ZED-8081", "Pimpri", None, "2026-09-22", "full")
        assert updated["original_screenshot_id"] == str(original.id)
        assert admin.get(f"/api/v1/screenshots/{original.id}").content == b"original"
        assert assessor.get("/api/v1/activity").status_code == 403
        audit = [entry for entry in admin.get("/api/v1/activity").json()
                 if entry["action"] == "surveillance.status_changed"]
        assert [(entry["actor"], entry["previous_status"], entry["new_status"]) for entry in audit] == [
            ("Records Manager", "nc", "full"), ("Farah Khan", "pending", "nc"),
        ]
        assert all(entry["entity_id"] == str(record.id) and entry["occurred_at"] for entry in audit)

    with Session(database) as db:
        logs = db.scalars(select(ActivityLog).where(ActivityLog.action == "surveillance.status_changed")
                          .order_by(ActivityLog.occurred_at)).all()
        assert [log.actor_user_id for log in logs] == [owner.id, administrator.id]



def test_audit_project_work_and_assignment_linked_payments(database):
    from app.db.models import Assessor, ProjectAssignment, ProjectWorker, SurveillanceScreenshot

    secret = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        admin = Account(login_id="PROJECT-ADMIN", full_name="Project Admin", email="project-admin@example.com",
                        role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        assessor = Account(login_id="PROJECT-ASSESSOR", full_name="Project Assessor", email="project-assessor@example.com",
                           role="assessor", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        db.add_all([admin, assessor])
        db.flush()
        db.add(Assessor(user_id=assessor.id))
        db.commit()

    projects = "/api/v1/projects"
    payments = "/api/v1/payments"
    with TestClient(app, headers={"Origin": ORIGIN}) as manager, TestClient(app, headers={"Origin": ORIGIN}) as worker:
        for client, account in ((manager, admin), (worker, assessor)):
            assert client.post("/api/v1/auth/login", json={"login_id": account.login_id, "password": secret}).status_code == 200
        data = {"name": "November fulfilment audit", "client_name": "Flipkart", "project_type": "Warehouse QA",
                "description": "Check outbound orders", "start_date": "2026-11-01", "end_date": "2026-11-30",
                "payment_rate": "75.00", "total_amount": "1500.00", "target_units": 20, "status": "in_progress",
                "assessor_ids": [str(assessor.id)], "new_workers": ["Field Worker"]}
        assert worker.post(projects, json=data).status_code == 403
        assert manager.post(projects, json={**data, "end_date": "2026-10-30"}).status_code == 422
        created = manager.post(projects, json=data)
        assert created.status_code == 201, created.json()
        saved = created.json()
        assert saved["project_type"] == "Warehouse QA" and saved["status"] == "in_progress"
        assert saved["payment_rate"] == "75.00" and saved["total_amount"] == "1500.00"
        assert manager.get(projects, params={"search": "warehouse"}).json()[0]["id"] == saved["id"]
        options = manager.get(f"{projects}/options").json()
        assert {"Warehouse QA", "ZED Surveillance", "Flipkart Audit"}.issubset(options["project_types"])
        assert options["workers"][0]["full_name"] == "Field Worker"
        assert worker.get(f"{projects}/options").status_code == 403

        path = f"{projects}/{saved['id']}"
        detail = manager.get(path).json()
        assert detail["completed_units"] == 0 and detail["target_units"] == 20
        team = {item["full_name"]: item for item in detail["assignments"]}
        field_worker = team["Field Worker"]
        assessor_assignment = team["Project Assessor"]
        assert field_worker["worker_id"] and not field_worker["assessor_id"]
        assert assessor_assignment["assessor_id"] == str(assessor.id)
        assert manager.post(f"{path}/assignments", json={"worker_ids": [field_worker["worker_id"]]}).json() == {"added": 0}
        assert manager.patch(f"{path}/status", json={"status": "on_hold"}).json()["status"] == "on_hold"
        assert manager.patch(f"{path}/status", json={"status": "completed"}).json()["status"] == "completed"

        screenshot = BytesIO()
        Image.new("RGB", (8, 8), "blue").save(screenshot, format="PNG")
        work_payload = {"title": "Returns desk", "completed_on": "2026-11-19", "assignment_id": field_worker["id"],
                        "units": 6, "screenshot_base64": b64encode(screenshot.getvalue()).decode()}
        added = manager.post(f"{path}/work", json=work_payload)
        assert added.status_code == 201, added.json()
        evidence = f"{path}/work/{added.json()['id']}/screenshot"
        assert manager.get(evidence).content == screenshot.getvalue()
        assert worker.get(evidence).status_code == 403
        with Session(database) as db:
            zed = Surveillance(assessor_id=assessor.id, assignment_id=assessor_assignment["id"],
                               zed_id="ZED-4401", company="Warehouse", date=date(2026, 11, 20),
                               status="completed", outcome="full")
            db.add(zed)
            db.flush()
            image = Screenshot(surveillance_id=zed.id, content_type="image/png", content=b"ZED original")
            db.add(image)
            db.flush()
            db.add(SurveillanceScreenshot(record_id=zed.id, screenshot_id=image.id))
            db.flush()
            zed.original_screenshot_id = image.id
            db.commit()
        work_list = manager.get(f"{path}/work").json()
        assert [(entry["kind"], entry["has_evidence"], entry["units"]) for entry in work_list] == [
            ("zed", True, 1), ("external", True, 6),
        ]
        assert manager.get(path).json()["completed_units"] == 7

        charge = {"assignment_id": field_worker["id"], "reference": "WARD-1",
                  "amount": "450.00", "date": "2026-11-20", "status": "pending"}
        new_project = manager.post(projects, json={"name": "Second project", "client_name": "Client A",
                                                   "worker_ids": [field_worker["worker_id"]]}).json()
        other_path = f"{projects}/{new_project['id']}"
        assert manager.get(f"{other_path}/work/{added.json()['id']}/screenshot").status_code == 404
        assert manager.post(f"{other_path}/payments", json=charge).status_code == 422
        assert manager.post(f"{other_path}/work", json=work_payload).status_code == 422
        assert worker.post(f"{path}/payments", json=charge).status_code == 403
        paid_worker = manager.post(f"{path}/payments", json=charge)
        assert paid_worker.status_code == 201, paid_worker.json()
        paid_assessor = manager.post(f"{path}/payments", json={**charge, "reference": "WARD-2",
                                    "assignment_id": assessor_assignment["id"], "amount": "75.00", "status": "paid"})
        assert paid_assessor.status_code == 201
        result = manager.get(path).json()
        assert result["expense_totals"] == [{"currency": "INR", "paid": "75.00", "outstanding": "450.00", "expenses": "525.00"}]
        ledger = manager.get(f"{payments}/manage", params={"project": saved["id"]}).json()
        assert {row["payee"] for row in ledger} == {"Field Worker", "Project Assessor"}
        assert worker.get(f"{payments}/manage").status_code == 403
        assert [row["reference"] for row in worker.get(payments).json()] == ["WARD-2"]

        settle_path = f"{payments}/{paid_worker.json()['id']}/settle"
        assert worker.patch(settle_path).status_code == 403
        assert manager.patch(settle_path).json()["status"] == "paid"
        assert manager.patch(settle_path).status_code == 409
        assert Decimal(manager.get(path).json()["expense_totals"][0]["paid"]) == Decimal("525.00")

    with Session(database) as db:
        stored_worker = db.get(ProjectWorker, field_worker["worker_id"])
        assert stored_worker.full_name == "Field Worker"
        stored_payment = db.get(Payment, paid_worker.json()["id"])
        link = db.get(ProjectAssignment, stored_payment.assignment_id)
        assert link.worker_id == stored_worker.id and stored_payment.assessor_id is None




def test_payment_balances_partial_payments_and_corrections(database):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.db.models import Assessor, AuditProject, ProjectAssignment, ProjectWorker

    secret = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        admin = Account(login_id="LEDGER-ADMIN", full_name="Ledger Admin", email="ledger-admin@example.com",
                        role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        assessor = Account(login_id="LEDGER-ASSESSOR", full_name="Assessor A", email="ledger-assessor@example.com",
                           role="assessor", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        field_worker = ProjectWorker(full_name="=Field Worker")
        project = AuditProject(project_code="LEDGER-TST", name="Ledger project", client_name="Client")
        db.add_all([admin, assessor, project, field_worker])
        db.flush()
        db.add(Assessor(user_id=assessor.id))
        db.flush()
        assignment = ProjectAssignment(project_id=project.id, assessor_id=assessor.id)
        worker_assignment = ProjectAssignment(project_id=project.id, worker_id=field_worker.id)
        db.add_all([assignment, worker_assignment])
        db.commit()

    prefix = "/api/v1/payments"
    base = f"{prefix}/assignments/{assignment.id}"
    worker_base = f"{prefix}/assignments/{worker_assignment.id}"
    with TestClient(app, headers={"Origin": ORIGIN}) as manager, TestClient(app, headers={"Origin": ORIGIN}) as mine:
        for client, account in ((manager, admin), (mine, assessor)):
            assert client.post("/api/v1/auth/login", json={"login_id": account.login_id, "password": secret}).status_code == 200
        payable = {"total_amount": "1000.00", "payable_on": "2026-11-01"}
        transaction = {"amount": "200.00", "date": "2026-11-11", "reference": "WIRE-001", "payment_method": "upi"}
        assert manager.get(f"{prefix}/balances", params={"project": project.id, "status": "unconfigured"}).json()["total"] == 2
        assert manager.post(f"{base}/transactions", json=transaction).status_code == 422
        assert mine.put(f"{base}/payable", json=payable).status_code == 403
        assert manager.put(f"{base}/payable", json=payable).status_code == 204
        assert manager.put(f"{worker_base}/payable", json={**payable, "total_amount": "50.00"}).status_code == 204
        assert manager.get(f"{prefix}/balances", params={"project": project.id, "status": "unpaid"}).json()["total"] == 2
        for amount in ("0", "-0.01", "NaN", "11.005", "1000000000000.00"):
            assert manager.post(f"{base}/transactions", json={**transaction, "amount": amount}).status_code == 422

        first = manager.post(f"{base}/transactions", json=transaction)
        assert first.status_code == 201, first.json()
        item = first.json()
        txn_path = f"{prefix}/transactions/{item['id']}"
        assert manager.post(f"{base}/transactions", json={**transaction, "reference": " wire-001 "}).status_code == 409
        assert manager.post(f"{base}/transactions", json={**transaction, "reference": "TOO-MUCH", "amount": "800.01"}).status_code == 409
        assert manager.put(f"{base}/payable", json={**payable, "total_amount": "100", "reason": "Correction"}).status_code == 409
        assert manager.put(f"{base}/payable", json={**payable, "total_amount": "1200"}).status_code == 422
        result = manager.get(f"{prefix}/balances", params={"project": project.id, "status": "partially_paid",
                             "person": assessor.id, "start": "2026-11-10", "end": "2026-11-12", "limit": 1}).json()
        assert result["total"] == 1
        row = result["rows"][0]
        assert (row["payable"], row["paid"], row["outstanding"], row["payment_method"], row["reference"]) == (
            "1000.00", "200.00", "800.00", "upi", "WIRE-001")
        assert manager.get(f"{prefix}/balances", params={"start": "2026-11-12", "end": "2026-11-10"}).status_code == 422
        assert mine.get(f"{prefix}/ledger/{field_worker.id}").status_code == 404
        assert mine.get(f"{prefix}/balances", params={"person": field_worker.id}).json()["total"] == 0
        assert mine.get(f"{prefix}/report.xlsx").status_code == 403
        assert mine.get(f"{txn_path}/audit").status_code == 403
        assert mine.post(f"{base}/transactions", json=transaction).status_code == 403
        assert mine.get(f"{prefix}/transactions", params={"assignment": worker_assignment.id}).json() == []

        corrected = manager.patch(txn_path, json={**transaction, "amount": "150.00", "reason": "Bank statement",
                                                   "expected": transaction})
        assert corrected.status_code == 200 and Decimal(corrected.json()["amount"]) == Decimal("150.00")
        assert manager.patch(txn_path, json={**transaction, "reason": "Stale edit", "expected": transaction}).status_code == 409
        trail = manager.get(f"{txn_path}/audit").json()
        assert trail[0]["actor"] == "Ledger Admin" and trail[0]["details"]["reason"] == "Bank statement"
        assert Decimal(trail[0]["details"]["previous"]["amount"]) == Decimal("200.00")
        assert Decimal(trail[0]["details"]["current"]["amount"]) == Decimal("150.00")

        # Both attempts would fit independently. The balance lock permits only one.
        barrier = Barrier(2)
        def attempt(index):
            with TestClient(app, headers={"Origin": ORIGIN}) as client:
                assert client.post("/api/v1/auth/login", json={"login_id": admin.login_id, "password": secret}).status_code == 200
                barrier.wait(timeout=10)
                return client.post(f"{base}/transactions", json={**transaction, "amount": "850.00",
                                     "reference": f"FINAL-{index}", "payment_method": "bank_transfer"})

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(attempt, range(2)))
        assert sorted(response.status_code for response in results) == [201, 409]
        ledger = mine.get(f"{prefix}/ledger/{assessor.id}").json()
        assert ledger["totals"] == [{"currency": "INR", "payable": "1000.00", "paid": "1000.00", "outstanding": "0.00"}]
        assert ledger["rows"][0]["status"] == "paid"
        assert manager.post(f"{worker_base}/transactions", json={**transaction, "amount": "50.00",
                            "reference": "CASH-WORKER", "payment_method": "cash"}).status_code == 201
        assert len(mine.get(f"{prefix}/transactions").json()) == 2
        export = manager.get(f"{prefix}/report.xlsx", params={"project": project.id})
        assert export.status_code == 200
        with BytesIO(export.content) as downloaded:
            report = load_workbook(downloaded, read_only=True)
            assert report.sheetnames == ["Balances", "Transactions"]
            cells = list(report["Balances"].rows)
            assert cells[1][0].value == "=Field Worker" and cells[1][0].data_type == "s"
            assert len(list(report["Transactions"].rows)) == 4
            report.close()

        assert manager.post(f"{txn_path}/void", json={"reason": "Duplicate bank posting"}).status_code == 200
        assert manager.post(f"{txn_path}/void", json={"reason": "Repeat attempt"}).status_code == 409
        project_totals = manager.get(f"/api/v1/projects/{project.id}").json()["expense_totals"]
        assert Decimal(project_totals[0]["outstanding"]) == Decimal("150.00")
        assert mine.get(f"{prefix}/ledger/{assessor.id}").json()["totals"][0]["outstanding"] == "150.00"
        assert manager.get(f"{txn_path}/audit").json()[0]["action"] == "payment.voided"




def test_invoice_pdf_template_history_and_controlled_corrections(database, monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from app.db.models import Assessor, AuditProject, Invoice, InvoiceItem

    password = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        admin = Account(login_id="BILL-ADMIN", full_name="Billing Admin", email="bill-admin@example.com",
                        role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(password))
        assessor = Account(login_id="BILL-WORKER", full_name="Billing Assessor", email="bill-worker@example.com",
                           role="assessor", active=True, password_hash=PASSWORD_HASHER.hash(password))
        project = AuditProject(project_code="BILL-TEST", name="Audit Project", client_name="Client & Co")
        db.add_all([admin, assessor, project])
        db.flush()
        db.add(Assessor(user_id=assessor.id))
        legacy = Invoice(invoice_number="OLD-003", bill_to="Historical Client", issue_date=date(2025, 5, 2),
                         currency="INR", status="issued")
        db.add(legacy)
        db.flush()
        db.add(InvoiceItem(invoice_id=legacy.id, line_number=1, description="Historical service",
                           quantity=Decimal(2), unit_price=Decimal(30)))
        db.commit()

    endpoint = "/api/v1/invoices"
    payload = {"bill_to": "Client & Co", "issue_date": "2026-11-10", "amount": "450.75",
               "client_address": "Building <A>", "service_description": "Audit & review", "client_tax_id": "CLIENT-ID",
               "project_id": str(project.id), "tax_label": "Client-agreed tax", "tax_amount": "9.25",
               "payment_terms": "Due on receipt", "request_id": str(uuid4())}
    without_key = {name: value for name, value in payload.items() if name != "request_id"}
    with TestClient(app, headers={"Origin": ORIGIN}) as manager, TestClient(app, headers={"Origin": ORIGIN}) as worker:
        for client, account in ((manager, admin), (worker, assessor)):
            assert client.post("/api/v1/auth/login", json={"login_id": account.login_id, "password": password}).status_code == 200
        assert worker.get(endpoint).status_code == 403
        assert worker.post(f"{endpoint}/preview.pdf", json=without_key).status_code == 403
        assert manager.post(f"{endpoint}/preview.pdf", json={**without_key, "tax_label": None}).status_code == 422
        for amount in ("0", "-1", "1.001", "NaN"):
            assert manager.post(endpoint, json={**payload, "amount": amount}).status_code == 422
        preview = manager.post(f"{endpoint}/preview.pdf", json=without_key)
        assert preview.status_code == 200 and preview.content.startswith(b"%PDF")
        assert len(manager.get(endpoint).json()) == 1

        created = manager.post(endpoint, json=payload)
        assert created.status_code == 201, created.json()
        receipt = created.json()
        assert receipt["invoice_number"].startswith("PPA-")
        assert receipt["total"] == "460.00" and receipt["subtotal"] == "450.75"
        assert receipt["project_reference"] == "BILL-TEST / Audit Project"
        assert receipt["payment_status"] == "unpaid"
        assert manager.post(endpoint, json=payload).json()["id"] == receipt["id"]
        assert manager.post(endpoint, json={**payload, "amount": "500.00"}).status_code == 409
        assert manager.get(endpoint, params={"search": "client & co", "payment_status": "unpaid", "start": "2026-11-10",
                                            "end": "2026-11-10", "min_amount": "459.99", "max_amount": "460.00"}).json()[0]["id"] == receipt["id"]
        assert manager.get(endpoint, params={"search": receipt["invoice_number"], "max_amount": "459.99"}).json() == []

        path = f"{endpoint}/{receipt['id']}"
        pdf = manager.get(f"{path}/document.pdf?download=true")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        assert pdf.headers["content-type"] == "application/pdf"
        assert receipt["invoice_number"] + ".pdf" in pdf.headers["content-disposition"]
        assert pdf.headers["content-disposition"].startswith("attachment")
        assert worker.get(f"{path}/document.pdf").status_code == 403
        assert worker.post(f"{path}/corrections", json={**without_key, "reason": "Attempt"}).status_code == 403
        assert manager.get(f"{endpoint}/{legacy.id}/document.pdf").content.startswith(b"%PDF")
        assert manager.patch(f"{path}/payment", json={"status": "paid", "paid_on": "2026-11-11", "reference": "CLIENT-PAID"}).json()["payment_status"] == "paid"
        assert manager.get(endpoint, params={"payment_status": "paid"}).json()[0]["id"] == receipt["id"]
        revised = {**without_key, "amount": "500.00", "reason": "Corrected service amount", "request_id": str(uuid4())}
        assert manager.post(f"{path}/corrections", json=revised).status_code == 409
        assert manager.patch(f"{path}/payment", json={"status": "unpaid"}).status_code == 422
        assert manager.patch(f"{path}/payment", json={"status": "unpaid", "reason": "Receipt applied in error"}).json()["payment_status"] == "unpaid"

        config = tmp_path / "invoice-template.json"
        config.write_text('{"version":"future-2","heading":"Configured invoice","paper":"Letter","business_address":"Verified fixture"}')
        monkeypatch.setenv("INVOICE_TEMPLATE_PATH", str(config))
        get_settings.cache_clear()
        assert manager.get(f"{path}/document.pdf").content == pdf.content

        replacement = manager.post(f"{path}/corrections", json=revised)
        assert replacement.status_code == 201, replacement.json()
        corrected = replacement.json()
        assert corrected["revises_invoice_id"] == receipt["id"] and corrected["invoice_number"] != receipt["invoice_number"]
        assert corrected["total"] == "509.25"
        assert manager.post(f"{path}/corrections", json=revised).json()["id"] == corrected["id"]
        assert manager.post(f"{path}/corrections", json={**revised, "request_id": str(uuid4())}).status_code == 409
        former = manager.get(path).json()
        assert (former["total"], former["payment_status"], former["replacement_id"]) == ("460.00", "superseded", corrected["id"])
        assert manager.get(f"{path}/document.pdf").content == pdf.content
        timeline = manager.get(f"{path}/history").json()
        assert timeline[0]["actor"] == "Billing Admin" and timeline[0]["action"] == "invoice.superseded"
        assert timeline[0]["details"]["reason"] == "Corrected service amount"
        assert any(event["details"].get("previous_reference") == "CLIENT-PAID" for event in timeline)

        def issue(index):
            with TestClient(app, headers={"Origin": ORIGIN}) as client:
                assert client.post("/api/v1/auth/login", json={"login_id": admin.login_id, "password": password}).status_code == 200
                response = client.post(endpoint, json={"bill_to": f"Parallel {index}", "issue_date": "2026-11-10", "amount": "100"})
                assert response.status_code == 201, response.json()
                return response.json()

        with ThreadPoolExecutor(max_workers=2) as executor:
            parallel = list(executor.map(issue, range(2)))
        assert len({item["invoice_number"] for item in [receipt, corrected, *parallel]}) == 4
        with Session(database) as db:
            original_row = db.get(Invoice, receipt["id"])
            corrected_row = db.get(Invoice, corrected["id"])
            other = db.get(Invoice, parallel[0]["id"])
            assert original_row.template_snapshot["version"] == corrected_row.template_snapshot["version"] == "base-1"
            assert original_row.template_snapshot["business_address"] is None
            assert other.template_snapshot["version"] == "future-2"



def test_excel_reports_filters_totals_and_visibility(database):
    from app.db.models import Assessor, AssignmentPayable, AuditProject, Invoice, InvoiceItem, ProjectAssignment, ProjectWork, ProjectWorker

    password = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        accounts = [Account(login_id=login, full_name=name, email=f"{login.lower()}@example.com",
                            role=role, active=True, password_hash=PASSWORD_HASHER.hash(password))
                    for login, name, role in [("REPORT-ADMIN", "Report Admin", "administrator"),
                                              ("A-REPORT", "Assessor Alpha", "assessor"),
                                              ("B-REPORT", "Assessor Beta", "assessor")]]
        admin, alpha, beta = accounts
        pune = AuditProject(project_code="PUNE-AUDIT", name="Pune audit", client_name="Example Client", location="Pune",
                           start_date=date(2026, 10, 1), end_date=date(2026, 11, 30), status="active",
                           total_amount=Decimal("1000.00"), target_units=10)
        other = AuditProject(project_code="OTHER-AUDIT", name="Other audit", client_name="Other Client", location="Nagpur",
                            start_date=date(2026, 11, 1), status="on_hold")
        worker = ProjectWorker(full_name="Site Worker")
        db.add_all([*accounts, pune, other, worker])
        db.flush()
        db.add_all([Assessor(user_id=person.id) for person in [alpha, beta]])
        db.flush()
        aa = ProjectAssignment(project_id=pune.id, assessor_id=alpha.id)
        bb = ProjectAssignment(project_id=other.id, assessor_id=beta.id)
        ww = ProjectAssignment(project_id=pune.id, worker_id=worker.id)
        db.add_all([aa, bb, ww])
        db.flush()
        db.add_all([
            Surveillance(zed_id="=1+1", assessor_id=alpha.id, assignment_id=aa.id, location="Pune Central",
                         company="Sample", date=date(2026, 11, 10), status="completed", outcome="nc"),
            Surveillance(zed_id="ZED-FULL-01", assessor_id=alpha.id, assignment_id=aa.id, location="pune central",
                         company="Sample", date=date(2026, 10, 4), status="completed", outcome="full"),
            Surveillance(zed_id="ZED-BETA-01", assessor_id=beta.id, assignment_id=bb.id, location="Nagpur",
                         company="Other", date=date(2026, 11, 10), status="pending"),
            ProjectWork(assignment_id=ww.id, title="Warehouse review", completed_on=date(2026, 11, 10), units=3),
            AssignmentPayable(assignment_id=aa.id, currency="INR", total_amount=Decimal("500.00"), payable_on=date(2026, 11, 1)),
            AssignmentPayable(assignment_id=ww.id, currency="INR", total_amount=Decimal("200.00"), payable_on=date(2026, 11, 1)),
            AssignmentPayable(assignment_id=bb.id, currency="USD", total_amount=Decimal("90.00"), payable_on=date(2026, 11, 1)),
            Payment(assessor_id=alpha.id, assignment_id=aa.id, amount=Decimal("80"), currency="INR",
                    reference="FIRST", date=date(2026, 10, 5), status="paid"),
            Payment(assessor_id=alpha.id, assignment_id=aa.id, amount=Decimal("20"), currency="INR",
                    reference="SECOND", date=date(2026, 11, 10), status="paid", payment_method="upi"),
            Payment(worker_id=worker.id, assignment_id=ww.id, amount=Decimal("200"), currency="INR",
                    reference="WORKER-PAID", date=date(2026, 11, 10), status="paid"),
            Payment(assessor_id=beta.id, assignment_id=bb.id, amount=Decimal("15"), currency="USD",
                    reference="BETA-PAID", date=date(2026, 11, 10), status="paid"),
        ])
        invoice = Invoice(invoice_number="PPA-REPORT-01", project_id=pune.id, bill_to="Example Client",
                          currency="INR", issue_date=date(2026, 11, 10), status="issued",
                          tax_label="Fixture tax", tax_amount=Decimal("12.25"))
        db.add(invoice)
        db.flush()
        db.add(InvoiceItem(invoice_id=invoice.id, line_number=1, description="Fixture service",
                           quantity=Decimal(1), unit_price=Decimal("200")))
        db.commit()

    def exported(client, key, **params):
        response = client.get(f"/api/v1/reports/{key}.xlsx", params=params)
        assert response.status_code == 200, response.text
        assert response.headers["content-disposition"].endswith('.xlsx"')
        assert len(response.content) == int(response.headers["content-length"])
        workbook = load_workbook(BytesIO(response.content))
        assert workbook.sheetnames[0] == "Summary"
        assert workbook["Summary"]["A1"].value == "P & P Associates"
        assert "IST" in workbook["Summary"]["A3"].value
        assert workbook["Summary"]["A7"].value == "No."
        return workbook

    def detail_rows(workbook, title):
        return [row for row in workbook[title].iter_rows(min_row=8, values_only=True) if isinstance(row[0], int)]

    with TestClient(app, headers={"Origin": ORIGIN}) as manager, TestClient(app, headers={"Origin": ORIGIN}) as mine:
        assert manager.get("/api/v1/reports/options").status_code == 401
        for client, account in ((manager, admin), (mine, alpha)):
            assert client.post("/api/v1/auth/login", json={"login_id": account.login_id, "password": password}).status_code == 200

        options = manager.get("/api/v1/reports/options").json()
        assert len(options["reports"]) == 10
        own_options = mine.get("/api/v1/reports/options").json()
        assert [row["login_id"] for row in own_options["assessors"]] == ["A-REPORT"]
        assert [row["project_code"] for row in own_options["projects"]] == ["PUNE-AUDIT"]
        assert len(own_options["reports"]) == 7
        for key in ("all-assessors", "audit-projects", "invoices"):
            assert mine.get(f"/api/v1/reports/{key}.xlsx").status_code == 403
        assert mine.get("/api/v1/reports/individual-assessor.xlsx", params={"assessor": beta.id}).status_code == 403
        assert mine.get("/api/v1/reports/daily-surveillance.xlsx", params={"project": other.id}).status_code == 404
        assert manager.get("/api/v1/reports/individual-assessor.xlsx").status_code == 422
        assert manager.get("/api/v1/reports/nc-full.xlsx", params={"status": "unpaid"}).status_code == 422
        assert manager.get("/api/v1/reports/invoices.xlsx", params={"start": "2026-11-12", "end": "2026-11-10"}).status_code == 422

        dates = {"start": "2026-10-01", "end": "2026-11-30"}
        for key, count in (("daily-surveillance", 3), ("monthly-surveillance", 3), ("all-assessors", 3), ("location-wise", 3), ("nc-full", 2)):
            workbook = exported(manager, key, **dates)
            assert len(detail_rows(workbook, "Surveillance")) == count
            assert sum(row[2] for row in detail_rows(workbook, "Summary")) == count
            if key == "location-wise":
                assert len(detail_rows(workbook, "Summary")) == 2
            workbook.close()

        workbook = exported(manager, "daily-surveillance", start="2026-11-10", end="2026-11-10", assessor=alpha.id,
                            project=pune.id, location="pune", status="nc")
        row = detail_rows(workbook, "Surveillance")[0]
        assert row[:5] == (1, "A-REPORT", "Assessor Alpha", "=1+1", "Pune Central")
        assert row[5].date() == date(2026, 11, 10) and row[7] == "NC"
        sheet = workbook["Surveillance"]
        assert sheet["D8"].data_type == "s" and sheet.auto_filter.ref == "A7:I8" and sheet.freeze_panes == "B8"
        assert "Pune audit" in sheet["A5"].value and "NC" in sheet["A5"].value
        workbook.close()

        workbook = exported(mine, "individual-assessor", **dates)
        assert {row[1] for row in detail_rows(workbook, "Surveillance")} == {"A-REPORT"}
        workbook.close()
        workbook = exported(manager, "audit-projects", status="in_progress", location="Pune", **dates)
        row = detail_rows(workbook, "Audit projects")[0]
        assert (row[1], row[8], row[9], row[10]) == ("PUNE-AUDIT", "In Progress", 2, 5)
        workbook.close()

        workbook = exported(manager, "payment-history", start="2026-11-10", end="2026-11-10", status="partially_paid",
                            project=pune.id, location="pune")
        assert [row[1] for row in detail_rows(workbook, "Balances")] == ["Assessor Alpha"]
        assert detail_rows(workbook, "Balances")[0][5:8] == (500, 100, 400)
        assert [row[9] for row in detail_rows(workbook, "Transactions")] == ["SECOND"]
        assert detail_rows(workbook, "Summary")[0][3:] == (500, 100, 400, 1, 20)
        workbook.close()
        workbook = exported(manager, "outstanding-payments", start="2026-11-01", end="2026-11-01")
        assert {row[1]: row[7] for row in detail_rows(workbook, "Balances")} == {"Assessor Alpha": 400, "Assessor Beta": 75}
        assert {row[1] for row in detail_rows(workbook, "Summary")} == {"INR", "USD"}
        workbook.close()
        workbook = exported(mine, "payment-history", **dates)
        assert {row[1] for row in detail_rows(workbook, "Transactions")} == {"Assessor Alpha"}
        workbook.close()
        workbook = exported(manager, "invoices", assessor=alpha.id, location="pune", status="unpaid", **dates)
        row = detail_rows(workbook, "Invoices")[0]
        assert row[1] == "PPA-REPORT-01" and row[9] == 212.25 and row[10] == "Unpaid"
        workbook.close()



def test_assessor_workspace_uses_only_personal_records_and_assignments(database):
    from datetime import datetime, timezone
    from app.db.models import Assessor, AuditProject, ProjectAssignment, ProjectWork, SurveillanceScreenshot

    today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
    secret = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        admin = Account(login_id="DSH-ADMIN", full_name="Workspace Admin", email="dash-admin@example.com", role="administrator",
                        active=True, password_hash=PASSWORD_HASHER.hash(secret))
        alpha = Account(login_id="DSH-A", full_name="Assessor Alpha", email="dash-alpha@example.com", phone="+919123456789",
                        role="assessor", active=True, password_hash=PASSWORD_HASHER.hash(secret))
        beta = Account(login_id="DSH-B", full_name="Assessor Beta", email="dash-beta@example.com", role="assessor",
                       active=True, password_hash=PASSWORD_HASHER.hash(secret))
        shared_project = AuditProject(project_code="DSH-AUDIT", name="Client audit", client_name="Client", status="active")
        other_project = AuditProject(project_code="PRIVATE-B", name="Other project", client_name="Other client")
        db.add_all([admin, alpha, beta, shared_project, other_project])
        db.flush()
        db.add_all([Assessor(user_id=alpha.id), Assessor(user_id=beta.id)])
        db.flush()
        mine = ProjectAssignment(project_id=shared_project.id, assessor_id=alpha.id)
        same_project = ProjectAssignment(project_id=shared_project.id, assessor_id=beta.id)
        exclusive = ProjectAssignment(project_id=other_project.id, assessor_id=beta.id)
        db.add_all([mine, same_project, exclusive])
        db.flush()
        alpha_full = Surveillance(zed_id="ZED-FA", assessor_id=alpha.id, assignment_id=mine.id,
                                  location="Pune", date=today, status="completed", outcome="full")
        alpha_nc = Surveillance(zed_id="ZED-NA", assessor_id=alpha.id, assignment_id=mine.id,
                                location=" pune ", date=today - timedelta(days=1), status="nc", outcome="nc")
        alpha_pending = Surveillance(zed_id="ZED-PA", assessor_id=alpha.id, assignment_id=mine.id,
                                     location="Mumbai", date=today, status="pending")
        beta_full = Surveillance(zed_id="ZED-FB", assessor_id=beta.id, assignment_id=same_project.id,
                                 location="Nashik", date=today, status="completed", outcome="full")
        db.add_all([alpha_full, alpha_nc, alpha_pending, beta_full])
        db.add_all([ProjectWork(assignment_id=mine.id, title="Own delivery", completed_on=today, units=3),
                    ProjectWork(assignment_id=same_project.id, title="Other delivery", completed_on=today, units=8)])
        db.add_all([Payment(assessor_id=alpha.id, amount=Decimal("200"), reference="OWN-PAY", date=today, status="paid"),
                    Payment(assessor_id=beta.id, amount=Decimal("900"), reference="PRIVATE-PAY", date=today, status="paid")])
        db.flush()
        output = BytesIO()
        Image.new("RGB", (1200, 900), "green").save(output, format="PNG")
        own_image = Screenshot(surveillance_id=alpha_full.id, content=output.getvalue(), content_type="image/png")
        output = BytesIO()
        Image.new("RGB", (100, 100), "blue").save(output, format="PNG")
        other_image = Screenshot(surveillance_id=beta_full.id, content=output.getvalue(), content_type="image/png")
        db.add_all([own_image, other_image])
        db.flush()
        db.add_all([SurveillanceScreenshot(record_id=record.id, screenshot_id=image.id)
                    for record, image in [(alpha_full, own_image), (alpha_nc, own_image), (beta_full, other_image)]])
        db.flush()
        alpha_full.original_screenshot_id = alpha_nc.original_screenshot_id = own_image.id
        beta_full.original_screenshot_id = other_image.id
        db.commit()

    base = "/api/v1"
    with TestClient(app, headers={"Origin": ORIGIN}) as owner, TestClient(app, headers={"Origin": ORIGIN}) as other, \
         TestClient(app, headers={"Origin": ORIGIN}) as administrator:
        assert owner.get(f"{base}/assessor/me/dashboard").status_code == 401
        for client, account in [(owner, alpha), (other, beta), (administrator, admin)]:
            assert client.post(f"{base}/auth/login", json={"login_id": account.login_id, "password": secret}).status_code == 200

        response = owner.get(f"{base}/assessor/me/dashboard", params={"assessor_id": beta.id})
        assert response.status_code == 200
        assert response.json()["today"] == today.isoformat()
        assert response.json()["stats"] == {
            "total_completed": 2, "today_completed": 1, "nc_count": 1, "full_count": 1, "locations_covered": 1,
        }
        records = response.json()["recent_records"]
        assert {record["zed_id"] for record in records} == {"ZED-FA", "ZED-NA", "ZED-PA"}
        assert [record["date"] for record in records] == [today.isoformat(), today.isoformat(), (today - timedelta(days=1)).isoformat()]
        assert other.get(f"{base}/surveillance/{alpha_full.id}").status_code == 404
        assert owner.get(f"{base}/surveillance/manage", params={"start": today, "end": today}).json()["total"] == 2

        gallery = owner.get(f"{base}/assessor/me/screenshots").json()
        assert len(gallery) == 1 and gallery[0]["id"] == str(own_image.id)
        assert {record["zed_id"] for record in gallery[0]["records"]} == {"ZED-FA", "ZED-NA"}
        assert owner.get(f"{base}/assessor/me/screenshots?offset=1").json() == []
        assert other.get(f"{base}/assessor/me/screenshots").json()[0]["id"] == str(other_image.id)
        thumbnail = owner.get(f"{base}/screenshots/{own_image.id}/thumbnail")
        assert thumbnail.status_code == 200 and thumbnail.headers["content-type"] == "image/jpeg"
        with Image.open(BytesIO(thumbnail.content)) as image:
            assert image.width <= 420 and image.height <= 300
        for suffix in ("", "/thumbnail"):
            assert other.get(f"{base}/screenshots/{own_image.id}{suffix}").status_code == 404
            assert owner.get(f"{base}/screenshots/{other_image.id}{suffix}").status_code == 404
            assert administrator.get(f"{base}/screenshots/{own_image.id}{suffix}").status_code == 200

        projects = owner.get(f"{base}/assessor/me/projects").json()
        assert [project["project_code"] for project in projects] == ["DSH-AUDIT"]
        assert projects[0]["status"] == "in_progress" and projects[0]["completed_units"] == 5
        assert "assessor_id" not in projects[0]
        assert owner.get(f"{base}/projects/{other_project.id}").status_code == 403
        profile = owner.get(f"{base}/assessor/me/profile", params={"assessor_id": beta.id}).json()
        assert profile["full_name"] == "Assessor Alpha" and profile["login_id"] == "DSH-A"
        assert profile["email"] == "dash-alpha@example.com" and profile["phone"] == "+919123456789"
        assert owner.get(f"{base}/payments/ledger/{beta.id}").status_code == 404
        assert [row["reference"] for row in owner.get(f"{base}/payments").json()] == ["OWN-PAY"]
        assert administrator.get(f"{base}/assessor/me/dashboard").status_code == 403


def test_workspace_search_notifications_and_verification_are_scoped(database):
    from app.db.models import ActivityLog, Assessor, AuditProject, ProjectAssignment

    password = token_urlsafe(24)
    encoded = PASSWORD_HASHER.hash(password)
    with Session(database, expire_on_commit=False) as db:
        accounts = [Account(login_id=key, full_name=f"Workspace {key}", email=f"{key.lower()}@example.com",
                            role="administrator" if key == "ADMIN" else "assessor", active=True, password_hash=encoded)
                    for key in ("ADMIN", "FIRST", "SECOND")]
        db.add_all(accounts)
        db.flush()
        admin, first, second = accounts
        db.add_all(Assessor(user_id=account.id) for account in (first, second))
        db.flush()
        for index, (owner, label) in enumerate(((first, "Pune"), (second, "Goa"))):
            record = Surveillance(assessor_id=owner.id, zed_id=f"WORK-{index}", location=f"Territory {label}", date=date.today())
            project = AuditProject(name=f"Territory {label}", project_code=f"PRJ-{index}", client_name="Client")
            payment = Payment(assessor_id=owner.id, amount=Decimal(25 + index), reference=f"Territory transfer {index}",
                              date=date.today(), status="pending")
            db.add_all([record, project, payment])
            db.flush()
            screenshot = Screenshot(surveillance_id=record.id, content_type="image/png", content=label.encode())
            db.add_all([screenshot, ProjectAssignment(project_id=project.id, assessor_id=owner.id),
                        ActivityLog(actor_user_id=admin.id, action=f"surveillance.example_{label.lower()}",
                                    entity_type="surveillance", entity_id=record.id)])
            db.flush()
            if index == 0:
                own_id, own_image = record.id, screenshot.id
            else:
                other_image = screenshot.id
        db.commit()

    with TestClient(app, headers={"Origin": ORIGIN}) as administrator, TestClient(app, headers={"Origin": ORIGIN}) as assessor:
        search = "/api/v1/workspace/search?q=Territory"
        assert assessor.get(search).status_code == 401
        for client, login_id in ((administrator, "ADMIN"), (assessor, "FIRST")):
            assert client.post("/api/v1/auth/login", json={"login_id": login_id, "password": password}).status_code == 200
        scoped = assessor.get(search)
        assert scoped.status_code == 200
        assert {result["kind"] for result in scoped.json()} == {"Surveillance", "Screenshot", "Project", "Payment"}
        assert "Goa" not in scoped.text and "WORK-1" not in scoped.text and "transfer 1" not in scoped.text
        assert str(own_image) in scoped.text and str(other_image) not in scoped.text
        assert str(other_image) in administrator.get(search).text
        assert assessor.get(f"/api/v1/screenshots/{other_image}").status_code == 404
        assert assessor.get("/api/v1/workspace/duplicates").status_code == 403
        assert assessor.get("/api/v1/admin/accounts").status_code == 403
        assert "example_pune" in assessor.get("/api/v1/workspace/activity").text
        assert "example_goa" not in assessor.get("/api/v1/workspace/activity").text
        notices = "/api/v1/workspace/notifications"
        personal = {notice["kind"]: notice for notice in assessor.get(notices).json()}
        assert personal["verification"]["count"] == 1
        assert Decimal(personal["payment"]["amount"]) == Decimal("25")
        assert administrator.get(notices).json()[0]["count"] == 2
        review_path = f"/api/v1/surveillance/{own_id}/verification"
        assert assessor.patch(review_path, json={"status": "verified"}).status_code == 403
        assert administrator.patch(review_path, json={"status": "verified"}).status_code == 200
        assert assessor.get("/api/v1/surveillance/manage?verification=pending").json()["total"] == 0
        assert [notice["kind"] for notice in assessor.get(notices).json()] == ["payment"]
        assert administrator.get("/api/v1/payments/balances?status=outstanding").json()["total"] == 2


def test_admin_access_and_reset_token_lifecycle(database, monkeypatch):
    from app.api.v1.routes import password_reset
    from app.db.models import PasswordResetToken
    from hashlib import sha256

    password = token_urlsafe(24)
    with Session(database, expire_on_commit=False) as db:
        db.add(Account(login_id="ROOT", full_name="Primary administrator", email="primary@example.com",
                       role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(password)))
        db.commit()

    delivered = []
    monkeypatch.setenv("SMTP_HOST", "mail.example.com")
    monkeypatch.setenv("SMTP_FROM", "auth@example.com")
    monkeypatch.setenv("RESET_PUBLIC_URL", ORIGIN)
    monkeypatch.setattr(password_reset, "send_reset_email", lambda _, email, url: delivered.append((email, url)))
    get_settings.cache_clear()
    with TestClient(app, headers={"Origin": ORIGIN}) as primary, TestClient(app, headers={"Origin": ORIGIN}) as backup:
        login = lambda client, id, secret: client.post("/api/v1/auth/login", json={"login_id": id, "password": secret})
        assert login(primary, "ROOT", password).status_code == 200
        accounts = "/api/v1/admin/accounts"
        root_id = primary.get(accounts).json()[0]["id"]
        payload = {"login_id": "secondary", "full_name": "Backup administrator", "email": "backup@example.com", "password": password}
        secondary = primary.post(accounts, json=payload)
        assert secondary.status_code == 201 and "password_hash" not in secondary.text
        assert primary.post(accounts, json=payload).status_code == 409
        backup_id = secondary.json()["id"]
        assert login(backup, "SECONDARY", password).status_code == 200
        assert primary.patch(f"{accounts}/{root_id}/status", json={"active": False}).status_code == 409
        assert primary.patch(f"{accounts}/{backup_id}/status", json={"active": False}).status_code == 200
        assert backup.get("/api/v1/auth/me").status_code == 401
        assert primary.patch(f"{accounts}/{backup_id}/status", json={"active": True}).status_code == 200
        assert login(backup, "SECONDARY", password).status_code == 200

        request_path = "/api/v1/auth/password-reset/request"
        confirm_path = "/api/v1/auth/password-reset/confirm"
        known = backup.post(request_path, json={"identifier": "SECONDARY"})
        unknown = backup.post(request_path, json={"identifier": "unknown@example.com"})
        assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json()
        assert len(delivered) == 1 and delivered[0][0] == "backup@example.com"
        expired = delivered[0][1].split("#token=")[1]
        with Session(database) as db:
            db.get(PasswordResetToken, sha256(expired.encode()).hexdigest()).expires_at = now() - timedelta(seconds=1)
            db.commit()
        new_password = token_urlsafe(24)
        assert backup.post(confirm_path, json={"token": expired, "password": new_password}).status_code == 400
        assert backup.post(request_path, json={"identifier": "backup@example.com"}).status_code == 202
        token = delivered[-1][1].split("#token=")[1]
        prior_session = backup.cookies.get("pp_session")
        payload = {"token": token, "password": new_password}
        assert backup.post(confirm_path, json=payload, headers={"Origin": "https://example.com"}).status_code == 403
        assert backup.post(confirm_path, json=payload).status_code == 204
        backup.cookies.set("pp_session", prior_session)
        assert backup.get("/api/v1/auth/me").status_code == 401
        assert backup.post(confirm_path, json=payload).status_code == 400
        assert login(backup, "SECONDARY", password).status_code == 401
        backup.cookies.clear()
        assert login(backup, "SECONDARY", new_password).status_code == 200
        assessor = primary.post("/api/v1/assessors", json={
            "assessor_id": "RESET-ASSESSOR", "full_name": "Reset Assessor", "email": "old@example.com",
            "phone": "+919000000001", "password": password, "active": True,
        })
        assert assessor.status_code == 201
        assert backup.post(request_path, json={"identifier": "RESET-ASSESSOR"}).status_code == 202
        original_link = delivered[-1][1].split("#token=")[1]
        account_path = f"/api/v1/assessors/{assessor.json()['id']}"
        assert primary.patch(account_path, json={
            "assessor_id": "RESET-ASSESSOR", "full_name": "Reset Assessor", "email": "new@example.com",
            "phone": "+919000000001",
        }).status_code == 200
        assert backup.post(confirm_path, json={"token": original_link, "password": new_password}).status_code == 400

        history = primary.get("/api/v1/workspace/activity").text
        assert "account.admin_created" in history and "account.password_reset" in history and token not in history


def test_api_rate_limit_uses_server_address_and_keeps_health_available(database, monkeypatch):
    monkeypatch.setenv("API_REQUESTS_PER_WINDOW", "2")
    get_settings.cache_clear()
    with TestClient(app) as client:
        for _ in range(2):
            assert client.get("/api/v1/workspace/notifications").status_code == 401
        blocked = client.get("/api/v1/workspace/notifications", headers={"X-Forwarded-For": "1.2.3.4"})
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) > 0
        assert client.get("/api/v1/health").status_code == 200
