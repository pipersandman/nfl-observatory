"""The gameday worker sends ESPN's season type (#203), which the archive needs to tell a
playoff week from Week 1. Runs the real worker.bundle.js in Node with fetch replaced."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parent.parent / 'worker' / 'gameday' / 'worker.bundle.js'
NODE = shutil.which('node')
RUN = """
const scoreboard = JSON.parse(process.argv[1]);
globalThis.caches = { default: { match: async () => null, put: async () => {} } };
globalThis.fetch = async u => String(u).includes('/scoreboard')
  ? new Response(JSON.stringify(scoreboard)) : new Response('{}', { status: 404 });
const worker = (await import(process.argv[2])).default;
const res = await worker.fetch(new Request('https://worker.test/live'), {}, { waitUntil() {} });
process.stdout.write(await res.text());
"""


@pytest.mark.parametrize('season, expected', [({'year': 2026, 'type': 2}, 2), ({'year': 2026, 'type': 3}, 3),
                                              ({'year': 2026}, None)])
def test_live_sends_the_season_type(tmp_path, season, expected):
    if not NODE:
        pytest.skip('node not found (install Node LTS; scripts/check.py needs it too)')
    bundle = tmp_path / 'worker.mjs'
    shutil.copy(BUNDLE, bundle)
    feed = {'season': season, 'week': {'number': 1}, 'events': []}
    r = subprocess.run([NODE, '--input-type=module', '-e', RUN, json.dumps(feed), bundle.as_uri()],
                       capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r.stderr
    live = json.loads(r.stdout)
    assert (live['season'], live['week'], live['seasonType']) == (2026, 1, expected)
