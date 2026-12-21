"""On-demand read-only log polling. No persistent cursor and no CLI input."""

from collections import Counter
import re

COMMANDS = {
    "IOS-XR": "show logging",
    "NX-OS": "show logging logfile",
    "ASA": "show logging",
    "PAN-OS": "show log system direction equal backward",
    "FortiOS": "execute log display",
}
LIMIT = 1024 * 1024


class Window:
    """Only compare adjacent snapshots. Preserve duplicate occurrences and order."""

    def __init__(self, platform):
        self.platform = platform
        self.previous = None

    def update(self, text):
        current = Counter()
        new = []
        for raw in text.splitlines():
            line = raw.strip()
            if self.platform == "FortiOS":
                line = re.sub(r"^\d+:\s+(?=date=)", "", line)
            if not line:
                continue
            current[line] += 1
            if self.previous is not None and current[line] > self.previous[line]:
                new.append(raw)
        self.previous = current
        return "".join(line + "\n" for line in new)
