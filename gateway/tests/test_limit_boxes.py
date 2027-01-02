# Copyright 2017-present, The Visdom Authors
import sys

import pytest
import wtforms
from markupsafe import Markup

from app import billing
from app.admin.limit_boxes import FeatureLines, LimitsField


class _FormData(dict):
    def getlist(self, key):
        value = self.get(key)
        if value is None:
            return []
        return value if isinstance(value, list) else [value]


class _PlanForm(wtforms.Form):
    limits = LimitsField("Limits")
    features = FeatureLines("Features")


def _all_limit_inputs(**overrides):
    data = {f"limits-{key}": "10" for key in billing.LIMIT_KEYS}
    for key, value in overrides.items():
        data[f"limits-{key}"] = value
    return data


def _expected_values(**overrides):
    expected = {key: 10 for key in billing.LIMIT_KEYS}
    expected.update(overrides)
    return expected


def _expected_typed(**overrides):
    expected = {key: "10" for key in billing.LIMIT_KEYS}
    expected.update(overrides)
    return expected


def test_widget_renders_zero_blank_and_non_dict_data_with_html_escaping():
    form = _PlanForm(data={"limits": {"workspaces": 0, "members": None}})
    html = form.limits()
    assert isinstance(html, Markup)
    assert '<div class="ap-limits">' in html
    assert 'name="limits-workspaces" value="0"' in html
    assert 'name="limits-members" value=""' in html

    form.limits.data = ["not", "a", "dict"]
    fallback_html = form.limits()
    assert 'name="limits-workspaces" value=""' in fallback_html

    form.limits.name = 'x"><bad>'
    form.limits.typed = {"workspaces": '"<script>alert(1)</script>'}
    invalid_html = form.limits(class_="form-control is-invalid")
    assert '<div class="ap-limits is-invalid">' in invalid_html
    assert 'name="x&#34;&gt;&lt;bad&gt;-workspaces"' in invalid_html
    assert 'value="&#34;&lt;script&gt;alert(1)&lt;/script&gt;"' in invalid_html
    assert "<script>" not in invalid_html


def test_limits_field_process_without_formdata_keeps_initial_data():
    saved = {key: 5 for key in billing.LIMIT_KEYS}
    form = _PlanForm(data={"limits": dict(saved)})

    assert form.limits.data == saved
    assert form.limits.typed is None
    assert form.limits.process_errors == []


def test_limits_field_missing_key_keeps_data_and_records_error():
    saved = {key: 5 for key in billing.LIMIT_KEYS}
    formdata = _FormData(_all_limit_inputs())
    del formdata[f"limits-{billing.LIMIT_KEYS[-1]}"]

    form = _PlanForm(formdata=formdata, data={"limits": dict(saved)})
    assert form.limits.process_errors == ["Every limit must be sent, even when it is left empty."]
    assert form.limits.raw_data == []
    assert form.limits.typed is None
    assert form.limits.data == saved


def test_limits_field_parses_trimmed_whole_numbers_zero_and_blank_as_unlimited():
    formdata = _FormData(
        _all_limit_inputs(
            workspaces=" 0 ",
            members="   ",
            api_keys="\t12 ",
            storage_mb="",
            workspace_storage_mb=" 100 ",
        )
    )
    form = _PlanForm(formdata=formdata)

    assert form.limits.process_errors == []
    assert form.limits.data == _expected_values(
        workspaces=0,
        members=None,
        api_keys=12,
        storage_mb=None,
        workspace_storage_mb=100,
    )
    assert form.limits.typed == _expected_typed(
        workspaces="0",
        members="",
        api_keys="12",
        storage_mb="",
        workspace_storage_mb="100",
    )
    assert form.limits.raw_data == [form.limits.typed]


def test_limits_field_rejects_non_ascii_digits_and_negatives():
    saved = {key: 7 for key in billing.LIMIT_KEYS}
    formdata = _FormData(
        _all_limit_inputs(
            workspaces="\u0663",  # Arabic-Indic digit 3: isdigit() is True, isascii() is False
            members="\u00b2",
            api_keys="-1",
            storage_mb="1.5",
        )
    )
    form = _PlanForm(formdata=formdata, data={"limits": dict(saved)})

    assert len(form.limits.process_errors) == 4
    assert all(
        "must be a whole number of zero or more, or empty for unlimited." in error
        for error in form.limits.process_errors
    )
    assert form.limits.data == saved
    assert form.limits.typed == _expected_typed(
        workspaces="\u0663",
        members="\u00b2",
        api_keys="-1",
        storage_mb="1.5",
    )


def test_limits_field_rejects_oversized_int():
    if not hasattr(sys, "get_int_max_str_digits"):
        pytest.skip("int_max_str_digits is unavailable on this Python version")
    digit_limit = sys.get_int_max_str_digits()
    if digit_limit == 0:
        pytest.skip("int_max_str_digits is disabled")

    saved = {key: 7 for key in billing.LIMIT_KEYS}
    too_long = "9" * (digit_limit + 1)
    formdata = _FormData(_all_limit_inputs(workspace_storage_mb=too_long))
    form = _PlanForm(formdata=formdata, data={"limits": dict(saved)})

    assert len(form.limits.process_errors) == 1
    assert "must be a whole number of zero or more, or empty for unlimited." in form.limits.process_errors[0]
    assert form.limits.data == saved
    assert form.limits.typed == _expected_typed(workspace_storage_mb=too_long)


def test_limits_field_mixed_valid_and_invalid_keeps_entire_saved_data():
    saved = {key: 7 for key in billing.LIMIT_KEYS}
    formdata = _FormData(_all_limit_inputs(workspaces=" 42 ", members="-1"))
    form = _PlanForm(formdata=formdata, data={"limits": dict(saved)})

    assert len(form.limits.process_errors) == 1
    assert "must be a whole number of zero or more, or empty for unlimited." in form.limits.process_errors[0]
    assert form.limits.data == saved
    assert form.limits.typed == _expected_typed(workspaces="42", members="-1")


def test_feature_lines_value_and_process_formdata():
    empty_form = _PlanForm()
    assert empty_form.features._value() == ""

    loaded_form = _PlanForm(data={"features": ["First line", "Second line"]})
    assert loaded_form.features._value() == "First line\nSecond line"

    loaded_form.features.process_formdata([])
    assert loaded_form.features.data == ["First line", "Second line"]

    form = _PlanForm(formdata=_FormData({"features": "  one \n\n  \r\n two  \n"}))
    assert form.features.data == ["one", "two"]
    assert form.features._value() == "  one \n\n  \r\n two  \n"
