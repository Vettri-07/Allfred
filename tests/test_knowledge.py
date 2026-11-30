"""Local library (BM25) and web-result parsing - pure, no network.   python tests/test_knowledge.py"""
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import knowledge, web  # noqa: E402

fails = 0


def check(name: str, cond: bool) -> None:
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    kdir = tmp / "knowledge"
    (kdir / "learned").mkdir(parents=True)
    (tmp / "data").mkdir()
    (kdir / "rhino_tips.md").write_text(
        "# Rhino tips\n\nUse the Gumball to move objects along an axis. Press F10 to turn on control points for a curve.\n\n"
        "Grasshopper is the visual programming plugin inside Rhino. Sliders feed numbers into components.\n")
    (kdir / "origami.txt").write_text("The Origami pattern folds a cylinder into diamond facets. the owner is making a hexagonal cylinder 30 feet 6 inches long at 1:100 scale.\n")
    with zipfile.ZipFile(kdir / "brief.docx", "w") as z:
        z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>The Harbor Cafe joint uses mirrored plywood cleats, fixing option one.</w:t></w:r></w:p></w:body></w:document>")
    (kdir / "empty.md").write_text("")
    (kdir / "big.bin").write_text("x" * 100)

    k = knowledge.Knowledge(tmp / "data", [kdir])
    n = k.refresh()
    check("indexes md, txt and docx; ignores other types and empty files", len(k.files) == 3 and n == 3)

    h = k.search("how do I move objects with the gumball")
    check("finds the Gumball tip", h and "Gumball" in h[0].text and h[0].path.endswith("rhino_tips.md"))
    h = k.search("what is grasshopper")
    check("finds Grasshopper", h and "visual programming" in h[0].text)
    h = k.search("origami cylinder size")
    check("finds the Origami note", h and h[0].path.endswith("origami.txt"))
    h = k.search("harbor cafe cleats")
    check("reads inside a .docx", h and h[0].path.endswith("brief.docx"))
    check("a question the library cannot answer returns nothing", not k.search("who won the world cup in 1998"))
    check("an unrelated word with one lucky match is not enough", not k.search("capital of france and the gumball of mars"))

    # incremental refresh + learned notes
    check("a second refresh reads nothing new", k.refresh() == 0)
    p = k.save_learned(kdir / "learned", "Twinmotion", "Twinmotion is a real-time architectural visualization tool by Epic Games.", ["https://example.com/a"])
    check("a learned note is written as markdown with its source", p.exists() and "example.com" in p.read_text())
    k.refresh()
    h = k.search("what is twinmotion")
    check("a learned note is found after the next refresh", h and "Twinmotion" in h[0].text)
    p.unlink()
    k.refresh()
    check("a deleted file is forgotten", not k.search("what is twinmotion"))

    # folders added by voice persist
    extra = tmp / "extra"
    extra.mkdir()
    (extra / "fiverr.md").write_text("Fiverr gig one is a Rhino Grasshopper parametric facade service priced at fifty dollars.\n")
    check("add_folder adds once", k.add_folder(extra) and not k.add_folder(extra))
    k2 = knowledge.Knowledge(tmp / "data", [kdir])
    k2.refresh()
    h = k2.search("fiverr gig facade")
    check("folders taught by voice survive a restart", h and h[0].path.endswith("fiverr.md"))

# ---- web parsing (canned pages)
DDG = '''
<div class="result"><h2 class="result__title"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.rhino3d.com%2F&amp;rut=abc">Rhino 3D | Rhinoceros</a></h2>
<a class="result__snippet" href="x">Rhino is a <b>3D</b> modeler used to create, edit, analyze, document, render, animate and translate NURBS curves.</a></div>
<div class="result"><a rel="nofollow" class="result__a" href="https://en.wikipedia.org/wiki/Rhinoceros_(software)">Rhinoceros 3D - Wikipedia</a>
<a class="result__snippet" href="y">Rhinoceros is a commercial 3D computer graphics and CAD application software.</a></div>
<div class="result"><a rel="nofollow" class="result__a" href="https://duckduckgo.com/y.js?ad=1">An ad</a><a class="result__snippet">buy now</a></div>'''
r = web.parse_ddg(DDG)
check("DuckDuckGo: two real results, the ad is dropped", len(r) == 2)
check("DuckDuckGo: redirect link is unwrapped", r[0].url == "https://www.rhino3d.com/" and r[1].url.startswith("https://en.wikipedia.org/"))
check("DuckDuckGo: tags stripped from the snippet", "NURBS" in r[0].text and "<b>" not in r[0].text)
W = json.dumps({"query": {"pages": {"2": {"pageid": 2, "index": 2, "title": "B", "extract": "Second.", "fullurl": "https://en.wikipedia.org/wiki/B"},
                                    "1": {"pageid": 1, "index": 1, "title": "A", "extract": "First  text.", "fullurl": "https://en.wikipedia.org/wiki/A"}}}})
w = web.parse_wiki(W)
check("Wikipedia: ordered by search rank, whitespace tidied", [s.title for s in w] == ["A", "B"] and w[0].text == "First text.")
check("Wikipedia: junk in -> nothing out", web.parse_wiki("not json") == [])
long = [web.Source("T%d" % i, "u%d" % i, "word " * 2000, "web") for i in range(4)]
check("the context given to the model is capped", len(web.as_context(long)) < 4500)
check("page text extraction keeps paragraphs, drops scripts", "Hello world paragraph" in (lambda p: (p.feed("<script>bad()</script><p>Hello world paragraph that is long enough to keep, yes.</p>"), "\n".join(p.paras))[1])(web._Text()))

print(f"\n{fails} failure(s)")


def test_knowledge():
    assert fails == 0


if __name__ == "__main__":
    sys.exit(1 if fails else 0)
