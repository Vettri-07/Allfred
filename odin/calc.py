"""Maths and unit conversion, done in code - never guessed by the language model.

parse_math("what is twenty five plus 17")        -> MathResult(value=42, expr="25+17", typed="25+17")
parse_math("15 percent of 200")                  -> value 30
parse_math("open the calculator and add 5 and 7") -> value 12, show=True  (he opens Calculator and types it)
parse_convert("convert 10 feet to meters")       -> ConvertResult(3.048, "meters")

Pure logic, safe: expressions are evaluated by a tiny AST walker that only knows numbers and + - * / ** sqrt.
"""
from __future__ import annotations

import ast
import math
import operator
import re
from dataclasses import dataclass


@dataclass
class MathResult:
    value: float
    expr: str            # normalised, e.g. "25+17"
    typed: str | None    # what can be typed into the Calculator app (None = cannot)
    show: bool = False   # he was asked to use the Calculator app


@dataclass
class ConvertResult:
    value: float
    amount: float
    src: str
    dst: str


# ---------------------------------------------------------------- number words
_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_SCALES = {"thousand": 1000, "lakh": 100000, "lakhs": 100000, "million": 10 ** 6, "crore": 10 ** 7, "crores": 10 ** 7, "billion": 10 ** 9}
_NUMWORDS = set(_UNITS) | set(_TENS) | set(_SCALES) | {"hundred"}


def _fmt_num(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return repr(round(v, 10)).rstrip("0")


def words_to_digits(text: str) -> str:
    """'twenty five plus one hundred and two point five' -> '25 plus 102.5'"""
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)                       # 1,500 -> 1500
    text = re.sub(r"(\d+(?:\.\d+)?)\s*(thousand|lakhs?|million|crores?|billion)\b",
                  lambda m: _fmt_num(float(m.group(1)) * _SCALES[m.group(2).lower()]), text, flags=re.I)   # 3 lakh -> 300000
    toks = re.findall(r"[A-Za-z']+|\d+(?:\.\d+)?|\S", text.replace(",", " , "))
    out: list[str] = []
    i = 0
    while i < len(toks):
        t = toks[i].lower()
        starts = t in _NUMWORDS or (t in ("a", "an") and i + 1 < len(toks) and toks[i + 1].lower() in ("hundred", "thousand", "lakh", "million", "crore"))
        if not starts:
            out.append(toks[i])
            i += 1
            continue
        total, cur, j, seen = 0, 0, i, False
        while j < len(toks):
            w = toks[j].lower()
            if w in ("a", "an") and j + 1 < len(toks) and toks[j + 1].lower() in ("hundred", "thousand", "lakh", "million", "crore"):
                cur, seen = 1, True
            elif w in _UNITS:
                cur += _UNITS[w]; seen = True
            elif w in _TENS:
                cur += _TENS[w]; seen = True
            elif w == "hundred":
                cur = (cur or 1) * 100; seen = True
            elif w in _SCALES:
                total += (cur or 1) * _SCALES[w]; cur = 0; seen = True
            elif w == "and" and seen and j + 1 < len(toks) and toks[j + 1].lower() in (set(_UNITS) | set(_TENS)) and (toks[j - 1].lower() in ("hundred", *_SCALES)):
                pass
            else:
                break
            j += 1
        val = str(total + cur)
        if j + 1 < len(toks) and toks[j].lower() == "point" and toks[j + 1].lower() in _UNITS and _UNITS[toks[j + 1].lower()] < 10:
            digs = ""
            j += 1
            while j < len(toks) and toks[j].lower() in _UNITS and _UNITS[toks[j].lower()] < 10:
                digs += str(_UNITS[toks[j].lower()]); j += 1
            val += "." + digs
        out.append(val)
        i = j
    return " ".join(out)


# ---------------------------------------------------------------- safe evaluation
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow}


def safe_eval(expr: str) -> float:
    def ev(n: ast.AST) -> float:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e6):
                raise ValueError("too large")
            return _BIN[type(n.op)](a, b)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "sqrt" and len(n.args) == 1:
            return math.sqrt(ev(n.args[0]))
        raise ValueError("not allowed")
    return ev(ast.parse(expr, mode="eval"))


# ---------------------------------------------------------------- spoken maths -> expression
_LEAD = re.compile(r"^(?:(?:hey |ok |okay )?odin[, ]+)?(?:please |can you |could you )?(?:what(?:'s| is| are)|calculate|compute|work out|figure out|how much is|how much|tell me|find|solve|whats)\s+(?:the )?(?:answer (?:to|of) )?", re.I)
_NUM = r"-?\d+(?:\.\d+)?"


