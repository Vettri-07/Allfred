"""The online world, for the questions his own head and the owner's files cannot answer.

Only the search words leave the PC (to DuckDuckGo and Wikipedia). Pages are fetched read-only as plain text:
no scripts run, nothing is clicked, nothing is sent back. What comes back is untrusted DATA; it is only ever
given to the language model as text to read, and that model has no tools in that call, so a page cannot give orders.
"""
from __future__ import annotations

import html
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html.parser import HTMLParser

log = logging.getLogger("odin.web")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ODIN-local-assistant/1.0"
MAX_BYTES = 600_000


@dataclass
class Source:
    title: str
    url: str
    text: str
    origin: str  # "wikipedia" | "web"


def _get(url: str, timeout: float, accept: str = "text/html,application/json") -> str:
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("only http(s)")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(MAX_BYTES)
        ctype = r.headers.get_content_charset() or "utf-8"
    return raw.decode(ctype, errors="replace")


def _clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


# ---------------------------------------------------------------- DuckDuckGo (HTML endpoint, no key)
def parse_ddg(page: str, n: int = 5) -> list[Source]:
    out: list[Source] = []
    for m in re.finditer(r'<a[^>]+class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a[^>]+class="[^"]*result__a|\Z)', page, re.S):
        href, title, rest = m.group(1), _clean(m.group(2)), m.group(3)
        if "uddg=" in href:
            href = urllib.parse.unquote(href.split("uddg=", 1)[1].split("&", 1)[0])
        elif href.startswith("//"):
            href = "https:" + href
        sn = re.search(r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|td|div)>', rest, re.S)
        snippet = _clean(sn.group(1)) if sn else ""
        if not href.startswith("http") or "duckduckgo.com/y.js" in href or not title:
            continue
        out.append(Source(title, href, snippet, "web"))
        if len(out) >= n:
            break
    return out


def ddg(query: str, timeout: float, n: int = 5) -> list[Source]:
    page = _get("https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query}), timeout)
    return parse_ddg(page, n)


# ---------------------------------------------------------------- Wikipedia (JSON API, no key)
def parse_wiki(js: str) -> list[Source]:
    try:
        pages = (json.loads(js).get("query") or {}).get("pages") or {}
    except json.JSONDecodeError:
        return []
    items = sorted(pages.values(), key=lambda p: p.get("index", 99))
    return [Source(p.get("title", ""), p.get("fullurl") or "https://en.wikipedia.org/?curid=%s" % p.get("pageid"),
                   re.sub(r"\s+", " ", p.get("extract", "")).strip(), "wikipedia")
            for p in items if p.get("extract")]


def wikipedia(query: str, timeout: float, n: int = 2, chars: int = 900) -> list[Source]:
    q = urllib.parse.urlencode({
        "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": n, "prop": "extracts|info", "inprop": "url",
        "exintro": 1, "explaintext": 1, "exchars": chars, "format": "json", "redirects": 1})
    return parse_wiki(_get("https://en.wikipedia.org/w/api.php?" + q, timeout, "application/json"))


# ---------------------------------------------------------------- readable text of a page
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "iframe"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.in_p = False
        self.buf: list[str] = []
        self.paras: list[str] = []

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag in self.SKIP:
            self.skip += 1
        if tag in ("p", "li", "h1", "h2", "h3") and not self.skip:
            self.in_p = True
            self.buf = []

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag in ("p", "li", "h1", "h2", "h3") and self.in_p:
            t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
            if len(t) > 40 or tag.startswith("h"):
                self.paras.append(t)
            self.in_p = False

    def handle_data(self, data):  # noqa: ANN001
        if self.in_p and not self.skip:
            self.buf.append(data)


def page_text(url: str, timeout: float, max_chars: int = 2500) -> str:
    p = _Text()
    p.feed(_get(url, timeout))
    text = "\n".join(p.paras)
    return text[:max_chars]


# ---------------------------------------------------------------- gather
_LEAD = re.compile(r"^(?:please\s+)?(?:what(?:'s| is| are| was| were| does| do)|who(?:'s| is| was| were)|explain|define|describe|tell me about|how (?:does|do|did)|why (?:is|are|does|do|did)|when (?:is|was|did)|where (?:is|are|was)|what(?=\s+(?:a|an|the)\b))\s+(?:(?:a|an|the)\s+)?", re.I)


def clean_query(q: str) -> str:
    """Strip question words so the search sees the topic ("what is rhino 3d" -> "rhino 3d")."""
    c = q.strip().rstrip("?.! ")
    for _ in range(2):
        c = _LEAD.sub("", c).strip()
    c = re.sub(r"\s+(?:is|are|means?)$", "", c, flags=re.I)
    return c or q.strip()


def gather(query: str, timeout: float = 7.0, n: int = 4, deep: bool = False) -> list[Source]:
    """Wikipedia intro + web results for `query` (fetched in parallel). deep=True also reads the top pages."""
    query = clean_query(query)
    with ThreadPoolExecutor(max_workers=3) as ex:
        fw = ex.submit(wikipedia, query, timeout)
        fd = ex.submit(ddg, query, timeout, n + 1)
        res: list[Source] = []
        for f in (fw, fd):
            try:
                res += f.result(timeout=timeout + 2)
            except Exception as e:  # noqa: BLE001
                log.info("web source failed: %s", type(e).__name__)
    seen, out = set(), []
    for s in res:
        key = s.url.split("#")[0].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    out = out[: n + 2]
    if deep:
        webs = [s for s in out if s.origin == "web"][:3]
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {s.url: ex.submit(page_text, s.url, timeout) for s in webs}
            for s in webs:
                try:
                    t = futs[s.url].result(timeout=timeout + 2)
                    if len(t) > len(s.text):
                        s.text = t
                except Exception:  # noqa: BLE001
                    pass
    return [s for s in out if s.text]


def as_context(sources: list[Source], max_chars: int = 3600) -> str:
    """Numbered source text for the language model. Capped so a small local model keeps up."""
    parts, used = [], 0
    for i, s in enumerate(sources, 1):
        t = s.text[: max(300, (max_chars - used) // max(1, len(sources) - i + 1))]
        parts.append(f"[{i}] {s.title} ({s.origin})\n{t}")
        used += len(t)
    return "\n\n".join(parts)
