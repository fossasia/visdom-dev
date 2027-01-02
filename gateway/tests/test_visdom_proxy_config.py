# Copyright 2017-present, The Visdom Authors
"""Both reverse-proxy configs must keep unscoped /vis/ traffic off visdom."""

import posixpath
import re
import shlex
from pathlib import Path
from urllib.parse import unquote

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIGS = [
    pytest.param(REPO_ROOT / "deploy" / "nginx.conf.template", id="docker-proxy"),
    pytest.param(REPO_ROOT / "nginx" / "visdom-dev.conf", id="local-nginx"),
]

_VAR_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_MAP_RE = re.compile(r'map\s+(".*?"|\S+)\s+\$([A-Za-z_][A-Za-z0-9_]*)\s*\{([^}]*)\}', re.DOTALL)


def _normalize_nginx_uri(raw_path: str) -> str:
    """Match nginx percent-decoding, merge_slashes, and dot-segment resolution."""
    path = unquote(raw_path.split("?", 1)[0])
    collapsed = re.sub(r"/+", "/", path)
    trailing = collapsed.endswith("/") and collapsed != "/"
    resolved = posixpath.normpath(collapsed)
    if trailing and not resolved.endswith("/"):
        resolved += "/"
    return resolved


def _parse_maps(text: str) -> dict[str, tuple[str, list[tuple[str, str]]]]:
    maps = {}
    for source, target, body in _MAP_RE.findall(text):
        entries = []
        for raw_line in body.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            tokens = shlex.split(line.rstrip(";"))
            if len(tokens) == 2:
                entries.append((tokens[0], tokens[1]))
        maps[target] = (source.strip('"'), entries)
    return maps


def _sub_vars(template: str, env: dict[str, str], match: re.Match | None = None) -> str:
    groups = match.groupdict() if match is not None else {}
    return _VAR_RE.sub(
        lambda m: groups[m.group(1)] if m.group(1) in groups else env.get(m.group(1), ""),
        template,
    )


def _eval_map(expr: str, entries: list[tuple[str, str]], env: dict[str, str]) -> str:
    value = _sub_vars(expr, env)
    default_val = ""
    for key, out in entries:
        if key == "default":
            default_val = out
            continue
        if key.startswith("~"):
            pattern = key[1:].replace("(?<", "(?P<")
            match = re.search(pattern, value)
            if match:
                return _sub_vars(out, env, match)
        elif value.lower() == key.lower():
            return _sub_vars(out, env)
    return _sub_vars(default_val, env)


def _parse_locations(text: str) -> list[tuple[str, str, str]]:
    """Extract top-level location blocks in order: (modifier, pattern, body)."""
    locations = []
    loc_re = re.compile(r"location\s+(=|~\*|~|\^~)?\s*(\S+)\s*\{")
    pos = 0
    while True:
        match = loc_re.search(text, pos)
        if not match:
            break
        mod = match.group(1) or ""
        pattern = match.group(2)
        depth = 1
        cursor = match.end()
        while cursor < len(text) and depth > 0:
            if text[cursor] == "{":
                depth += 1
            elif text[cursor] == "}":
                depth -= 1
            cursor += 1
        locations.append((mod, pattern, text[match.end() : cursor - 1]))
        pos = cursor
    return locations


def _match_location(uri: str, locations: list[tuple[str, str, str]]) -> tuple[str, str, str]:
    exact = next((loc for loc in locations if loc[0] == "=" and uri == loc[1]), None)
    if exact is not None:
        return exact

    longest_prefix = None
    for loc in locations:
        mod, pat, _ = loc
        if mod in ("", "^~") and uri.startswith(pat):
            if longest_prefix is None or len(pat) > len(longest_prefix[1]):
                longest_prefix = loc

    if longest_prefix is not None and longest_prefix[0] == "^~":
        return longest_prefix

    for loc in locations:
        mod, pat, _ = loc
        if mod == "~" and re.search(pat.replace("(?<", "(?P<"), uri):
            return loc
        if mod == "~*" and re.search(pat.replace("(?<", "(?P<"), uri, re.IGNORECASE):
            return loc

    assert longest_prefix is not None, f"no location matched {uri!r}"
    return longest_prefix


