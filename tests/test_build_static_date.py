"""The footer date works on Windows too (#248): no Linux-only %- date formats."""

import re
from datetime import date
from pathlib import Path

from build_static import long_date

SCRIPTS = Path(__file__).resolve().parent.parent / 'scripts'


def test_long_date_has_no_leading_zero():
    assert long_date(date(2026, 12, 9)) == 'December 9, 2026'
    assert long_date(date(2026, 1, 5)) == 'January 5, 2026'
    assert long_date(date(2026, 11, 22)) == 'November 22, 2026'


def test_no_dash_date_formats_in_scripts():
    pattern = re.compile(r'%-[a-zA-Z]')
    found = [f'{f.name}:{i}' for f in sorted(SCRIPTS.rglob('*.py'))
             for i, line in enumerate(f.read_text(encoding='utf-8').splitlines(), 1)
             if pattern.search(line)]
    assert not found, f'Linux-only %- date format (fails on Windows): {found}'
