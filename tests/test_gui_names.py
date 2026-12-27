"""Aucune fenêtre ne doit masquer une fonction de Qt : un bouton nommé « done » empêcherait par exemple QDialog de se fermer."""

from __future__ import annotations

import ast
import importlib
import inspect
import os
import pkgutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QObject  # noqa: E402
from PySide6.QtWidgets import QLayout  # noqa: E402

import shinri_addon_manager.gui as gui  # noqa: E402


def attributes(node: ast.ClassDef) -> dict[str, int]:
    """Ce que cette classe range dans « self », avec la ligne."""
    found: dict[str, int] = {}
    for part in ast.walk(node):
        targets = part.targets if isinstance(part, ast.Assign) else [part.target] if isinstance(part, (ast.AnnAssign, ast.AugAssign)) else []
        for target in (inner for target in targets for inner in ast.walk(target)):
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
                found.setdefault(target.attr, target.lineno)
    return found


@pytest.mark.parametrize("name", [module.name for module in pkgutil.iter_modules(gui.__path__)])
def test_no_attribute_hides_a_qt_function(name):
    module = importlib.import_module(f"{gui.__name__}.{name}")
    hidden = []
    for node in ast.walk(ast.parse(inspect.getsource(module))):
        made = getattr(module, node.name, None) if isinstance(node, ast.ClassDef) else None
        if isinstance(made, type) and issubclass(made, (QObject, QLayout)):
            base = next(kind for kind in made.__mro__ if kind.__module__.startswith("PySide6"))
            hidden += [f"{node.name}.{attribute} (ligne {line})" for attribute, line in attributes(node).items() if hasattr(base, attribute)]
    assert not hidden
