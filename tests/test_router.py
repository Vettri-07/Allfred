"""Rule-router tests (pure Python, no Windows needed):  python -m pytest tests  or  python tests/test_router.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin.brain import parse_duration, route_rules  # noqa: E402

CASES = [
    ("Odin", "greet", {}),
    ("hello odin", "greet", {}),
    ("Oden", "greet", {}),
    ("hey oden what time is it", "time", {}),
    ("dismiss odin", "quit", {}),
    ("Hey Odin, what time is it?", "time", {}),
    ("what's the date", "date", {}),
    ("what day is it today", "date", {}),
    ("open Rhino", "open_app", {"name": "Rhino"}),
    ("Odin, please open the calculator", "open_app", {"name": "calculator"}),
    ("launch visual studio code", "open_app", {"name": "visual studio code"}),
    ("open youtube", "open_site", {"name": "youtube"}),
    ("open my downloads folder", "open_folder", {"name": "downloads"}),
    ("open the documents folder", "open_folder", {"name": "documents"}),
    ("search for modular timber joints", "web_search", {"query": "modular timber joints"}),
    ("google lunar regolith bricks", "web_search", {"query": "lunar regolith bricks"}),
    ("find origami file", "find_files", {"query": "origami"}),
    ("find the harbor cafe drawing", "find_files", {"query": "harbor cafe drawing"}),
    ("open it", "open_last", {}),
    ("do i have netflix", "have_app", {"name": "netflix"}),
    ("do i have netflix installed", "have_app", {"name": "netflix"}),
    ("is spotify installed on my pc", "have_app", {"name": "spotify"}),
    ("have i got the steam app", "have_app", {"name": "steam"}),
    ("what apps do i have", "list_apps", {"prefix": ""}),
    ("list my programs", "list_apps", {"prefix": ""}),
    ("which programs do i have starting with r", "list_apps", {"prefix": "r"}),
    ("what folders do i have", "list_folders", {"drive": ""}),
    ("list the folders on e drive", "list_folders", {"drive": "E"}),
    ("take a note buy a new pen", "note", {"text": "buy a new pen"}),
    ("note that the client meeting is on friday", "note", {"text": "the client meeting is on friday"}),
    ("remember that the render is running", "note", {"text": "the render is running"}),
    ("read my notes", "read_notes", {}),
    ("set a timer for 5 minutes", "timer", {"seconds": 300}),
    ("set a timer for ten seconds", "timer", {"seconds": 10}),
    ("remind me in half an hour to stretch", "timer", {"seconds": 1800, "label": "stretch"}),
    ("remind me to call the vendor in 20 minutes", "timer", {"seconds": 1200, "label": "call the vendor"}),
    ("volume up", "volume", {"direction": "up"}),
    ("turn it down", "volume", {"direction": "down"}),
    ("mute", "volume", {"direction": "mute"}),
    ("pause", "media", {"key": "play_pause"}),
    ("skip", "media", {"key": "next"}),
    ("system status", "system_status", {}),
    ("how's my pc", "system_status", {}),
    ("stay still", "patrol", {"on": False}),
    ("walk around", "patrol", {"on": True}),
    ("exit odin", "quit", {}),
    ("goodbye", "quit", {}),
    ("close rhino", "close_app", {"name": "rhino"}),
    ("Odin, close Rhino please", "close_app", {"name": "Rhino"}),
    ("quit the calculator", "close_app", {"name": "calculator"}),
    ("close photoshop app", "close_app", {"name": "photoshop"}),
    ("close it", "close_app", {"name": ""}),
    ("close that window", "close_app", {"name": ""}),
    ("exit visual studio code", "close_app", {"name": "visual studio code"}),
    ("thanks", "end_chat", {}),
    ("that's all", "end_chat", {}),
    ("nothing else", "end_chat", {}),
    ("okay", "end_chat", {}),
    ("Odin, thank you", "end_chat", {}),
    ("what can you do", "help", {}),
    ("explain what a origami pattern is", "lookup", {"scope": "any"}),
    ("what is the capital of france", "lookup", {"scope": "any"}),
    ("what is rhino", "lookup", {"scope": "any"}),
    ("how do i make a voronoi in grasshopper", "lookup", {"scope": "any"}),
    ("look up twinmotion", "lookup", {"query": "twinmotion", "scope": "any"}),
    ("tell me about the origami pattern", "lookup", {"query": "the origami pattern", "scope": "any"}),
    ("look up lumion online", "lookup", {"query": "lumion", "scope": "any"}),
    ("search online for enscape pricing", "lookup", {"query": "enscape pricing", "scope": "web"}),
    ("what do my notes say about the harbor cafe", "lookup", {"query": "the harbor cafe", "scope": "local"}),
    ("check my notes for origami", "lookup", {"query": "origami", "scope": "local"}),
    ("learn about parametric facades", "study", {"query": "parametric facades"}),
    ("study the grasshopper plugin kangaroo", "study", {}) if False else ("research kangaroo physics", "study", {"query": "kangaroo physics"}),
    ("learn from the fiverr folder", "learn_folder", {"name": "fiverr"}),
    ("study my harbor cafe folder", "learn_folder", {"name": "harbor cafe"}),
    ("what is 5 plus 7", "math", {"value": 12.0}),
    ("add 5 and 7", "math", {"value": 12.0}),
    ("twenty five times four", "math", {"value": 100.0}),
    ("15 percent of 200", "math", {"value": 30.0}),
    ("open the calculator and add 15 and 27", "math", {"value": 42.0, "show": True, "typed": "15+27"}),
    ("add 5 and 7 in the calculator", "math", {"value": 12.0, "show": True}),
    ("convert 10 feet to meters", "convert", {"dst": "metres"}),
    ("how many mm in 5 inches", "convert", {"dst": "millimetres"}),
    ("100 square feet in square meters", "convert", {"dst": "square metres"}),
]

# must NOT be captured by rules -> go to the LLM
LLM_CASES = [
    "shut down the computer",
    "delete all my downloads",
    "write me a short poem about rhino",
    "who are you",
    "what is your name",
    "how are you",
    "what is my plan for today",
    "tell me a joke",
]


def run() -> int:
    fails = 0
    for text, action, args in CASES:
        it = route_rules(text)
        ok = it is not None and it.action == action and all(it.args.get(k) == v for k, v in args.items())
        if not ok:
            fails += 1
            print(f"FAIL  {text!r}: expected {action} {args}, got {it and (it.action, it.args)}")
    for text in LLM_CASES:
        it = route_rules(text)
        if it is not None:
            fails += 1
            print(f"FAIL  {text!r}: should fall through to the LLM, rules returned {it.action} {it.args}")
    assert parse_duration("two hours") == 7200
    assert parse_duration("an hour") == 3600
    assert parse_duration("90 seconds") == 90
    print(f"{len(CASES) + len(LLM_CASES)} cases, {fails} failures")
    return fails


def test_router():
    assert run() == 0


if __name__ == "__main__":
    sys.exit(1 if run() else 0)
