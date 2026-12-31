"""GHSA-f33w-773j-pxxv: broker WebSocket feeds must verify TLS certificates.

Every broker WebSocket adapter carries the user's access token (in the URL,
headers, or an in-band login frame). If the client accepts any certificate, an
attacker on the network path can complete the handshake and harvest the token.
This statically scans the production broker code for TLS-verification bypasses
so a future adapter cannot reintroduce one.
"""

from __future__ import annotations

import ast
from pathlib import Path

BROKER_DIR = Path(__file__).resolve().parents[1] / "broker"


def _broker_modules() -> list[Path]:
    return sorted(
        path for path in BROKER_DIR.rglob("*.py") if "__pycache__" not in path.parts
    )


def _is_false(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def _scan(tree: ast.AST, path: str) -> list[str]:
    found: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "CERT_NONE":
            found.append(f"{path}:{node.lineno}: uses ssl.CERT_NONE")
        elif isinstance(node, ast.Name) and node.id == "CERT_NONE":
            found.append(f"{path}:{node.lineno}: uses CERT_NONE")

        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                call_name = func.attr
            elif isinstance(func, ast.Name):
                call_name = func.id
            else:
                call_name = ""
            if call_name == "create_unverified_context":
                found.append(f"{path}:{node.lineno}: calls create_unverified_context")
            for keyword in node.keywords:
                if keyword.arg in {"check_hostname", "verify"} and _is_false(keyword.value):
                    found.append(f"{path}:{node.lineno}: passes {keyword.arg}=False")

        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr == "check_hostname"
                    and _is_false(node.value)
                ):
                    found.append(f"{path}:{node.lineno}: assigns check_hostname=False")

        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if not isinstance(key, ast.Constant):
                    continue
                if key.value in {"check_hostname", "verify"} and _is_false(value):
                    found.append(f"{path}:{node.lineno}: sets {key.value}=False")

    return found


def test_broker_code_has_no_tls_verification_bypasses():
    violations: list[str] = []
    for path in _broker_modules():
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        violations.extend(_scan(tree, path.relative_to(BROKER_DIR).as_posix()))

    assert violations == [], "TLS verification bypasses found:\n" + "\n".join(violations)


def test_explicit_cert_reqs_always_requires_a_certificate():
    """Any adapter that passes cert_reqs must demand a verified certificate."""
    violations: list[str] = []
    for path in _broker_modules():
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "cert_reqs":
                    if not (isinstance(value, ast.Attribute) and value.attr == "CERT_REQUIRED"):
                        violations.append(
                            f"{path.relative_to(BROKER_DIR).as_posix()}:{node.lineno}: "
                            "cert_reqs is not ssl.CERT_REQUIRED"
                        )

    assert violations == [], "Unverified cert_reqs found:\n" + "\n".join(violations)


def test_definedge_websocket_defaults_to_verified_tls():
    path = BROKER_DIR / "definedge" / "streaming" / "definedge_websocket.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    connect = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "connect"
    )

    positional = connect.args.args
    defaults = connect.args.defaults
    default_by_arg = dict(
        zip((arg.arg for arg in positional[-len(defaults) :]), defaults, strict=True)
    )
    assert isinstance(default_by_arg.get("ssl_verify"), ast.Constant)
    assert default_by_arg["ssl_verify"].value is True
    assert any(
        isinstance(node, ast.Attribute) and node.attr == "CERT_REQUIRED"
        for node in ast.walk(connect)
    )
