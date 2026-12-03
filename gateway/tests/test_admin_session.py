# Copyright 2017-present, The Visdom Authors
import uuid

import pytest
from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker
from staff_accounts import create_staff
from starlette.testclient import TestClient

from app import account_deletion
from app.admin import bootstrap, panel
from app.admin.panel import StaffAuth
from app.config import settings
from app.dependencies import get_db
from app.models import AdminAction, AdminUser, StaffGrant, User
from app.routers import auth
from app.security import get_password_hash, verify_password


@pytest.mark.parametrize("secure", [True, False])
def test_the_staff_cookie_follows_the_secure_cookie_setting(monkeypatch, secure):
    monkeypatch.setattr(settings, "COOKIE_SECURE", secure)
    backend = StaffAuth(secret_key="not-a-real-secret")
    assert backend.middlewares[0].kwargs["https_only"] is secure


def test_the_staff_cookie_stays_on_the_admin_path():
    backend = StaffAuth(secret_key="not-a-real-secret")
    assert backend.middlewares[0].kwargs["path"] == "/admin"
    assert backend.middlewares[0].kwargs["session_cookie"] == "visdom_staff"
    assert backend.middlewares[0].kwargs["secret_key"] != "not-a-real-secret"


@pytest.fixture
def site(db_session, monkeypatch):
    engine = db_session.get_bind().engine
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(panel, "SessionLocal", sessions)
    monkeypatch.setattr(panel, "engine", engine)
    monkeypatch.setattr(bootstrap, "SessionLocal", sessions)
    monkeypatch.setattr(settings, "ADMIN_ENABLED", True)

    app = FastAPI()
    def database():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = database
    app.include_router(auth.router, prefix="/api/v1")
    panel.mount_admin(app, secret_key="test-secret-for-the-admin-session")
    with TestClient(app, follow_redirects=False) as client, sessions() as db:
        yield client, db


def login(client, email):
    response = client.post("/api/v1/auth/login", data={"username": email, "password": "dashboard-password"})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_admin_bookmarks_use_the_shared_sign_in(site):
    client, _ = site
    for method in (client.get, client.post):
        assert method("/admin/login").headers["location"] == "/admin/"
    response = client.get("/admin/user/list?page=2")
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2Fadmin%2Fuser%2Flist%3Fpage%3D2"
    assert client.get("/admin/", headers={"X-API-KEY": "test-key"}).status_code == 303


def test_shared_login_and_logout(site):
    client, db = site
    member = create_staff(db, "staff@example.org", "support")
    token = login(client, member.email)
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["has_staff_access"]
    assert client.get("/admin/user/list").status_code == 200
    assert client.cookies.get("visdom_staff")
    assert not client.cookies.get("session")
    assert client.get("/admin/admin-user/list").status_code == 403
    response = client.post("/api/v1/auth/logout?return_to_login=true")
    assert response.status_code == 303 and response.headers["location"] == "/login"
    assert not client.cookies.get("visdom_staff")
    cleared = response.headers.get_list("set-cookie")
    assert any(cookie.startswith("session=") and "Path=/admin" in cookie for cookie in cleared)
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    client.cookies.set("session_token", token)
    assert client.get("/admin/").status_code == 303


def test_an_email_match_does_not_grant_access(site):
    client, db = site
    db.add(AdminUser(email="staff@example.org", role="superadmin"))
    db.commit()
    response = client.post(
        "/api/v1/auth/register", json={"email": "staff@example.org", "password": "dashboard-password"}
    )
    assert response.status_code == 201
    assert "password_min_length" not in response.json()
    token = login(client, "staff@example.org")
    refused = client.get("/admin/user/list?page=2")
    assert refused.status_code == 403
    assert 'href="/login?next=%2Fadmin%2Fuser%2Flist%3Fpage%3D2"' in refused.text
    assert "Sign in with a staff account" in refused.text
    profile = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert not profile["has_staff_access"]
    assert profile["password_min_length"] == 6


def test_access_follows_the_current_user_and_staff_record(site):
    client, db = site
    member = create_staff(db, "staff@example.org", "superadmin")
    login(client, member.email)
    assert client.get("/admin/admin-user/list").status_code == 200
    member.role = "viewer"
    db.commit()
    assert client.get("/admin/admin-user/list").status_code == 403
    member.is_active = False
    db.commit()
    assert client.get("/admin/").status_code == 403
    member.is_active = True
    db.get(User, member.user_id).is_active = False
    db.commit()
    assert client.get("/admin/").status_code == 403


def test_dashboard_account_deletion_requires_staff_access_to_end_first(site):
    client, db = site
    member = create_staff(db, "staff@example.org", "superadmin")
    token = login(client, member.email)
    response = client.post(
        "/api/v1/auth/me/deletion",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "dashboard-password"},
    )
    assert response.status_code == 409
    assert client.get("/admin/user/list").status_code == 200


