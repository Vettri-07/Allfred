"""Tiny JSON file store: one lock, atomic writes, and a corrupt file is set aside instead of crashing ODIN."""
from __future__ import annotations

import copy
import json
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger("odin.store")


class JsonStore:
    def __init__(self, path: Path, default: dict):
        self.path = Path(path)
        self.default = default
        self.lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> dict:
        with self.lock:
            if not self.path.exists():
                return copy.deepcopy(self.default)
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("not an object")
                for k, v in self.default.items():
                    data.setdefault(k, copy.deepcopy(v))
                return data
            except (OSError, ValueError) as e:
                bad = self.path.with_suffix(self.path.suffix + ".corrupt")
                log.error("%s unreadable (%s); set aside as %s", self.path.name, e, bad.name)
                try:
                    os.replace(self.path, bad)
                except OSError:
                    pass
                return copy.deepcopy(self.default)

    def save(self, data: dict) -> None:
        with self.lock:
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
