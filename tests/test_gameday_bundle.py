"""worker/gameday/bundle.mjs (#207): the same bundle from Windows (CRLF) and Unix (LF) line
endings, written with LF only, and with worker.js's import of parse.js taken out."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GAMEDAY = ROOT / 'worker' / 'gameday'
NODE = shutil.which('node')


def build(folder: Path, eol: bytes) -> bytes:
    folder.mkdir()
    shutil.copy(GAMEDAY / 'bundle.mjs', folder / 'bundle.mjs')
    for name in ('parse.js', 'worker.js'):
        text = (GAMEDAY / name).read_bytes().replace(b'\r\n', b'\n')
        (folder / name).write_bytes(text.replace(b'\n', eol))
    r = subprocess.run([NODE, str(folder / 'bundle.mjs')], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return (folder / 'worker.bundle.js').read_bytes()


def test_bundle_is_the_same_from_crlf_and_lf_sources(tmp_path):
    if not NODE:
        pytest.skip('node not found (install Node LTS; scripts/check.py needs it too)')
    lf = build(tmp_path / 'lf', b'\n')
    crlf = build(tmp_path / 'crlf', b'\r\n')
    assert crlf == lf
    assert b'\r' not in lf
    lines = lf.decode('utf-8').split('\n')
    assert not [x for x in lines if x.startswith('import ') and 'parse.js' in x]
    assert lines.count('export default {') == 1   # the Worker's own export; parse.js's are removed
    assert not [x for x in lines if x.startswith(('export function', 'export const'))]
    assert 'function compactGame' in lf.decode('utf-8')
