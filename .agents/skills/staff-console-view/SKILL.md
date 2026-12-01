---
name: staff-console-view
description: Use when adding or changing a model view, custom page or action in the staff console.
---

# Change a staff console view

1. Set visibility, actions and editable fields for `viewer`, `support`, `admin` and `superadmin` in the role tables. For a grantable permission, use `permissions.has(request, permission)`. The audit trail checks `permissions.SEE_AUDIT`. [Roles](../../../gateway/app/admin/roles.py) · [Grants](../../../gateway/app/admin/permissions.py)
2. For a model view, use `RoleScopedView` for reading or `ChangeableView` for editing. Keep the per-request checks for the actions you enable, such as `check_can_edit`. If you override `on_model_change` on a `ChangeableView`, await the parent hook. It checks editable fields and captures their previous values for the audit entry. Add the view to `VIEWS`. [Model views and registration](../../../gateway/app/admin/panel.py)
3. For a custom `BaseView`, use the same `_allowed(request)` in `is_visible`, `is_accessible` and the exposed handler. The handler check protects direct requests. Add the Jinja template beside the other staff pages and register the view with `admin.add_view` in `mount_admin`. [Custom views](../../../gateway/app/admin/panel.py) · [Staff templates](../../../gateway/app/admin/templates/sqladmin)
4. Model forms record changes through `StaffAuditBackend`. After a custom action commits a change, call `_record_action(request, action, model, row_id, changes)` with fields safe to record. It writes an `AdminAction` in its own session and logs audit failures without failing the request. Give a new action readable text in `sentence()`. [Audit backend](../../../gateway/app/admin/audit.py) · [Custom action helper](../../../gateway/app/admin/panel.py) · [Audit wording](../../../gateway/app/admin/wording.py)
5. Check what allowed and denied roles see in the menu and get at the direct URL. For writes, check the saved row, the audit entry and what happens when the action changes nothing. [Page tests](../../../gateway/tests/test_admin_pages.py) · [Custom action tests](../../../gateway/tests/test_admin_limit_bypass.py) · [Wording tests](../../../gateway/tests/test_audit_wording.py)
