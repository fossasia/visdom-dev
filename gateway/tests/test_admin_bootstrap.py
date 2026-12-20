from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.admin import bootstrap
from app.models import AdminUser


VALID_ROLE = next(iter(bootstrap.roles.ROLES))


def setup_bootstrap(monkeypatch, user=None, existing_admin=None, linked_admin=None):
    db = MagicMock()

    admin_query = MagicMock()
    linked_query = MagicMock()
    db.query.side_effect = [admin_query, linked_query]

    (
        admin_query.filter_by.return_value
        .with_for_update.return_value
        .one_or_none.return_value
    ) = existing_admin

    linked_query.filter.return_value.first.return_value = linked_admin

    session = MagicMock()
    session.__enter__.return_value = db

    monkeypatch.setattr(bootstrap, "SessionLocal", lambda: session)

    lock_user = MagicMock(return_value=user)
    monkeypatch.setattr(bootstrap, "lock_confirmed_user", lock_user)

    return db, session, admin_query, linked_query, lock_user


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["staff@example.com"],
        ["staff@example.com", "user-id", "role", "extra"],
    ],
)
def test_main_rejects_wrong_number_of_arguments(argv, monkeypatch):
    session_factory = MagicMock()
    monkeypatch.setattr(bootstrap, "SessionLocal", session_factory)

    with pytest.raises(SystemExit, match="usage:"):
        bootstrap.main(argv)

    session_factory.assert_not_called()


def test_main_rejects_invalid_role(monkeypatch):
    session_factory = MagicMock()
    monkeypatch.setattr(bootstrap, "SessionLocal", session_factory)

    with pytest.raises(SystemExit, match="role must be one of"):
        bootstrap.main(["staff@example.com", "user-id", "invalid-role"])

    session_factory.assert_not_called()


def test_main_rejects_unconfirmed_dashboard_account(monkeypatch):
    db, _, _, _, lock_user = setup_bootstrap(monkeypatch, user=None)

    with pytest.raises(SystemExit, match="No active dashboard account"):
        bootstrap.main(["staff@example.com", "user-id", VALID_ROLE])

    lock_user.assert_called_once_with(db, "user-id", "staff@example.com")
    db.query.assert_not_called()


def test_main_creates_new_admin_user(monkeypatch, capsys):
    user = SimpleNamespace(id="dashboard-user-id")
    db, _, admin_query, _, lock_user = setup_bootstrap(monkeypatch, user=user)

    bootstrap.main(["  NEW@EXAMPLE.COM ", user.id, VALID_ROLE])

    lock_user.assert_called_once_with(db, user.id, "new@example.com")
    admin_query.filter_by.assert_called_once_with(email="new@example.com")

    created_admin = db.add.call_args.args[0]
    assert isinstance(created_admin, AdminUser)
    assert created_admin.email == "new@example.com"
    assert created_admin.role == VALID_ROLE
    assert created_admin.user_id == user.id

    db.commit.assert_called_once()
    assert capsys.readouterr().out == (
        f"Linked new@example.com as {VALID_ROLE}.\n"
    )


def test_main_updates_existing_admin_user(monkeypatch, capsys):
    user = SimpleNamespace(id="dashboard-user-id")
    existing_admin = AdminUser(
        email="staff@example.com",
        role="support",
        is_active=False,
    )

    db, _, _, _, _ = setup_bootstrap(
        monkeypatch,
        user=user,
        existing_admin=existing_admin,
    )

    bootstrap.main(["staff@example.com", user.id, VALID_ROLE])

    assert existing_admin.user_id == user.id
    assert existing_admin.role == VALID_ROLE
    assert existing_admin.is_active is True

    db.add.assert_not_called()
    db.commit.assert_called_once()
    assert capsys.readouterr().out == (
        f"Linked staff@example.com as {VALID_ROLE}.\n"
    )


def test_main_preserves_existing_role_when_role_is_omitted(monkeypatch):
    user = SimpleNamespace(id="dashboard-user-id")
    existing_admin = AdminUser(
        email="staff@example.com",
        role="support",
        is_active=False,
    )

    db, _, _, _, _ = setup_bootstrap(
        monkeypatch,
        user=user,
        existing_admin=existing_admin,
    )

    bootstrap.main(["staff@example.com", user.id])

    assert existing_admin.user_id == user.id
    assert existing_admin.role == "support"
    assert existing_admin.is_active is False
    db.commit.assert_called_once()


def test_main_requires_role_for_new_admin_user(monkeypatch):
    user = SimpleNamespace(id="dashboard-user-id")
    db, _, _, linked_query, _ = setup_bootstrap(monkeypatch, user=user)

    with pytest.raises(SystemExit, match="Choose a role"):
        bootstrap.main(["new@example.com", user.id])

    db.add.assert_not_called()
    db.commit.assert_not_called()
    linked_query.filter.assert_not_called()


def test_main_rejects_admin_linked_to_another_dashboard_account(monkeypatch):
    user = SimpleNamespace(id="dashboard-user-id")
    existing_admin = AdminUser(
        email="staff@example.com",
        role="support",
    )
    existing_admin.user_id = "another-dashboard-user-id"

    db, _, _, linked_query, _ = setup_bootstrap(
        monkeypatch,
        user=user,
        existing_admin=existing_admin,
    )

    with pytest.raises(SystemExit, match="already belongs to another dashboard account"):
        bootstrap.main(["staff@example.com", user.id, VALID_ROLE])

    linked_query.filter.assert_not_called()
    db.commit.assert_not_called()


def test_main_rejects_dashboard_account_already_linked_to_another_staff_record(
    monkeypatch,
):
    user = SimpleNamespace(id="dashboard-user-id")
    another_staff = SimpleNamespace(email="another@example.com")

    db, _, _, _, _ = setup_bootstrap(
        monkeypatch,
        user=user,
        linked_admin=another_staff,
    )

    with pytest.raises(SystemExit, match="already linked to another staff record"):
        bootstrap.main(["new@example.com", user.id, VALID_ROLE])

    db.add.assert_called_once()
    db.commit.assert_not_called()


def test_main_closes_database_session_when_commit_fails(monkeypatch):
    user = SimpleNamespace(id="dashboard-user-id")
    _, session, _, _, _ = setup_bootstrap(monkeypatch, user=user)

    session.__enter__.return_value.commit.side_effect = RuntimeError(
        "database unavailable"
    )

    with pytest.raises(RuntimeError, match="database unavailable"):
        bootstrap.main(["new@example.com", user.id, VALID_ROLE])

    session.__exit__.assert_called_once()
