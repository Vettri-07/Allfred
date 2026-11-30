"""Index of apps Odin may launch = Start Menu shortcuts + a few built-ins. Nothing else can be launched by name."""
from __future__ import annotations

import difflib
import json
import logging
import re
import subprocess
import time
from pathlib import Path

from .fuzzy import name_score

log = logging.getLogger("odin.apps")

BUILTIN = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
    "snipping tool": "snippingtool.exe",
}

_UTIL = re.compile(r"reset|export|import|migrat|safe mode|add-?ins|monitor|viewer|control center|command prompt|asset editor|skinned|preferences|uninstall|repair|settings", re.I)
_SKIP = re.compile(r"uninstall|readme|release notes|documentation|\bhelp\b|license|website|manual|support|visit|report a|survey", re.I)

_PS = r"""
$sh = New-Object -ComObject WScript.Shell
$dirs = @("$env:ProgramData\Microsoft\Windows\Start Menu\Programs", "$env:APPDATA\Microsoft\Windows\Start Menu\Programs")
Get-ChildItem $dirs -Recurse -Filter *.lnk -ErrorAction SilentlyContinue | ForEach-Object {
  $t = ''
  try { $t = $sh.CreateShortcut($_.FullName).TargetPath } catch {}
  [pscustomobject]@{ name = $_.BaseName; lnk = $_.FullName; target = $t }
} | ConvertTo-Json -Compress
"""


# Microsoft Store apps (Netflix, WhatsApp...) have no .lnk shortcut: Windows lists them in Get-StartApps and opens them by shell:AppsFolder\<AppID>.
# App Paths lists classic programs that registered an exe name but made no Start Menu shortcut.
_PS_EXTRA = r"""
$o = @()
Get-StartApps -ErrorAction SilentlyContinue | ForEach-Object { $o += [pscustomobject]@{ src = 'store'; name = $_.Name; id = $_.AppID } }
foreach ($k in 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths','HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths','HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths') {
  Get-ChildItem $k -ErrorAction SilentlyContinue | ForEach-Object {
    $p = (Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue).'(default)'
    if ($p) { $o += [pscustomobject]@{ src = 'path'; name = $_.PSChildName; id = ($p -replace '"','') } }
  }
}
ConvertTo-Json -InputObject @($o) -Compress
"""


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


