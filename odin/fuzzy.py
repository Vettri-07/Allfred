"""Loose name matching, so the owner can say "the harbor folder" or "rino" and ODIN still knows what he means.

Pure logic (no Windows calls) so it can be tested anywhere.
  * name_score(query, name)  - 0..1 how well a spoken name fits a real folder / app / process name
  * decide(ranked)           - hit / ask-which / none
  * match_windows(...)       - which running windows belong to the app named (for closing it)
"""
from __future__ import annotations

import difflib
import re

# words that carry no identity ("open the harbor folder please" -> harbor)
STOP = {
    "the", "a", "an", "my", "our", "your", "folder", "folders", "directory", "dir", "file", "files", "of", "in", "for",
    "please", "app", "application", "program", "window", "windows", "project", "projects", "one", "that", "this",
    "software", "to",
}


def words(s: str) -> list[str]:
    """'HarborCafe_v2-final' -> ['harbor', 'cafe', 'v2', 'final']"""
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)
    return [w for w in re.split(r"[^A-Za-z0-9]+", s.lower()) if w]


def qtokens(s: str) -> list[str]:
    return [w for w in words(s) if w not in STOP]


def _tok(q: str, c: str) -> float:
    if q == c:
        return 1.0
    if len(q) >= 3 and c.startswith(q):
        return 0.92
    if len(c) >= 4 and q.startswith(c) and len(c) >= 0.8 * len(q):   # "photos" is NOT "photoshop"
        return 0.85
    if len(q) >= 4 and q in c:
        return 0.82
    r = difflib.SequenceMatcher(None, q, c).ratio()
    return r * 0.92 if r >= 0.78 else 0.0


def name_score(query: str, name: str) -> float:
    """How well the spoken `query` fits `name`. Word order and case do not matter; extra words in the name cost a little."""
    qt = qtokens(query)
    ct = words(name)
    if not qt or not ct:
        return 0.0
    per = [max(_tok(q, c) for c in ct) for q in qt]
    s = sum(per) / len(qt)
    if min(per) == 0.0:
        s *= 0.9                                    # a word that matches nothing at all
    squash = difflib.SequenceMatcher(None, "".join(qt), "".join(ct)).ratio()
    if squash >= 0.85:                              # "harborcafe" vs "harbor cafe"
        s = max(s, squash * 0.95)
    extra = max(0, len(ct) - len(qt))
    s -= min(0.12, 0.03 * extra)                    # the plainer name wins a tie: "Rhino" over "Rhino Render Settings"
    return max(0.0, min(1.0, s))


def rank(query: str, items: list[tuple[str, object]]) -> list[tuple[float, str, object]]:
    """items = [(name, payload)] -> [(score, name, payload)] best first."""
    out = [(name_score(query, n), n, p) for n, p in items]
    out = [o for o in out if o[0] > 0]
    out.sort(key=lambda o: (-o[0], len(o[1])))
    return out


def decide(ranked: list[tuple[float, str, object]], ask_thr: float = 0.72, margin: float = 0.07, max_ask: int = 3):
    """-> ("hit", payload) | ("ask", [(name, payload), ...]) | ("none", None)"""
    if not ranked or ranked[0][0] < ask_thr:
        return "none", None
    best = ranked[0][0]
    exact = [(n, p) for sc, n, p in ranked if sc >= 0.999]
    if len(exact) == 1:
        return "hit", exact[0][1]                    # one folder carries exactly that name: no doubt
    if len(exact) > 1:
        return "ask", exact[:max_ask]                # same name in several places
    close = [(n, p) for sc, n, p in ranked if best - sc <= margin and sc >= ask_thr]
    if len(close) == 1:
        return "hit", close[0][1]
    return "ask", close[:max_ask]          # several equally good (even identical names in different places): ask


# ---------------------------------------------------------------- closing running apps

# never touched, whatever is said
NEVER_CLOSE = {
    "python", "pythonw", "svchost", "csrss", "winlogon", "dwm", "lsass", "services", "system", "smss",
    "searchhost", "startmenuexperiencehost", "shellexperiencehost", "textinputhost", "sihost", "fontdrvhost",
}
SHELL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "NotifyIconOverflowWindow"}


def stem(path_or_name: str) -> str:
    base = re.split(r"[\\/]", path_or_name)[-1]
    return re.sub(r"\.(exe|lnk)$", "", base, flags=re.I)


def match_windows(names: list[str], wins: list[dict], target_stems: list[str] | None = None, own_pids: set[int] | None = None) -> list[dict]:
    """Which of the visible top-level windows belong to the app called any of `names`?

    wins: [{hwnd, pid, title, exe, cls}]. Tier 1 = the program's own file name (Rhino.exe for "rhino"), which is
    reliable. Tier 2 (only when tier 1 finds nothing) = the window title, for apps hosted by another process
    (Calculator, Settings). A window of the shell (taskbar, desktop) or of ODIN itself is never matched.
    """
    own_pids = own_pids or set()
    target_stems = [t.lower() for t in (target_stems or []) if t]
    cands = [w for w in wins
             if w["pid"] not in own_pids and w.get("cls") not in SHELL_CLASSES
             and stem(w.get("exe") or "").lower() not in NEVER_CLOSE and w.get("title")]

    def exe_hit(w: dict) -> bool:
        st = stem(w.get("exe") or "")
        if not st:
            return False
        if st.lower() in target_stems:
            return True
        return any(name_score(n, st) >= 0.8 for n in names)

    t1 = [w for w in cands if exe_hit(w)]
    if t1:
        return t1
    return [w for w in cands if stem(w.get("exe") or "").lower() == "applicationframehost" and any(name_score(n, w["title"]) >= 0.9 for n in names)] \
        or [w for w in cands if stem(w.get("exe") or "").lower() != "explorer" and any(name_score(n, w["title"]) >= 0.95 for n in names)]
