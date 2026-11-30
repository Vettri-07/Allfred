"""Make a private topic for ODIN's phone ping and print what to do. Changes nothing by itself.   python tools/ping_setup.py

ntfy.sh is free and needs no account. The topic name is the only secret, so keep it private.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from odin.ping import make_topic  # noqa: E402

t = make_topic()
print(f"""Your private ping topic:  {t}

1. On your phone install the free "ntfy" app (Android: Play Store or F-Droid, iPhone: App Store).
2. In the app tap + and subscribe to the topic above (leave the server as ntfy.sh).
3. Add this to E:\\ODIN\\config.toml, then restart ODIN:

[ping]
enabled = true
topic = "{t}"

4. Say "Odin, test the phone ping". Your phone should buzz.

Pings carry only a short title like "ODIN needs you: login test needs a code". Nothing else.
Quiet hours default to 23:00-07:00 (set quiet_start / quiet_end under [ping]).""")
