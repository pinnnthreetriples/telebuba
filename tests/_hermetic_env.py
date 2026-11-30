"""Keep the operator's shell and ``.env`` out of the settings the suite imports.

Every settings section reads ``<PREFIX>__<FIELD>`` from the process environment when
``core.config`` is imported, and the singleton is built once. A shell that exports
``EMULATOR__ENABLED=true`` therefore changed what ``settings.emulator.enabled`` was for
every test, and a test that asserts the default (or never set the switch itself) failed on
that machine while CI, which sets none, stayed green. The per-field pins in
``tests/conftest.py`` only cover the fields someone already found leaking; this removes the
whole class, before the import that would have read them.

``core.config`` also loads a ``.env`` into the environment, and python-dotenv finds it by
walking UP from ``core/`` — so a git worktree under the main checkout reads the main
checkout's file. ``.env`` is switched off for the suite the same way, or it would put the
variables straight back.

The prefixes come from the ``env_prefix`` declarations in ``core/`` (a source scan, because
the import is exactly what must not happen yet); ``tests/test_hermetic_env.py`` checks the
scan against the live settings classes so it cannot rot.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

import dotenv

if TYPE_CHECKING:
    from collections.abc import MutableMapping

_CORE = Path(__file__).resolve().parent.parent / "core"
_ENV_PREFIX = re.compile(r"""env_prefix\s*=\s*["']([A-Za-z0-9_]+)["']""")


def settings_env_prefixes() -> frozenset[str]:
    """The upper-cased ``env_prefix`` of every settings class under ``core/``."""
    return frozenset(
        match.upper()
        for path in _CORE.rglob("*.py")
        for match in _ENV_PREFIX.findall(path.read_text(encoding="utf-8"))
    )


def drop_ambient_settings(env: MutableMapping[str, str] | None = None) -> list[str]:
    """Remove every environment variable a settings section would read; return their names.

    Names compare case-insensitively, as pydantic-settings matches them.
    """
    target = os.environ if env is None else env
    prefixes = tuple(settings_env_prefixes())
    leaked = [name for name in target if name.upper().startswith(prefixes)]
    for name in leaked:
        del target[name]
    return leaked


def ignore_dotenv() -> None:
    """Make ``core.config``'s ``load_dotenv`` read nothing: CI has no ``.env`` either."""

    def _load_nothing(*_args: object, **_kwargs: object) -> bool:
        return False

    dotenv.load_dotenv = _load_nothing  # ty: ignore[invalid-assignment]
