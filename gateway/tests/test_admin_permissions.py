# Copyright 2017-present, The Visdom Authors
import uuid
from types import SimpleNamespace

from staff_accounts import create_staff

from app.admin import permissions, roles
from app.models import AdminUser, StaffGrant


def _admin_row(db_session, email: str, role: str = roles.ADMIN, *, is_active: bool = True) -> AdminUser:
    member = create_staff(db_session, email, role)
    if not is_active:
        member.is_active = False
        db_session.commit()
    return member


def _grant_rows(db_session) -> list[tuple[object, ...]]:
    return [
        (row.permission, row.role, row.admin_user_id, row.granted_by)
        for row in db_session.query(StaffGrant).all()
    ]


def test_held_by_only_applies_to_admins_and_merges_valid_grants(db_session):
    admin = _admin_row(db_session, "admin-one@example.com")
    other_admin = _admin_row(db_session, "admin-two@example.com")
    superadmin = _admin_row(db_session, "super-one@example.com", roles.SUPERADMIN)
    support = _admin_row(db_session, "support-one@example.com", roles.SUPPORT)

    db_session.add_all(
        [
            StaffGrant(permission=permissions.SEE_AUDIT, role=roles.ADMIN),
            StaffGrant(permission=permissions.TRASH_ACCOUNTS, role=roles.ADMIN),
            StaffGrant(permission=permissions.TRASH_ACCOUNTS, admin_user_id=admin.id),
            StaffGrant(permission=permissions.DELETE_ACCOUNTS, admin_user_id=other_admin.id),
            StaffGrant(permission="unknown_perm", role=roles.ADMIN),
            StaffGrant(permission="unknown_perm", admin_user_id=admin.id),
            StaffGrant(permission=permissions.DELETE_ACCOUNTS, admin_user_id=superadmin.id),
            StaffGrant(permission=permissions.DELETE_ACCOUNTS, admin_user_id=support.id),
        ]
    )
    db_session.commit()

    assert permissions.held_by(db_session, admin) == [
        permissions.SEE_AUDIT,
        permissions.TRASH_ACCOUNTS,
    ]
    other_held = permissions.held_by(db_session, other_admin)
    assert len(other_held) == 3
    assert set(other_held) == {
        permissions.DELETE_ACCOUNTS,
        permissions.SEE_AUDIT,
        permissions.TRASH_ACCOUNTS,
    }
    assert permissions.held_by(db_session, superadmin) == []
    assert permissions.held_by(db_session, support) == []


def test_has_respects_superadmin_and_session_grants():
    super_req = SimpleNamespace(session={"admin_role": roles.SUPERADMIN})
    assert permissions.has(super_req, permissions.DELETE_ACCOUNTS) is True
    assert permissions.has(super_req, "anything_else") is True

    no_grants = SimpleNamespace(session={"admin_role": roles.ADMIN})
    assert permissions.has(no_grants, permissions.SEE_AUDIT) is False

    none_grants = SimpleNamespace(session={"admin_role": roles.ADMIN, permissions.GRANTS_KEY: None})
    assert permissions.has(none_grants, permissions.SEE_AUDIT) is False

    granted = SimpleNamespace(
        session={"admin_role": roles.ADMIN, permissions.GRANTS_KEY: [permissions.TRASH_ACCOUNTS]}
    )
    assert permissions.has(granted, permissions.TRASH_ACCOUNTS) is True
    assert permissions.has(granted, permissions.SEE_AUDIT) is False


def test_table_lists_active_admins_in_email_order_and_collects_grants(db_session):
    beta = _admin_row(db_session, "beta@example.com")
    alpha = _admin_row(db_session, "alpha@example.com")
    _admin_row(db_session, "inactive@example.com", is_active=False)
    _admin_row(db_session, "helper@example.com", roles.SUPPORT)
    _admin_row(db_session, "boss@example.com", roles.SUPERADMIN)

    db_session.add_all(
        [
            StaffGrant(permission=permissions.SEE_AUDIT, role=roles.ADMIN),
            StaffGrant(permission=permissions.DELETE_ACCOUNTS, admin_user_id=beta.id),
            StaffGrant(permission=permissions.TRASH_ACCOUNTS),
        ]
    )
    db_session.commit()

    current = permissions.table(db_session)
    assert [row.email for row in current["admins"]] == ["alpha@example.com", "beta@example.com"]
    assert [row.id for row in current["admins"]] == [alpha.id, beta.id]
    assert current["group"] == {permissions.SEE_AUDIT}
    assert current["single"] == {(permissions.DELETE_ACCOUNTS, str(beta.id))}


def test_save_updates_grants_ignores_invalid_entries_and_keeps_unlisted_rows(db_session):
    active_admin = _admin_row(db_session, "active@example.com")
    inactive_admin = _admin_row(db_session, "dormant@example.com", is_active=False)
    support = _admin_row(db_session, "support@example.com", roles.SUPPORT)

    db_session.add(StaffGrant(permission=permissions.SEE_AUDIT, admin_user_id=inactive_admin.id))
    db_session.commit()

    changed = permissions.save(
        db_session,
        group={permissions.SEE_AUDIT, "invented_permission"},
        single={
            (permissions.TRASH_ACCOUNTS, str(active_admin.id)),
            (permissions.SEE_AUDIT, str(inactive_admin.id)),
            (permissions.SEE_AUDIT, str(support.id)),
            (permissions.SEE_AUDIT, str(uuid.uuid4())),
            (permissions.SEE_AUDIT, "not-a-uuid"),
            ("invented_permission", str(active_admin.id)),
        },
        by="lead@example.com",
    )

    assert changed == [
        {"granted": True, "permission": permissions.SEE_AUDIT, "to": "every admin"},
        {"granted": True, "permission": permissions.TRASH_ACCOUNTS, "to": "active@example.com"},
    ]

    expected_rows = {
        (permissions.SEE_AUDIT, None, inactive_admin.id, None),
        (permissions.SEE_AUDIT, roles.ADMIN, None, "lead@example.com"),
        (permissions.TRASH_ACCOUNTS, None, active_admin.id, "lead@example.com"),
    }
    rows = _grant_rows(db_session)
    assert len(rows) == 3
    assert set(rows) == expected_rows

    assert (
        permissions.save(
            db_session,
            group={permissions.SEE_AUDIT},
            single={(permissions.TRASH_ACCOUNTS, str(active_admin.id))},
            by="other-lead@example.com",
        )
        == []
    )
    unchanged_rows = _grant_rows(db_session)
    assert len(unchanged_rows) == 3
    assert set(unchanged_rows) == expected_rows

    revoked = permissions.save(db_session, group=set(), single=set(), by="lead@example.com")
    assert revoked == [
        {"granted": False, "permission": permissions.SEE_AUDIT, "to": "every admin"},
        {"granted": False, "permission": permissions.TRASH_ACCOUNTS, "to": "active@example.com"},
    ]
    assert _grant_rows(db_session) == [(permissions.SEE_AUDIT, None, inactive_admin.id, None)]
