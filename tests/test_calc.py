"""Maths and unit conversion (pure):  python tests/test_calc.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odin import calc  # noqa: E402

fails = 0


def check(name: str, cond: bool) -> None:
    global fails
    print(("PASS  " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


def m(t):
    r = calc.parse_math(t)
    return None if r is None else round(r.value, 6)


for t, want in [
    ("what is 5 plus 7", 12), ("add 5 and 7", 12), ("add 5, 7 and 9", 21), ("twenty five plus seventeen", 42),
    ("what's 12 times 12", 144), ("15 percent of 200", 30), ("20% of 50", 10), ("square root of 144", 12), ("12 squared", 144),
    ("subtract 3 from 10", 7), ("multiply 6 by 7", 42), ("divide 20 by 4", 5), ("10 divided by 4", 2.5),
    ("one hundred and five minus five", 100), ("two point five times four", 10), ("5 + 7", 12), ("2 to the power of 10", 1024),
    ("1,500 plus 250", 1750), ("3 lakh plus 2 lakh", 500000), ("100 minus 15 percent of 100", 85),
]:
    check(f"{t!r} = {want}", m(t) == want)

for t in ["set a timer for 5 minutes", "open rhino", "what is rhino", "hello", "remember that I need 5", "what time is it",
          "add a note buy milk", "call me at 5", "7", "who is the president", "divide 5 by 0", "volume up"]:
    check(f"{t!r} is not maths", m(t) is None)

r = calc.parse_math("open the calculator and add 15 and 27")
check("'open the calculator and add ...' asks to use the Calculator app", r and r.show and r.typed == "15+27" and r.value == 42)
r = calc.parse_math("add 5 and 7 in the calculator")
check("'... in the calculator' too", r and r.show and r.value == 12)
r = calc.parse_math("15 percent of 200 on the calculator")
check("percent is typed as 200*15/100", r and r.show and r.typed == "200*15/100")
r = calc.parse_math("square root of 144 in the calculator")
check("a square root cannot be typed (typed is None)", r and r.show and r.typed is None)

# the evaluator accepts nothing but arithmetic
for bad in ["__import__('os').system('x')", "1+open('f')", "9**9**9", "().__class__", "lambda: 1"]:
    try:
        calc.safe_eval(bad)
        check(f"safe_eval refuses {bad!r}", False)
    except Exception:  # noqa: BLE001
        check(f"safe_eval refuses {bad!r}", True)

for t, want, unit in [
    ("convert 10 feet to meters", 3.048, "metres"), ("how many mm in 5 inches", 127.0, "millimetres"),
    ("100 square feet to square meters", 9.2903, "square metres"), ("20 celsius in fahrenheit", 68.0, "fahrenheit"),
    ("5 kg in pounds", 11.0231, "pounds"), ("ten feet in cm", 304.8, "centimetres"), ("1 acre in sqm", 4046.8564, "square metres"),
    ("how many feet in a mile", 5280.0, "feet"), ("12 inches in feet", 1.0, "feet"),
]:
    r = calc.parse_convert(t)
    check(f"{t!r} -> {want} {unit}", r is not None and abs(r.value - want) < 1e-3 and r.dst == unit)
for t in ["set a timer for 5 minutes", "5 minutes in seconds", "10 feet to kilograms", "open rhino"]:
    check(f"{t!r} is not a conversion", calc.parse_convert(t) is None)

print(f"\n{fails} failure(s)")


def test_calc():
    assert fails == 0


if __name__ == "__main__":
    sys.exit(1 if fails else 0)