def _to_expr(t: str) -> tuple[str, bool] | None:
    """spoken text (digits already) -> (expression, uses_percent_or_root) or None"""
    t = t.lower().strip(" .?!,")
    t = t.replace("×", "*").replace("÷", "/")
    t = re.sub(r"\bequals?\b.*$", "", t).strip()
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    t = re.sub(r"(\d),(\d{3})\b", r"\1\2", t)

    m = re.match(rf"^(?:add|sum(?: of)?|total(?: of)?)\s+(.+)$", t)
    if m:
        parts = [p for p in re.split(r"\s*(?:,|\band\b|\bplus\b|\+)\s*", m.group(1)) if p]
        if len(parts) >= 2 and all(re.fullmatch(_NUM, p) for p in parts):
            return "+".join(parts), False
    m = re.match(rf"^subtract\s+({_NUM})\s+from\s+({_NUM})$", t)
    if m:
        return f"{m.group(2)}-{m.group(1)}", False
    m = re.match(rf"^multiply\s+({_NUM})\s+(?:by|and|with)\s+({_NUM})$", t)
    if m:
        return f"{m.group(1)}*{m.group(2)}", False
    m = re.match(rf"^divide\s+({_NUM})\s+by\s+({_NUM})$", t)
    if m:
        return f"{m.group(1)}/{m.group(2)}", False

    pct = False
    t = re.sub(rf"({_NUM})\s*percent\s+of\s+({_NUM})", lambda m: f"({m.group(1)}/100*{m.group(2)})", t)
    if "(" in t:
        pct = True
    t2 = re.sub(rf"square root of\s+({_NUM})", lambda m: f"sqrt({m.group(1)})", t)
    root = t2 != t
    t = t2
    t = re.sub(rf"({_NUM})\s+(?:squared)", r"(\1**2)", t)
    t = re.sub(rf"({_NUM})\s+(?:cubed)", r"(\1**3)", t)
    t = re.sub(r"\s*(?:to the power of|to the power|raised to)\s*", "**", t)
    t = re.sub(r"\s*(?:multiplied by|times|into)\s*", "*", t)
    t = re.sub(r"(?<=\d)\s+x\s+(?=\d)", "*", t)
    t = re.sub(r"\s*(?:divided by|over)\s*", "/", t)
    t = re.sub(r"\s*(?:plus|added to)\s*", "+", t)
    t = re.sub(r"\s*(?:minus|less)\s*", "-", t)
    t = re.sub(r"\s+", "", t)
    if not re.fullmatch(r"[\d+\-*/().]*(?:sqrt\([\d.]+\)[\d+\-*/().]*)*", t) or not re.search(r"\d", t):
        return None
    if not re.search(r"[+\-*/]|sqrt|\*\*", t[1:] if t[:1] == "-" else t):
        return None
    return t, (pct or root)


def parse_math(text: str) -> MathResult | None:
    t = text.strip().strip("\"'")
    show = False
    m = re.match(r"^(?:open|launch|start|bring up)\s+(?:the |my )?calculator\s*(?:app\s*)?(?:and|then|,)?\s*(?:use it to |to )?(.*)$", t, re.I)
    if m and m.group(1):
        t, show = m.group(1), True
    m = re.match(r"^(.*?)\s*(?:in|on|using|with|into|by using)\s+(?:the |my )?calculator(?: app)?\s*$", t, re.I)
    if m:
        t, show = m.group(1), True
    t = _LEAD.sub("", t).strip()
    t = re.sub(r"^(?:in (?:the )?calculator,?\s*)", "", t, flags=re.I)
    if show and not t:
        return None
    d = words_to_digits(t)
    got = _to_expr(d)
    if not got:
        return None
    expr, special = got
    try:
        val = safe_eval(expr)
    except (ValueError, ZeroDivisionError, OverflowError, SyntaxError):
        return None
    if math.isnan(val) or math.isinf(val):
        return None
    typed = None
    if "sqrt" not in expr and "**" not in expr and "(" not in expr:
        typed = expr
    elif "(" in expr and "sqrt" not in expr and "**" not in expr:      # (15/100*200) -> 15/100*200 typed as 200*15/100
        mm = re.fullmatch(rf"\(({_NUM})/100\*({_NUM})\)", expr)
        if mm:
            typed = f"{mm.group(2)}*{mm.group(1)}/100"
    return MathResult(val, expr, typed, show)


