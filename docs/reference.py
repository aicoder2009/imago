"""Write the Commands and Operations pages of the wiki from the program itself."""

import os
import re
import subprocess
import sys
from pathlib import Path

WIKI = Path(__file__).parent / "wiki"


def imago(*args: str) -> str:
    code = "from imago.cli import main; main()"
    env = {**os.environ, "COLUMNS": "100", "NO_COLOR": "1"}
    run = subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, check=True, env=env)
    return re.sub(r"usage: -c\b", "usage: imago", run.stdout).strip()


def commands() -> str:
    names = re.search(r"\{([a-z,-]+)\}", imago("--help"))[1].split(",")
    page = ["# Commands", "Printed by the program. `imago COMMAND --help` shows the same."]
    page += [f"## {name}\n\n```text\n{imago(name, '--help')}\n```" for name in names]
    return "\n\n".join(page) + "\n"


def operations() -> str:
    page = [
        "# Operations",
        "What `imago edit` accepts. Printed by the program; `imago ops NAME` shows the same.",
        "Every operation is an object with an `op` field and the parameters below, and `edit` takes a list of them.",
    ]
    for line in imago("ops").splitlines()[1:]:
        if line and not line.startswith(" "):
            page.append(f"## {line}")
        elif line.strip():
            name = line.split()[0]
            page.append(f"### {name}\n\n```text\n{imago('ops', name)}\n```")
    return "\n\n".join(page) + "\n"


if __name__ == "__main__":
    (WIKI / "Commands.md").write_text(commands())
    (WIKI / "Operations.md").write_text(operations())
