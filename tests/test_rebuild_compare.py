"""The rebuild check's comparison and download (scripts/rebuild_from_raw.py, #88)."""

import gzip
import hashlib
import json

import pytest

import raw_capture as rc
import rebuild_from_raw as rb

GAME = {'season': 2026, 'week': 8, 'penalties': 14, 'generatedAt': '2026-10-30T12:00:00Z'}


def write_data(base, files: dict, newline='\n'):
    for name, obj in files.items():
        p = base / 'frontend' / 'data' / name
        p.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(obj, indent=1) if not isinstance(obj, str) else obj
        p.write_bytes(text.replace('\n', newline).encode())


@pytest.fixture
def dirs(tmp_path):
    rebuilt, original = tmp_path / 'rebuilt', tmp_path / 'original'
    rebuilt.mkdir()
    original.mkdir()
    return rebuilt, original


# ---- caught ------------------------------------------------------------------

def test_changed_number_is_caught(dirs):
    rebuilt, original = dirs
    write_data(original, {'game.json': GAME})
    write_data(rebuilt, {'game.json': {**GAME, 'penalties': 15}})
    assert rb.compare(rebuilt, original) == ["frontend/data/game.json: $.penalties: '15' vs '14'"]


def test_missing_file_is_caught(dirs):
    rebuilt, original = dirs
    write_data(original, {'game.json': GAME, 'crews.json': {'a': 1}})
    write_data(rebuilt, {'game.json': GAME})
    assert rb.compare(rebuilt, original) == ['frontend/data/crews.json: missing from rebuild']


def test_time_more_than_20_minutes_off_is_caught(dirs):
    rebuilt, original = dirs
    write_data(original, {'game.json': GAME})
    write_data(rebuilt, {'game.json': {**GAME, 'generatedAt': '2026-10-30T12:21:00Z'}})
    [d] = rb.compare(rebuilt, original)
    assert d.startswith('frontend/data/game.json: $.generatedAt:') and 'more than 20 min apart' in d


def test_first_diff_finds_nested_change():
    a = {'crews': [{'name': 'Alex Moore', 'rate': 15.7}]}
    b = {'crews': [{'name': 'Alex Moore', 'rate': 15.6}]}
    assert rb.first_diff(a, b) == "$.crews[0].rate: '15.7' vs '15.6'"
    assert rb.first_diff(a, {'crews': []}) == '$.crews: 1 vs 0 items'


# ---- accepted ----------------------------------------------------------------

def test_time_within_20_minutes_is_accepted(dirs):
    rebuilt, original = dirs
    write_data(original, {'game.json': GAME})
    write_data(rebuilt, {'game.json': {**GAME, 'generatedAt': '2026-10-30T12:19:59Z'}})
    assert rb.compare(rebuilt, original) == []


def test_crlf_line_endings_are_accepted(dirs):
    rebuilt, original = dirs
    write_data(original, {'game.json': GAME, 'notes.md': 'line one\nline two\n'})
    write_data(rebuilt, {'game.json': GAME, 'notes.md': 'line one\nline two\n'}, newline='\r\n')
    assert rb.compare(rebuilt, original) == []


def test_raw_capture_block_and_source_stamp_are_ignored(dirs):
    rebuilt, original = dirs
    write_data(original, {'run_status.json': {'ok': True, 'rawCapture': {'status': 'ok'}},
                          'source_stamp.json': {'pbp': 'T1'}})
    write_data(rebuilt, {'run_status.json': {'ok': True}})
    assert rb.compare(rebuilt, original) == []


# ---- download() --------------------------------------------------------------

def stored_page(tmp_path, content: bytes, sha: str):
    store = rc.LocalStore(tmp_path / 'store')
    key = 'raw/footballzebras-feed/2026-10-30/assignments_feed_120000Z_abcdef12.xml.gz'
    store.put_object(Bucket=rc.BUCKET, Key=key, Body=gzip.compress(content))
    entry = {'source': 'footballzebras-feed', 'name': 'assignments_feed', 'key': key,
             'sha256': sha, 'url': 'https://www.footballzebras.com/feed/', 'step': 'fetch_assignments'}
    return store, {'inputs': [entry]}


def test_download_accepts_matching_sha(tmp_path):
    content = b'<rss/>'
    store, manifest = stored_page(tmp_path, content, hashlib.sha256(content).hexdigest())
    out = rb.download(store, manifest, tmp_path / 'dl')
    page = out['fetch_assignments']['pages']['https://www.footballzebras.com/feed/']
    assert (tmp_path / 'dl').joinpath(page['path']).read_bytes() == content


def test_download_refuses_sha_mismatch(tmp_path):
    store, manifest = stored_page(tmp_path, b'<rss/>', hashlib.sha256(b'something else').hexdigest())
    with pytest.raises(SystemExit, match='sha256 mismatch'):
        rb.download(store, manifest, tmp_path / 'dl')


# ---- --download-only (#235) ----------------------------------------------------

