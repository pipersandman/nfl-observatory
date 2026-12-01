"""Take an inline Python script (#89) or a step's whole shell script (#235) out of a
workflow step, so tests run the exact code the workflow runs. Python steps use
`python - <<'EOF'` ... `EOF` heredocs."""

import os
import re
import shutil
import textwrap
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / '.github' / 'workflows'


def step_run_block(workflow: str, marker: str) -> str:
    """The `run: |` block of the first step with a line equal to `marker` (e.g. 'id: guard'),
    dedented: the exact shell script the step runs."""
    lines = (WORKFLOWS / workflow).read_text(encoding='utf-8').splitlines()
    i = next(n for n, line in enumerate(lines) if line.strip() == marker)
    i = next(n for n in range(i, len(lines)) if lines[n].strip() == 'run: |')
    indent = len(lines[i]) - len(lines[i].lstrip())
    block = []
    for line in lines[i + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        block.append(line)
    width = min(len(x) - len(x.lstrip()) for x in block if x.strip())
    return '\n'.join(x[width:] for x in block) + '\n'


def find_bash():
    """bash for running a step's script, or None (tests that need it skip)."""
    bash = shutil.which('bash')
    if not bash or 'system32' in bash.lower():   # WSL's launcher on Windows, not a bash for us
        git_bash = r'C:\Program Files\Git\bin\bash.exe'
        bash = git_bash if os.path.exists(git_bash) else None
    return bash


def step_script(workflow: str, marker: str) -> str:
    """The heredoc script of the first step whose text contains `marker`
    (e.g. 'id: gate' or 'name: Fail if any module failed')."""
    text = (WORKFLOWS / workflow).read_text(encoding='utf-8')
    start = text.index(marker)
    m = re.compile(r"<<'EOF'\n(.*?)\n\s*EOF\n", re.S).search(text, start)
    if not m:
        raise ValueError(f'no heredoc after {marker!r} in {workflow}')
    return textwrap.dedent(m.group(1)) + '\n'