def test_linking_preserves_the_staff_record_and_grants(site):
    _, db = site
    email = "existing@example.org"
    user = User(email=email, username="existing", password_hash=get_password_hash("dashboard-password"))
    staff = AdminUser(email=email, role="admin", is_active=False)
    db.add_all([user, staff])
    db.flush()
    db.add(StaffGrant(admin_user_id=staff.id, permission="see_audit"))
    db.commit()
    with pytest.raises(SystemExit):
        bootstrap.main([email, str(uuid.uuid4())])
    bootstrap.main([email, str(user.id)])
    bootstrap.main([email, str(user.id)])
    db.refresh(staff)
    assert staff.user_id == user.id and staff.role == "admin" and not staff.is_active
    assert db.query(StaffGrant).one().admin_user_id == staff.id


def test_staff_sign_in_is_recorded(site):
    client, db = site
    member = create_staff(db, "staff@example.org", "support")
    login(client, member.email)
    entry = db.query(AdminAction).filter_by(action="sign_in").one()
    assert entry.admin_email == member.email and entry.row_id == str(member.id)
    db.refresh(member)
    assert member.last_login_at is not None


def test_new_staff_have_no_previous_console_password(site):
    _, db = site
    member = create_staff(db, "new-staff@example.org", "support")
    assert not verify_password("dashboard-password", member.password_hash)


def test_other_sign_ins_are_not_recorded(site):
    client, db = site
    body = {"email": "user@example.org", "password": "dashboard-password"}
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 201
    login(client, "user@example.org")
    member = create_staff(db, "stopped@example.org", "support")
    member.is_active = False
    db.commit()
    login(client, member.email)
    assert db.query(AdminAction).filter_by(action="sign_in").count() == 0


def test_a_late_save_returns_to_its_page(site):
    client, _ = site
    page = "http://testserver/admin/user/edit/1?tab=plan"
    response = client.post("/admin/user/edit/1", headers={"referer": page})
    assert response.headers["location"] == "/login?next=%2Fadmin%2Fuser%2Fedit%2F1%3Ftab%3Dplan"
    response = client.post("/admin/user/edit/1", headers={"referer": "https://elsewhere.example/admin/"})
    assert response.headers["location"] == "/login?next=%2Fadmin%2F"


def test_staff_passwords_need_twelve_characters(site):
    client, db = site
    member = create_staff(db, "staff@example.org", "support")
    headers = {"Authorization": f"Bearer {login(client, member.email)}"}
    body = {"current_password": "dashboard-password", "new_password": "short-pass"}
    response = client.post("/api/v1/auth/change-password", headers=headers, json=body)
    assert response.status_code == 400
    body["new_password"] = "a-long-enough-password"
    assert client.post("/api/v1/auth/change-password", headers=headers, json=body).status_code == 200


def test_bootstrap_refuses_a_second_link_to_one_account(site):
    _, db = site
    member = create_staff(db, "staff@example.org", "support")
    db.get(User, member.user_id).email = "renamed@example.org"
    db.add(AdminUser(email="renamed@example.org", role="viewer"))
    db.commit()
    with pytest.raises(SystemExit, match="already linked"):
        bootstrap.main(["renamed@example.org", str(member.user_id)])


@pytest.mark.parametrize("standing", ["active", "suspended", "trashed", "pending", "unlinked", "renamed"])
def test_reactivating_staff_requires_the_same_eligible_dashboard_account(site, standing):
    client, db = site
    operator = create_staff(db, "operator@example.org", "superadmin")
    member = create_staff(db, "colleague@example.org", "support")
    user = db.get(User, member.user_id)
    member.is_active = False
    if standing == "unlinked":
        member.user_id = None
    elif standing == "renamed":
        user.email = "changed@example.org"
    elif standing == "suspended":
        user.is_active = False
    db.commit()
    if standing == "trashed":
        account_deletion.trash(db, user.id, operator.email)
    elif standing == "pending":
        account_deletion.request(db, user)

    login(client, operator.email)
    saved = client.post(f"/admin/admin-user/edit/{member.id}", data={"is_active": "y"})
    assert saved.status_code == (302 if standing == "active" else 400)
    db.refresh(member)
    assert member.is_active == (standing == "active")
    assert member.user_id == (None if standing == "unlinked" else user.id)
    changes = db.query(AdminAction).filter_by(action="update", row_id=str(member.id)).all()
    if standing == "active":
        assert len(changes) == 1
        assert changes[0].changes == {"is_active": True, "was": {"is_active": False}}
    else:
        assert changes == []