def _strip_nested_blocks(body: str) -> str:
    """Keep only top-level directives inside a location body (ignore nested `{...}` blocks)."""
    out = []
    depth = 0
    for ch in body:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _apply_rewrite(top_level_body: str, uri: str, query: str, raw_target: str) -> str:
    """Apply the first matching nginx `rewrite <pat> <repl> break;`, else forward raw_target."""
    match = re.search(r"(?m)^\s*rewrite\s+(\S+)\s+(\S+)\s+break\s*;", top_level_body)
    if not match:
        return raw_target
    pattern, replacement = match.group(1), match.group(2)
    py_repl = re.sub(r"\$(\d+)", r"\\\1", replacement)
    rewritten, count = re.subn(pattern, py_repl, uri, count=1)
    if not count:
        return raw_target
    if replacement.endswith("?"):
        return rewritten[:-1]
    return f"{rewritten}?{query}" if query else rewritten


def _simulate_vis_request(config_path: Path, method: str, raw_target: str, workspace_header: str = "") -> dict:
    text = config_path.read_text(encoding="utf-8")
    maps = _parse_maps(text)
    locations = _parse_locations(text)
    query = raw_target.split("?", 1)[1] if "?" in raw_target else ""
    uri = _normalize_nginx_uri(raw_target)

    env = {
        "request_uri": raw_target,
        "uri": uri,
        "request_method": method,
        "http_x_visdom_workspace": workspace_header,
    }
    for name in (
        "shard_key_path",
        "shard_key",
        "is_visdom_socket",
        "is_visdom_asset_uri",
        "is_visdom_asset_raw",
        "is_visdom_asset",
        "visdom_missing_workspace",
    ):
        assert name in maps, f"{name} map missing from {config_path}"
        expr, entries = maps[name]
        env[name] = _eval_map(expr, entries, env)

    mod, pattern, body = _match_location(uri, locations)
    loc_match = None
    if mod == "~":
        loc_match = re.search(pattern.replace("(?<", "(?P<"), uri)
    elif mod == "~*":
        loc_match = re.search(pattern.replace("(?<", "(?P<"), uri, re.IGNORECASE)

    if "deny all;" in body and "allow " not in body:
        return {"action": "deny", "status": 403, "location": (mod, pattern), "env": env}

    if re.search(r"if\s*\(\s*\$visdom_missing_workspace\s*\)\s*\{\s*return\s+400\b", body):
        if env["visdom_missing_workspace"] == "1":
            return {"action": "reject_missing_workspace", "status": 400, "location": (mod, pattern), "env": env}

    top_level_body = _strip_nested_blocks(body)
    top_level_return = re.search(r"(?m)^\s*return\s+(\d{3})\b", top_level_body)
    if top_level_return:
        status_code = int(top_level_return.group(1))
        return {"action": "return", "status": status_code, "location": (mod, pattern), "env": env}

    assert re.search(r"\bproxy_pass\s+http://visdom_server\s*;", top_level_body), (
        f"location {(mod, pattern)!r} does not proxy to visdom_server"
    )
    upstream_target = _apply_rewrite(top_level_body, uri, query, raw_target)
    ws_header_match = re.search(r"(?m)^\s*proxy_set_header\s+X-Visdom-Workspace\s+(\S+)\s*;", top_level_body)
    if ws_header_match:
        upstream_workspace = _sub_vars(ws_header_match.group(1), env, loc_match)
    else:
        upstream_workspace = workspace_header
    return {
        "action": "proxy",
        "status": 200,
        "location": (mod, pattern),
        "env": env,
        "upstream_target": upstream_target,
        "upstream_workspace": upstream_workspace,
    }


