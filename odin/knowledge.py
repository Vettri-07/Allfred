"""ODIN's own library: everything he has been taught, searchable on this PC.

Sources, all local:
  * <ODIN>/knowledge/            drop any .md .txt .docx .pdf here
  * <ODIN>/knowledge/learned/    what he studied or looked up online (written by ODIN, so he answers offline next time)
  * data/notes.md                the notes the owner dictates
  * extra folders               config [knowledge] folders, plus folders the owner told him to learn from by voice
Nothing leaves the machine. Search is BM25 over text chunks (no model download, instant).
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("odin.knowledge")

EXTS = {".md", ".txt", ".docx", ".pdf"}
MAX_FILE = 3 * 1024 * 1024
MAX_FILES = 4000
MAX_CHUNKS = 40000
CHUNK = 700
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages", "$recycle.bin", "appdata"}
STOP = set("""a an the and or but if of to in on at for from by with about as is are was were be been being it its this that these those
i me my mine we our you your he she they them his her their what which who whom when where why how do does did can could would should will
shall may might must not no yes so than then there here have has had into out up down over under again also just very tell say said me""".split())


@dataclass
class Hit:
    path: str
    text: str
    score: float
    coverage: float


def tokens(s: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", s.lower()):
        if w in STOP or len(w) < 2:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]                                     # crude plural strip: files -> file
        out.append(w)
    return out


def read_file(p: Path) -> str:
    ext = p.suffix.lower()
    if ext in (".md", ".txt"):
        return p.read_text(encoding="utf-8", errors="replace")
    if ext == ".docx":
        with zipfile.ZipFile(p) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", "", xml).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return ""
        r = PdfReader(str(p))
        return "\n".join((pg.extract_text() or "") for pg in r.pages[:80])
    return ""


def chunk_text(text: str) -> list[str]:
    paras = [re.sub(r"[ \t]+", " ", x).strip() for x in re.split(r"\n\s*\n|\r\n\s*\r\n", text)]
    out, cur = [], ""
    for p in paras:
        if not p:
            continue
        while len(p) > CHUNK * 1.6:                       # a very long paragraph: cut on a sentence end
            cut = p.rfind(". ", 0, CHUNK)
            cut = cut + 1 if cut > 200 else CHUNK
            out.append((cur + " " + p[:cut]).strip() if cur else p[:cut])
            cur, p = "", p[cut:].strip()
        if len(cur) + len(p) + 1 <= CHUNK:
            cur = (cur + "\n" + p).strip()
        else:
            if cur:
                out.append(cur)
            cur = p
    if cur:
        out.append(cur)
    return [c for c in out if len(c) > 25]


class Knowledge:
    def __init__(self, data_dir: Path, folders: list[Path]):
        self.data_dir = Path(data_dir)
        self.cache = self.data_dir / "knowledge_index.json"
        self.extra_file = self.data_dir / "knowledge_folders.json"
        self.base_folders = list(folders)
        self.files: dict[str, dict] = {}               # path -> {mtime, size, chunks:[str]}
        self._lock = threading.Lock()
        self._bm: dict | None = None
        self._last_refresh = 0.0
        self._busy = False
        self._load()

    # ---------------------------------------------------------------- folders
    def folders(self) -> list[Path]:
        out = list(self.base_folders)
        try:
            out += [Path(x) for x in json.loads(self.extra_file.read_text(encoding="utf-8-sig"))]
        except (OSError, json.JSONDecodeError):
            pass
        uniq: list[Path] = []
        for f in out:
            if f not in uniq:
                uniq.append(f)
        return uniq

    def add_folder(self, p: Path) -> bool:
        try:
            cur = json.loads(self.extra_file.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            cur = []
        if str(p) in cur or p in self.base_folders:
            return False
        cur.append(str(p))
        self.extra_file.write_text(json.dumps(cur), encoding="utf-8")
        return True

    # ---------------------------------------------------------------- index
    def _load(self) -> None:
        try:
            self.files = json.loads(self.cache.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.files = {}

    def _save(self) -> None:
        try:
            self.cache.write_text(json.dumps(self.files), encoding="utf-8")
        except OSError:
            pass

    def refresh(self, budget_s: float = 40.0) -> int:
        """Read new / changed files, drop deleted ones. Returns the number of files (re)read."""
        if self._busy:
            return 0
        self._busy = True
        t0 = time.time()
        changed = 0
        seen: set[str] = set()
        try:
            for root in self.folders():
                if not root.exists():
                    continue
                stack = [root]
                while stack and time.time() - t0 < budget_s and len(seen) < MAX_FILES:
                    d = stack.pop()
                    try:
                        kids = [] if d.is_file() else list(d.iterdir())
                    except OSError:
                        continue
                    for k in ([d] if d.is_file() else kids):
                        try:
                            if k.is_dir():
                                if k.name.lower() not in SKIP_DIRS and not k.name.startswith("."):
                                    stack.append(k)
                                continue
                            if k.suffix.lower() not in EXTS or k.name.startswith("_"):
                                continue
                            st = k.stat()
                            if st.st_size > MAX_FILE or st.st_size == 0:
                                continue
                        except OSError:
                            continue
                        key = str(k)
                        seen.add(key)
                        old = self.files.get(key)
                        if old and old["mtime"] == st.st_mtime and old["size"] == st.st_size:
                            continue
                        try:
                            chunks = chunk_text(read_file(k))
                        except Exception as e:  # noqa: BLE001
                            log.info("skip %s: %s", k.name, type(e).__name__)
                            chunks = []
                        self.files[key] = {"mtime": st.st_mtime, "size": st.st_size, "chunks": chunks}
                        changed += 1
            if time.time() - t0 < budget_s:               # a complete pass: forget files that are gone
                for key in list(self.files):
                    if key not in seen:
                        del self.files[key]
                        changed += 1
            if changed:
                self._save()
                with self._lock:
                    self._bm = None
            self._last_refresh = time.time()
            log.info("knowledge: %d files, %d chunks (%d changed) in %.1fs", len(self.files), self.chunk_count(), changed, time.time() - t0)
        finally:
            self._busy = False
        return changed

    def refresh_async(self) -> None:
        threading.Thread(target=self.refresh, daemon=True, name="knowledge").start()

    def chunk_count(self) -> int:
        return sum(len(f["chunks"]) for f in self.files.values())

    # ---------------------------------------------------------------- BM25
    def _build(self) -> dict:
        docs: list[tuple[str, str]] = []
        for path, f in self.files.items():
            for c in f["chunks"]:
                docs.append((path, c))
                if len(docs) >= MAX_CHUNKS:
                    break
        tf: list[dict[str, int]] = []
        df: dict[str, int] = {}
        lens: list[int] = []
        for path, text in docs:
            toks = tokens(Path(path).stem.replace("_", " ").replace("-", " ") + " " + text)
            c: dict[str, int] = {}
            for t in toks:
                c[t] = c.get(t, 0) + 1
            tf.append(c)
            lens.append(len(toks) or 1)
            for t in c:
                df[t] = df.get(t, 0) + 1
        n = len(docs)
        avg = (sum(lens) / n) if n else 1.0
        idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        return {"docs": docs, "tf": tf, "lens": lens, "avg": avg, "idf": idf}

    def search(self, query: str, k: int = 3, min_coverage: float = 0.6) -> list[Hit]:
        q = list(dict.fromkeys(tokens(query)))
        if not q or not self.files:
            return []
        with self._lock:
            if self._bm is None:
                self._bm = self._build()
            bm = self._bm
        idf = bm["idf"]
        known = [t for t in q if t in idf]
        if not known:
            return []
        total_idf = sum(idf.get(t, math.log(1 + 0.5 / 1.5)) for t in q)    # unseen words still count against coverage
        k1, b = 1.5, 0.75
        scored: list[tuple[float, float, int]] = []
        for i, c in enumerate(bm["tf"]):
            hit = [t for t in known if t in c]
            if not hit:
                continue
            s = 0.0
            for t in hit:
                f = c[t]
                s += idf[t] * f * (k1 + 1) / (f + k1 * (1 - b + b * bm["lens"][i] / bm["avg"]))
            cov = sum(idf[t] for t in hit) / total_idf
            scored.append((s, cov, i))
        scored.sort(reverse=True)
        out: list[Hit] = []
        for s, cov, i in scored[: k * 3]:
            if cov < min_coverage:
                continue
            path, text = bm["docs"][i]
            out.append(Hit(path, text, s, cov))
            if len(out) >= k:
                break
        return out

    # ---------------------------------------------------------------- learned notes (written by ODIN)
    def save_learned(self, folder: Path, title: str, body: str, urls: list[str]) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "note"
        p = folder / f"{slug}.md"
        head = f"# {title}\n\nLearned online on {time.strftime('%Y-%m-%d')}.\n\n"
        src = "\n\nSources: " + ", ".join(urls[:4]) if urls else ""
        p.write_text(head + body.strip() + src + "\n", encoding="utf-8")
        return p
