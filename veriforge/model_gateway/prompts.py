"""Git-backed prompt registry (spec §12.3, FR-010).

Prompts live as versioned YAML files under ``prompts/<name>/v<N>.yaml``:

    name: researcher
    version: 1
    task: draft
    description: ...
    expected_output: json
    known_failure_modes: [...]
    system: |
      ...
    template: |
      TASK: draft
      QUESTION:
      {question}
      ...

The registry resolves the latest (or a pinned) version and renders templates
with ``str.format_map``. Every model call records the prompt version used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

_DEFAULT_DIR = Path(__file__).resolve().parents[1] / "prompts"


class PromptTemplate(BaseModel):
    name: str
    version: int
    task: str = ""
    description: str = ""
    expected_output: str = "text"
    known_failure_modes: list[str] = Field(default_factory=list)
    system: str | None = None
    template: str = ""

    @property
    def ref(self) -> str:
        return f"{self.name}-v{self.version}"

    def render(self, **variables: Any) -> str:
        class _Safe(dict):
            def __missing__(self, key: str) -> str:
                return "{" + key + "}"

        return self.template.format_map(_Safe(variables))


class PromptRegistry:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else _DEFAULT_DIR
        self._cache: dict[str, dict[int, PromptTemplate]] = {}
        # Pins freeze a prompt at the version current at startup: merging a
        # new vX.yaml file no longer changes behaviour mid-process (§7.8).
        self._pins: dict[str, int] = {}
        self._load()
        for name, versions in self._cache.items():
            self._pins[name] = max(versions)

    def _load(self) -> None:
        if not self.root.exists():
            return
        for path in sorted(self.root.glob("*/*.yaml")) + sorted(self.root.glob("*/*.yml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                template = PromptTemplate.model_validate(data)
                self._cache.setdefault(template.name, {})[template.version] = template
            except Exception:  # noqa: BLE001 - a broken prompt must not break startup
                continue

    def pin(self, name: str, version: int | None = None) -> int:
        """Pin ``name`` to ``version`` (default: its latest). Returns the pinned version."""
        target = version if version is not None else max(self._cache.get(name, {}), default=None)
        if target is None:
            raise KeyError(f"prompt not found: {name}")
        self._pins[name] = target
        return target

    def pinned_version(self, name: str) -> int | None:
        return self._pins.get(name)

    def get(self, name: str, version: int | None = None) -> PromptTemplate | None:
        versions = self._cache.get(name)
        if not versions:
            return None
        if version is None:
            version = self._pins.get(name, max(versions))
        return versions.get(version)

    def render(self, name: str, version: int | None = None, **variables: Any) -> PromptTemplate | str:
        template = self.get(name, version)
        if template is None:
            raise KeyError(f"prompt not found: {name}")
        return template.render(**variables)

    def names(self) -> list[str]:
        return sorted(self._cache)

    def versions(self, name: str) -> list[int]:
        return sorted(self._cache.get(name, {}))