@pytest.mark.parametrize("config_path", CONFIGS)
def test_unscoped_visdom_requests_without_workspace_are_rejected(config_path):
    cases = [
        ("GET", "/vis/", ""),
        ("POST", "/vis/events", ""),
        ("POST", "/vis/update", ""),
        ("POST", "/vis/save", ""),
        ("POST", "/vis/upload_env", ""),
        ("POST", "/vis/delete_env", ""),
        ("POST", "/vis/fork_env", ""),
        ("POST", "/vis/restore_run", ""),
        ("POST", "/vis/close", ""),
        ("POST", "/vis/win_exists", ""),
        ("POST", "/vis/win_data", ""),
        ("POST", "/vis/env_state", ""),
        ("GET", "/vis/env/main", ""),
        ("POST", "/vis/env/main", ""),
        ("GET", "/vis/compare/a+b", ""),
        ("POST", "/vis/compare/a+b", ""),
        ("POST", "/vis/experiments/log", ""),
        ("POST", "/vis/experiments/search", ""),
        ("POST", "/vis/experiments/compare", ""),
        ("POST", "/vis/experiments/suggest", ""),
        ("POST", "/vis/experiments/hparams", ""),
        ("POST", "/vis/experiments/hparams/update", ""),
        ("GET", "/vis/experiments/tags", ""),
        ("POST", "/vis/experiments/tags", ""),
        ("GET", "/vis/socket", ""),
        ("GET", "/vis/vis_socket", ""),
        ("GET", "/vis/socket_wrap", ""),
        ("POST", "/vis/socket_wrap", ""),
        ("POST", "/vis/vis_socket_wrap", ""),
        ("GET", "/vis/w/alpha", ""),
        ("POST", "/vis/static/../events", ""),
        ("GET", "/vis/static/../env/main", ""),
        ("GET", "/vis/static/%2e%2e/events", ""),
        ("POST", "/vis/static/%2e%2e/events", ""),
        ("GET", "/vis/env/%2e%2e/static/x", ""),
        ("GET", "/vis/static/../user/style.css", ""),
        ("GET", "/vis/static/%2e%2e/user/style.css", ""),
        ("GET", "/vis/static/./js/main.js", ""),
        ("GET", "/vis/static/js/%2E%2E/main.js", ""),
        ("GET", "/vis/user/STYLE.CSS", ""),
        ("GET", "/vis/STATIC/js/main.js", ""),
        ("POST", "/vis/static/js/main.js", ""),
        ("POST", "/vis/user/style.css", ""),
        ("PUT", "/vis/user/style.css", ""),
        ("DELETE", "/vis/static/favicon.png", ""),
        ("POST", "/vis/events", "   "),
        ("POST", "/vis/events", "\t"),
    ]
    for method, path, workspace in cases:
        result = _simulate_vis_request(config_path, method, path, workspace_header=workspace)
        assert result["action"] == "reject_missing_workspace", f"{method} {path} ({workspace!r})"
        assert result["status"] == 400, f"{method} {path} ({workspace!r})"


@pytest.mark.parametrize("config_path", CONFIGS)
def test_shared_browser_assets_stay_reachable_without_workspace(config_path):
    cases = [
        ("GET", "/vis/static/js/main.js?v=12345"),
        ("GET", "/vis/static/js/a..b.js"),
        ("GET", "/vis/static/css/style.css?v=12345"),
        ("GET", "/vis/static/favicon.png"),
        ("GET", "/vis/static/js/mathjax/3.2.2/es5/tex-mml-svg.js"),
        ("HEAD", "/vis/static/js/main.js"),
        ("GET", "/vis/user/style.css"),
        ("GET", "/vis/user/style.css?v=1"),
        ("HEAD", "/vis/user/style.css"),
    ]
    for method, path in cases:
        result = _simulate_vis_request(config_path, method, path, workspace_header="")
        assert result["action"] == "proxy", f"{method} {path}"
        assert result["env"]["is_visdom_asset"] == "1", f"{method} {path}"
        assert result["upstream_target"] == path, f"{method} {path}"


@pytest.mark.parametrize("config_path", CONFIGS)
def test_browser_workspace_routes_rewrite_and_shard_consistently(config_path):
    cases = [
        ("GET", "/vis/w/alpha/", "alpha", "/vis/"),
        ("GET", "/vis/w/alpha/env/main?view=one", "alpha", "/vis/env/main?view=one"),
        ("POST", "/vis/w/alpha/env/main", "alpha", "/vis/env/main"),
        ("POST", "/vis/w/alpha/experiments/tags", "alpha", "/vis/experiments/tags"),
        ("GET", "/vis/w/alpha/error/500", "alpha", "/vis/error/500"),
        ("GET", "/vis/w/alpha/socket", "alpha", "/vis/socket"),
        ("POST", "/vis/w/alpha/socket_wrap", "alpha", "/vis/socket_wrap"),
    ]
    for method, path, expected_shard, expected_upstream in cases:
        result = _simulate_vis_request(config_path, method, path, workspace_header="")
        assert result["action"] == "proxy", f"{method} {path}"
        assert result["env"]["shard_key"] == expected_shard, f"{method} {path}"
        assert result["upstream_workspace"] == expected_shard, f"{method} {path}"
        assert result["upstream_target"] == expected_upstream, f"{method} {path}"


