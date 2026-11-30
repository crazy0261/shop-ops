"""架构约束：domain 层不得依赖 Web 框架或 ORM。"""

from __future__ import annotations

import ast
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[1]
DOMAINS_ROOT = SERVER_ROOT / "app" / "domains"
FORBIDDEN_ROOTS = {"fastapi", "sqlalchemy"}


def _domain_files() -> list[Path]:
    return sorted(DOMAINS_ROOT.glob("*/domain/**/*.py"))


def test_domain_layer_exists() -> None:
    assert _domain_files(), "至少需要一个 domains/<域>/domain 包"


def test_domain_layer_has_no_framework_or_orm_imports() -> None:
    offenders: list[str] = []
    for path in _domain_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in FORBIDDEN_ROOTS:
                        offenders.append(f"{path}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in FORBIDDEN_ROOTS:
                    offenders.append(f"{path}: from {node.module} import ...")
    assert not offenders, "domain 层出现禁用依赖：\n" + "\n".join(offenders)