RUN = '12345678901'
MANIFEST_KEY = f'{rc.RUNS_PREFIX}2026-11-30/120000Z_{RUN}.json'
FAKE_R2 = {'R2_ACCESS_KEY_ID': 'fakeKeyId7Q2', 'R2_SECRET_ACCESS_KEY': 'fakeSecret9X4',
           'R2_ENDPOINT': 'https://fake-endpoint-3k8.example'}


def stored_run(tmp_path, sha=None):
    """A source store with one page input and its manifest; returns (store, manifest bytes)."""
    content = b'<rss/>'
    store, manifest = stored_page(tmp_path, content, sha or hashlib.sha256(content).hexdigest())
    manifest.update({'runId': RUN, 'startSha': 'a' * 40, 'startedAt': '2026-11-30T12:00:00+00:00'})
    raw = json.dumps(manifest, indent=1).encode()
    store.put_object(Bucket=rc.BUCKET, Key=MANIFEST_KEY, Body=raw)
    return store, raw


def run_main(monkeypatch, store, *argv):
    """rebuild_from_raw.main() with these arguments; the store stands in for R2."""
    monkeypatch.setattr(rc, 'make_client', lambda: store)
    monkeypatch.setattr('sys.argv', ['rebuild_from_raw.py', *argv])
    return rb.main()


def test_download_only_writes_manifest_and_inputs_at_their_keys(tmp_path, monkeypatch, capsys):
    store, raw = stored_run(tmp_path)
    dest = tmp_path / 'out'
    assert run_main(monkeypatch, store, '--run', RUN, '--download-only', str(dest)) == 0
    copy = rc.LocalStore(dest)
    assert copy.get_object(Bucket=rc.BUCKET, Key=MANIFEST_KEY)['Body'].read() == raw
    for e in json.loads(raw)['inputs']:
        assert (dest / e['key']).read_bytes() == (tmp_path / 'store' / e['key']).read_bytes()
    out = capsys.readouterr().out
    assert f'Manifest: {MANIFEST_KEY}' in out and f'Start commit: {"a" * 40}' in out
    assert '1 inputs downloaded, sha256 checked' in out


def test_download_only_refuses_sha_mismatch(tmp_path, monkeypatch):
    store, _ = stored_run(tmp_path, sha=hashlib.sha256(b'something else').hexdigest())
    with pytest.raises(SystemExit, match='sha256 mismatch'):
        run_main(monkeypatch, store, '--run', RUN, '--download-only', str(tmp_path / 'out'))


@pytest.mark.parametrize('extra', [['--at', 'HEAD'], ['--keep'], ['--all'], ['--compare-dir', 'x']])
def test_download_only_refuses_rebuild_options(tmp_path, monkeypatch, capsys, extra):
    store, _ = stored_run(tmp_path)
    with pytest.raises(SystemExit) as e:
        run_main(monkeypatch, store, '--run', RUN, '--download-only', str(tmp_path / 'out'), *extra)
    assert e.value.code == 2
    assert "--download-only can't be combined with" in capsys.readouterr().err
    assert not (tmp_path / 'out').exists()


def test_download_only_writes_github_output(tmp_path, monkeypatch):
    store, _ = stored_run(tmp_path)
    gh_out = tmp_path / 'github_output'
    monkeypatch.setenv('GITHUB_OUTPUT', str(gh_out))
    run_main(monkeypatch, store, '--run', RUN, '--download-only', str(tmp_path / 'out'))
    assert gh_out.read_text(encoding='utf-8').splitlines() == [f'manifest={MANIFEST_KEY}', f'start_sha={"a" * 40}']


def test_download_only_writes_no_secret_value(tmp_path, monkeypatch):
    for name, value in FAKE_R2.items():
        monkeypatch.setenv(name, value)
    store, _ = stored_run(tmp_path)
    monkeypatch.setenv('GITHUB_OUTPUT', str(tmp_path / 'github_output'))
    run_main(monkeypatch, store, '--run', RUN, '--download-only', str(tmp_path / 'out'))
    files = [p for p in tmp_path.rglob('*') if p.is_file()]
    assert len(files) > 3
    for p in files:
        data = p.read_bytes()
        assert not any(v.encode() in data for v in FAKE_R2.values()), p


def test_download_only_r2_error_hides_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv('R2_ENDPOINT', FAKE_R2['R2_ENDPOINT'])

    class Failing:
        def list_objects_v2(self, **kw):
            raise OSError(f"Could not connect to the endpoint URL: \"{FAKE_R2['R2_ENDPOINT']}/nflobs-raw\"")
    with pytest.raises(SystemExit) as e:
        run_main(monkeypatch, Failing(), '--run', RUN, '--download-only', str(tmp_path / 'out'))
    assert str(e.value.code).startswith('R2 download failed: OSError:')
    assert '<R2 endpoint>' in e.value.code and FAKE_R2['R2_ENDPOINT'] not in e.value.code