@pytest.mark.parametrize("config_path", CONFIGS)
def test_client_requests_with_workspace_header_are_proxied_and_sharded(config_path):
    cases = [
        ("GET", "/vis/"),
        ("POST", "/vis/events"),
        ("POST", "/vis/update"),
        ("POST", "/vis/env_state"),
        ("POST", "/vis/experiments/log"),
        ("GET", "/vis/vis_socket"),
        ("POST", "/vis/vis_socket_wrap"),
    ]
    for method, path in cases:
        result = _simulate_vis_request(config_path, method, path, workspace_header="alpha")
        assert result["action"] == "proxy", f"{method} {path}"
        assert result["env"]["shard_key"] == "alpha", f"{method} {path}"
        assert result["upstream_workspace"] == "alpha", f"{method} {path}"
        assert result["upstream_target"] == path, f"{method} {path}"


@pytest.mark.parametrize("config_path", CONFIGS)
def test_internal_endpoints_remain_denied(config_path):
    paths = [
        "/vis/_activity",
        "/vis/_metrics",
        "/vis/_evict",
        "/vis/_retire",
        "/vis/_drop",
        "/vis/w/alpha/_activity",
        "/vis/w/alpha/_metrics",
        "/vis/w/alpha/_evict",
        "/vis/w/alpha/_retire",
        "/vis/w/alpha/_drop",
    ]
    for path in paths:
        result = _simulate_vis_request(config_path, "GET", path, workspace_header="alpha")
        assert result["action"] == "deny", path
        assert result["status"] == 403, path


@pytest.mark.parametrize("config_path", CONFIGS)
def test_missing_workspace_check_runs_before_auth_verify_and_keeps_socket_bypass(config_path):
    text = config_path.read_text(encoding="utf-8")
    locations = _parse_locations(text)
    vis_prefix = next(body for mod, pat, body in locations if mod == "" and pat == "/vis/")
    ws_regex = next(body for mod, pat, body in locations if pat.startswith("^/vis/w/(?<ws_slug>"))

    missing_idx = vis_prefix.index("if ($visdom_missing_workspace)")
    auth_idx = vis_prefix.index("auth_request /_auth_verify;")
    assert missing_idx < auth_idx

    for block in (vis_prefix, ws_regex):
        assert "set $fresh_socket_auth $is_visdom_socket;" in block
        assert "auth_request /_auth_verify;" in block


def test_verify_endpoint_does_not_check_workspace_so_proxy_must_gate_unscoped_paths(client, make_user, make_workspace):
    """auth/verify only checks credential validity; users with zero workspaces or
    workspace-scoped keys pass it, so nginx cannot forward headerless /vis/ calls."""
    zero_ws_user = make_user()
    owner = make_user()
    ws = make_workspace(owner)
    ws_key = client.post(
        "/api/v1/keys",
        json={"name": "scoped", "scope": "workspace", "workspace_ids": [ws["id"]]},
        headers=owner["headers"],
    ).json()["raw_key"]

    zero_token = zero_ws_user["headers"]["Authorization"].split(" ", 1)[1]
    client.cookies.clear()
    as_zero_ws = client.get("/api/v1/auth/verify", headers={"Cookie": f"session_token={zero_token}"})
    client.cookies.clear()
    as_scoped_key = client.get("/api/v1/auth/verify", headers={"X-API-KEY": ws_key})

    assert as_zero_ws.status_code == 200
    assert as_zero_ws.json()["auth"] == "session"
    assert as_scoped_key.status_code == 200
    assert as_scoped_key.json()["auth"] == "api_key"