class AppIndex:
    def __init__(self, data_dir: Path, browser_name: str = "", browser_path: str = ""):
        self.cache = Path(data_dir) / "apps_v2.json"
        self.browser_name = browser_name
        self.browser_path = browser_path
        self.entries: list[dict] = []
        self.aliases: dict[str, str] = {}      # spoken shorthand -> app name ("vs code" -> "visual studio code")

    def _q(self, name: str) -> str:
        q = _norm(name)
        return _norm(self.aliases.get(q, q))

    def refresh(self, force: bool = False) -> int:
        if not force and self.cache.exists() and time.time() - self.cache.stat().st_mtime < 86400:
            try:
                self.entries = json.loads(self.cache.read_text(encoding="utf-8"))
                return len(self.entries)
            except Exception:  # noqa: BLE001
                pass
        try:
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _PS],
                capture_output=True, text=True, timeout=60, creationflags=0x08000000,
            ).stdout.strip()
            data = json.loads(out) if out else []
            if isinstance(data, dict):
                data = [data]
        except Exception as e:  # noqa: BLE001
            log.warning("app scan failed: %s", e)
            data = []
        self.entries = [d for d in data if d.get("name") and not _SKIP.search(d["name"])]
        try:
            self.entries += self._extra(self.entries)
        except Exception as e:  # noqa: BLE001
            log.warning("store/app-paths scan failed: %s", e)
        try:
            self.cache.write_text(json.dumps(self.entries), encoding="utf-8")
        except OSError:
            pass
        log.info("indexed %d apps", len(self.entries))
        return len(self.entries)

    @staticmethod
    def _extra(have: list[dict]) -> list[dict]:
        """Store apps and registered programs that have no Start Menu shortcut."""
        out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _PS_EXTRA],
                             capture_output=True, text=True, timeout=60, creationflags=0x08000000).stdout.strip()
        rows = json.loads(out) if out else []
        if isinstance(rows, dict):
            rows = [rows]
        names = {_norm(e["name"]) for e in have}
        targets = {e.get("target", "").lower() for e in have if e.get("target")}
        added: list[dict] = []
        for r in rows:
            nm, ident = (r.get("name") or "").strip(), (r.get("id") or "").strip()
            if not nm or not ident or _SKIP.search(nm):
                continue
            if r.get("src") == "store":
                if _norm(nm) in names or ident.lower().startswith(("http://", "https://")) or re.search(r"\bhow to\b|getting started|tutorial|what'?s new", nm, re.I):
                    continue                                       # web links in the Start list ("How to start Enscape") are not programs
                added.append({"name": nm, "lnk": "shell:AppsFolder\\" + ident, "target": "", "kind": "store"})
            else:
                exe = ident
                base = re.sub(r"\.exe$", "", nm, flags=re.I)
                if exe.lower() in targets or _norm(base) in names or not exe.lower().endswith(".exe") or not Path(exe).exists():
                    continue
                added.append({"name": base, "lnk": exe, "target": exe, "kind": "path"})
            names.add(_norm(added[-1]["name"]))
        return added

    def names(self) -> list[str]:
        """Every program ODIN can open, one name each, sorted."""
        seen, out = set(), []
        for e in sorted(self.entries, key=lambda x: x["name"].lower()):
            k = _norm(e["name"])
            if k not in seen:
                seen.add(k)
                out.append(e["name"])
        return out

    def _score(self, q: str, name: str) -> float:
        n = _norm(name)
        if q == n:
            s = 1.0
        elif n.startswith(q):
            s = 0.95 - min(0.15, 0.003 * (len(n) - len(q)))   # shorter = the main app, not a variant
        elif re.search(r"\b" + re.escape(q) + r"\b", n):
            s = 0.80 - min(0.10, 0.002 * len(n))
        else:
            s = difflib.SequenceMatcher(None, q, n).ratio()
        s = max(s, name_score(q, name) * 0.98)                 # loose: "photo shop", "twin motion", word order, small mishears
        if _UTIL.search(name) and not _UTIL.search(q):
            s -= 0.25                                          # "Reset AutoCAD Settings" is not AutoCAD
        return s

    def find(self, name: str) -> dict | None:
        """Best launchable match -> {'name','open'} or None."""
        q = self._q(name)
        if not q:
            return None
        best: tuple[float, str, str, str] | None = None
        for k, exe in BUILTIN.items():
            s = self._score(q, k)
            if best is None or s > best[0]:
                best = (s, k, exe, exe)
        for e in self.entries:
            s = self._score(q, e["name"])
            # tie-break toward later names (Rhino 8 over Rhino 7)
            if best is None or s > best[0] or (s == best[0] and e["name"] > best[1]):
                best = (s, e["name"], e["lnk"], e.get("target", ""))
        if best and best[0] >= 0.72:
            return {"name": best[1], "open": best[2], "target": best[3], "score": best[0]}
        return None

    def find_ex(self, name: str):
        """Like find(), but when two clearly different programs fit equally well it asks which one.
        -> ("hit", app) | ("ask", [(label, app), ...]) | ("none", None)"""
        q = self._q(name)
        if not q:
            return "none", None
        scored: list[tuple[float, str, dict]] = []
        for k, exe in BUILTIN.items():
            scored.append((self._score(q, k), k, {"name": k, "open": exe, "target": exe}))
        for e in self.entries:
            scored.append((self._score(q, e["name"]), e["name"], {"name": e["name"], "open": e["lnk"], "target": e.get("target", "")}))
        scored.sort(key=lambda t: (-t[0], t[1]), reverse=False)
        scored = [t for t in scored if t[0] >= 0.72]
        if not scored:
            return "none", None
        top = scored[0]
        fam = lambda n: re.sub(r"[\d.\s]+", " ", _norm(n)).strip()   # "Rhino 7" and "Rhino 8" are one family
        rivals = [t for t in scored[1:] if top[0] - t[0] <= 0.04 and fam(t[1]) != fam(top[1])]
        if top[0] >= 0.995 or not rivals:
            # same family: newest version (the later name) wins, as find() does
            same = [t for t in scored if fam(t[1]) == fam(top[1]) and top[0] - t[0] <= 0.001]
            best = max(same, key=lambda t: t[1])
            best[2]["score"] = best[0]
            return "hit", best[2]
        opts, seen = [], set()
        for t in [top, *rivals]:
            if fam(t[1]) in seen:
                continue
            seen.add(fam(t[1]))
            opts.append((t[1], t[2]))
        return ("ask", opts[:3]) if len(opts) > 1 else ("hit", top[2])

    def browser_exe(self) -> str | None:
        if self.browser_path and Path(self.browser_path).exists():
            return self.browser_path
        if not self.browser_name:
            return None
        q = _norm(self.browser_name)
        cands = [e for e in self.entries if e.get("target", "").lower().endswith(".exe") and self._score(q, e["name"]) >= 0.85]
        return cands[0]["target"] if cands else None