def speak_number(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        n = int(round(v))
        return f"{n:,}" if abs(n) >= 10000 else str(n)
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s


# ---------------------------------------------------------------- unit conversion (architect's set)
# (kind, factor to the base unit): length -> metre, area -> square metre, volume -> litre, mass -> kilogram
_U: dict[str, tuple[str, float, str]] = {}


def _add(kind: str, factor: float, label: str, *names: str) -> None:
    for n in names:
        _U[n] = (kind, factor, label)


_add("len", 0.001, "millimetres", "mm", "millimeter", "millimeters", "millimetre", "millimetres")
_add("len", 0.01, "centimetres", "cm", "centimeter", "centimeters", "centimetre", "centimetres")
_add("len", 1.0, "metres", "m", "meter", "meters", "metre", "metres")
_add("len", 1000.0, "kilometres", "km", "kilometer", "kilometers", "kilometre", "kilometres")
_add("len", 0.0254, "inches", "in", "inch", "inches")
_add("len", 0.3048, "feet", "ft", "foot", "feet")
_add("len", 0.9144, "yards", "yd", "yard", "yards")
_add("len", 1609.344, "miles", "mi", "mile", "miles")
_add("area", 1.0, "square metres", "sqm", "sq m", "square meter", "square meters", "square metre", "square metres", "m2", "m squared")
_add("area", 0.09290304, "square feet", "sqft", "sq ft", "square foot", "square feet", "ft2", "sft")
_add("area", 0.00064516, "square inches", "sq in", "square inch", "square inches")
_add("area", 0.83612736, "square yards", "sq yd", "square yard", "square yards")
_add("area", 10000.0, "hectares", "hectare", "hectares", "ha")
_add("area", 4046.8564224, "acres", "acre", "acres")
_add("vol", 1.0, "litres", "l", "liter", "liters", "litre", "litres")
_add("vol", 0.001, "millilitres", "ml", "milliliter", "milliliters", "millilitre", "millilitres")
_add("vol", 3.785411784, "gallons", "gal", "gallon", "gallons")
_add("vol", 1000.0, "cubic metres", "cubic meter", "cubic meters", "cubic metre", "cubic metres", "m3", "cum")
_add("mass", 1.0, "kilograms", "kg", "kilo", "kilos", "kilogram", "kilograms")
_add("mass", 0.001, "grams", "g", "gram", "grams")
_add("mass", 0.45359237, "pounds", "lb", "lbs", "pound", "pounds")
_add("mass", 0.028349523125, "ounces", "oz", "ounce", "ounces")
_add("mass", 1000.0, "tonnes", "tonne", "tonnes", "ton", "tons")

_TEMP = {"c": "celsius", "celsius": "celsius", "centigrade": "celsius", "f": "fahrenheit", "fahrenheit": "fahrenheit", "k": "kelvin", "kelvin": "kelvin"}


def _unit_names() -> str:
    return "|".join(sorted((re.escape(k) for k in list(_U) + list(_TEMP)), key=len, reverse=True))


_UN = _unit_names()


def _norm_unit(u: str) -> str:
    u = u.lower().strip().rstrip(".")
    u = re.sub(r"^(?:square|sq\.?)\s+", "square ", u) if u.startswith(("square", "sq")) else u
    u = re.sub(r"^(?:degrees?|deg)\s+", "", u)
    return u


def parse_convert(text: str) -> ConvertResult | None:
    t = words_to_digits(text.strip().strip("\"'?.!")).lower()
    t = re.sub(r"^(?:what(?:'s| is)|how much is|convert|change|tell me|calculate)\s+", "", t).strip()
    t = re.sub(r"\bdegrees?\b", "", t)
    t = re.sub(r"\s+", " ", t)
    m = re.match(rf"^how many ({_UN}) (?:are |is )?(?:there )?in ({_NUM}|an?|one) ?({_UN})$", t)
    if m:
        dst, amt, src = m.group(1), m.group(2), m.group(3)
        amt = "1" if amt in ("a", "an", "one") else amt
    else:
        m = re.match(rf"^({_NUM}) ?({_UN}) (?:to|in|into|as|equals?) ({_UN})$", t)
        if not m:
            return None
        amt, src, dst = m.group(1), m.group(2), m.group(3)
    a = float(amt)
    s, d = _norm_unit(src), _norm_unit(dst)
    if s in _TEMP and d in _TEMP and s not in ("m",) and len(s) >= 1:
        ts, td = _TEMP[s], _TEMP[d]
        c = a if ts == "celsius" else (a - 32) * 5 / 9 if ts == "fahrenheit" else a - 273.15
        r = c if td == "celsius" else c * 9 / 5 + 32 if td == "fahrenheit" else c + 273.15
        return ConvertResult(r, a, ts, td)
    if s in _U and d in _U and _U[s][0] == _U[d][0]:
        return ConvertResult(a * _U[s][1] / _U[d][1], a, _U[s][2], _U[d][2])
    return None
