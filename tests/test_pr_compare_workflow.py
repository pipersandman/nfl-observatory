"""pr-compare.yml (#235): where the secrets and the PR's code may appear, the guard,
the credential check and the job summary. The bash tests run each step's own script
from the workflow file, with stub `gh`, `git` and `python` functions; no network."""

import os
import re
import subprocess
import sys
import time

import pytest
from workflow_scripts import WORKFLOWS, find_bash, step_run_block, step_script

WORKFLOW = WORKFLOWS / 'pr-compare.yml'
BASH = find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason='bash not found')

HEAD = 'b' * 40
MAIN = 'c' * 40
FAKE_R2 = {'R2_ACCESS_KEY_ID': 'fakeKeyId7Q2', 'R2_SECRET_ACCESS_KEY': 'fakeSecret9X4',
           'R2_ENDPOINT': 'https://fake-endpoint-3k8.example'}


def steps() -> list[str]:
    """The text of each step, in order."""
    text = WORKFLOW.read_text(encoding='utf-8')
    body = text.split('\n    steps:\n', 1)[1]
    return ['      - name:' + s for s in re.split(r'^      - name:', body, flags=re.M)[1:]]


def step(marker: str) -> str:
    return next(s for s in steps() if marker in s)


def clean_env(**extra) -> dict:
    """The test's environment without any secret or AWS name, plus `extra`."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('R2_', 'AWS_')) and k not in ('GH_TOKEN', 'GITHUB_TOKEN')}
    return {**env, **extra}


def run_bash(script: str, env: dict):
    """Run a step's script the way GitHub does: bash -e (#318)."""
    return subprocess.run([BASH, '-e', '-c', script], capture_output=True, text=True, env=env, timeout=60)


# ---- structure ---------------------------------------------------------------------

def test_only_trigger_is_manual():
    text = WORKFLOW.read_text(encoding='utf-8')
    on_block = text.split('\non:\n', 1)[1].split('\npermissions:', 1)[0]
    assert re.findall(r'^  (\S[^:]*):', on_block, flags=re.M) == ['workflow_dispatch']


def test_secrets_only_in_download_and_token_only_in_guard():
    names = [s.splitlines()[0] for s in steps()]
    with_r2 = [n for n, s in zip(names, steps()) if 'secrets.R2_' in s]
    assert with_r2 == ["      - name: Download inputs (main's code only)"]
    assert WORKFLOW.read_text(encoding='utf-8').count('${{ secrets.') == 3
    with_token = [n for n, s in zip(names, steps()) if re.search(r'^\s*GH_TOKEN:', s, flags=re.M)
                  or 'github.token' in s]
    assert with_token == ['      - name: Guard']


def test_checkout_keeps_no_token_and_only_main():
    s = step('uses: actions/checkout@')
    assert 'persist-credentials: false' in s and 'fetch-depth: 1' in s


def test_pr_is_fetched_only_after_the_download():
    all_steps = steps()
    download = next(i for i, s in enumerate(all_steps) if 'id: download' in s)
    fetching = [i for i, s in enumerate(all_steps) if 'git fetch' in s]
    assert fetching and all(i > download for i in fetching)
    assert any('refs/pull/' in all_steps[i] for i in fetching)
    assert not any('fetch-depth: 0' in s for s in all_steps[:download + 1])


# ---- guard -------------------------------------------------------------------------

def run_guard(tmp_path, pr='223', ref='refs/heads/main', state='OPEN', mergeable='MERGEABLE',
              fork='false', merge_ref=True):
    stubs = ('gh() { printf "%s\\n" "$STUB_PR"; }\n'
             'git() { if [ "$1" = ls-remote ]; then printf "%s" "$STUB_MERGE_REF"; fi; }\n'
             'sleep() { :; }\n')
    env = clean_env(PR=pr, RUN_ID='40557839336', GITHUB_REF=ref, GITHUB_REPOSITORY='owner/repo',
                    RUNNER_TEMP=tmp_path.as_posix(), GITHUB_OUTPUT=(tmp_path / 'out').as_posix(),
                    STUB_PR=f'{state} {mergeable} {HEAD} {fork}',
                    STUB_MERGE_REF=f'{"d" * 40}\trefs/pull/{pr}/merge\n' if merge_ref else '')
    return run_bash(stubs + step_run_block(WORKFLOW, 'id: guard'), env)


@needs_bash
def test_guard_refuses_another_branch(tmp_path):
    r = run_guard(tmp_path, ref='refs/heads/pr-compare-guard-check')
    assert r.returncode == 1
    assert 'Dispatched from refs/heads/pr-compare-guard-check; run this workflow from main.' in r.stdout


@needs_bash
def test_guard_refuses_merged_pr(tmp_path):
    r = run_guard(tmp_path, pr='232', state='MERGED', mergeable='UNKNOWN', merge_ref=False)
    assert r.returncode == 1
    assert 'PR 232 is not open (or has conflicts), so it has no merge ref; nothing was run.' in r.stdout


@needs_bash
def test_guard_refuses_fork(tmp_path):
    r = run_guard(tmp_path, fork='true')
    assert r.returncode == 1
    assert "PR 223 comes from a fork; this workflow only runs this repo's branches." in r.stdout


@needs_bash
def test_guard_refuses_bad_pr_input(tmp_path):
    r = run_guard(tmp_path, pr='1; echo x')
    assert r.returncode == 1
    assert 'x\n' not in r.stdout


@needs_bash
def test_guard_passes_open_mergeable_pr(tmp_path):
    r = run_guard(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / 'out').read_text().splitlines() == [f'head={HEAD}']


# ---- credential check ----------------------------------------------------------------

def cred_dirs(tmp_path):
    home, temp, ws = tmp_path / 'home', tmp_path / 'runner_temp', tmp_path / 'workspace'
    for d in (home, temp, ws):
        d.mkdir()
    return home, temp, ws


def run_download(tmp_path, home, temp, ws, extraheader=''):
    stubs = ('python() { echo "python $*"; }\n'
             'git() { case "$1" in\n'
             f'  rev-parse) echo {MAIN} ;;\n'
             f'  ls-remote) printf "{MAIN}\\trefs/heads/main\\n" ;;\n'
             '  cat-file) return 1 ;;\n'
             '  config) if [ "$2" = --get-regexp ]; then printf "%s" "$STUB_EXTRAHEADER"; fi ;;\n'
             'esac; }\n')
    env = clean_env(HOME=home.as_posix(), RUNNER_TEMP=temp.as_posix(), GITHUB_WORKSPACE=ws.as_posix(),
                    GITHUB_OUTPUT=(temp / 'github_output').as_posix(), RUN_ID='40557839336',
                    HEAD_SHA=HEAD, STUB_EXTRAHEADER=extraheader, **FAKE_R2)
    return run_bash(stubs + step_run_block(WORKFLOW, 'id: download'), env)


@needs_bash
def test_credential_check_passes_when_clean(tmp_path):
    r = run_download(tmp_path, *cred_dirs(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'Credential check: no credential or config file on disk' in r.stdout
    assert 'Download runs main\'s code: yes' in r.stdout and f'PR head {HEAD} fetched: no' in r.stdout


@needs_bash
def test_credential_check_finds_aws_credentials_file(tmp_path):
    home, temp, ws = cred_dirs(tmp_path)
    (home / '.aws').mkdir()
    (home / '.aws' / 'credentials').write_text('[default]\n')
    r = run_download(tmp_path, home, temp, ws)
    assert r.returncode == 1
    # Git Bash on Windows may show the temp folder as /tmp
    assert re.search(r'Credential file on disk: \S*/home/\.aws/credentials\n', r.stdout)


@needs_bash
def test_credential_check_finds_secret_value_and_never_prints_it(tmp_path):
    home, temp, ws = cred_dirs(tmp_path)
    (temp / 'leak.txt').write_text(f'something {FAKE_R2["R2_SECRET_ACCESS_KEY"]} something\n')
    r = run_download(tmp_path, home, temp, ws)
    assert r.returncode == 1
    assert 'Secret value found in: ' in r.stdout and 'leak.txt' in r.stdout
    for value in FAKE_R2.values():
        assert value not in r.stdout + r.stderr


@needs_bash
def test_credential_check_finds_git_extraheader(tmp_path):
    header = 'http.https://github.com/.extraheader AUTHORIZATION: basic c2VjcmV0'
    r = run_download(tmp_path, *cred_dirs(tmp_path), extraheader=header)
    assert r.returncode == 1
    assert 'Credential file on disk: git config http.https://github.com/.extraheader' in r.stdout
    assert 'c2VjcmV0' not in r.stdout + r.stderr


@needs_bash
def test_before_step_finds_aws_config_file(tmp_path):
    home, temp, ws = cred_dirs(tmp_path)
    (home / '.aws').mkdir()
    (home / '.aws' / 'config').write_text('[default]\n')
    env = clean_env(HOME=home.as_posix(), RUNNER_TEMP=temp.as_posix(), GITHUB_WORKSPACE=ws.as_posix(),
                    TMPDIR=(temp / 'before').as_posix(), RUN_ID='40557839336', KEY='k', MAIN=MAIN)
    r = run_bash('python() { echo "python $*"; }\n' + step_run_block(WORKFLOW, 'id: before'), env)
    assert r.returncode == 1
    assert 'R2_* and GH_TOKEN in this step: none' in r.stdout
    assert re.search(r'Credential file on disk: \S*/home/\.aws/config\n', r.stdout)
    assert 'python ' not in r.stdout


# ---- the two rebuild steps and the tool's exit code (#318) ---------------------------

def run_rebuild_step(tmp_path, step_id: str, code: int):
    """The Before or After step with a stub tool that prints a result, leaves a rebuilt
    folder and exits with `code`. Returns (the finished process, the step's outputs)."""
    home, temp, ws = cred_dirs(tmp_path)
    out = tmp_path / 'out.txt'
    out.touch()
    env = clean_env(HOME=home.as_posix(), RUNNER_TEMP=temp.as_posix(), GITHUB_WORKSPACE=ws.as_posix(),
                    TMPDIR=(temp / step_id).as_posix(), RUN_ID='40557839336', KEY='k', MAIN=MAIN, MERGE=HEAD,
                    BEFORE='before', GITHUB_OUTPUT=out.as_posix())
    stub = (f'python() {{ mkdir -p "$TMPDIR/nflobs-rebuild-x/rebuilt"; echo "Rebuilt run 1 vs x: result"; return {code}; }}\n')
    return run_bash(stub + step_run_block(WORKFLOW, f'id: {step_id}'), env), out.read_text()


@needs_bash
@pytest.mark.parametrize('step_id, code, passes', [
    ('before', 0, True), ('before', 1, False), ('before', 2, False),
    ('after', 0, True), ('after', 1, True), ('after', 2, False)])
def test_rebuild_step_and_the_tools_exit_code(tmp_path, step_id, code, passes):
    r, outputs = run_rebuild_step(tmp_path, step_id, code)
    assert (r.returncode == 0) == passes, r.stdout + r.stderr
    assert ('rebuilt=' in outputs) == passes      # the upload needs it
    assert ('::error::' in r.stdout) != passes    # a failure says why


# ---- job summary -----------------------------------------------------------------------

AFTER_LOG = '''   (--at: code from 12345678 instead of the run's start commit 87654321)
Rebuilt run 40557839336 vs /tmp/before/rebuilt: 1 files differ
  - frontend/data/flag_impact.json: $.x: '5' vs '4'

Every changed path (1): kind, file: path: original -> rebuild
  number          frontend/data/flag_impact.json: $.x: 5 -> 4

Summary by pattern
     1  frontend/data/flag_impact.json: $.x  (number)

Changed paths: 1
Changed numbers: 1
   (kept /tmp/after/nflobs-rebuild-x; rebuilt data in /tmp/after/nflobs-rebuild-x/rebuilt)
'''


def test_job_summary_lists_results_time_and_memory(tmp_path):
    now = int(time.time())
    (tmp_path / 'before.log').write_text('Rebuilt run 40557839336 vs commit cccccccc: no differences\n')
    (tmp_path / 'after.log').write_text(AFTER_LOG)
    (tmp_path / 'times.txt').write_text('\n'.join([
        f'guard_start {now - 200}', f'guard_end {now - 196}', f'download_start {now - 180}',
        f'download_end {now - 150}', f'fetch_start {now - 150}', f'fetch_end {now - 140}',
        f'before_start {now - 140}', f'before_end {now - 80}', f'after_start {now - 80}', f'after_end {now - 10}',
    ]) + '\n')
    gb = 1048576
    (tmp_path / 'mem-before.txt').write_text(f'1 {16 * gb} {12 * gb}\n2 {16 * gb} {9 * gb}\n3 {16 * gb} {10 * gb}\n')
    (tmp_path / 'mem-after.txt').write_text(f'1 {16 * gb} {11 * gb}\n')
    summary = tmp_path / 'summary.md'
    env = clean_env(RUNNER_TEMP=str(tmp_path), GITHUB_STEP_SUMMARY=str(summary), PR='233', RUN_ID='40557839336',
                    HEAD_SHA=HEAD, MAIN=MAIN, MERGE='d' * 40, START_SHA='e' * 40, DATA='f' * 40)
    r = subprocess.run([sys.executable, '-c', step_script(WORKFLOW, 'id: summary')], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    text = summary.read_text(encoding='utf-8')
    lines = text.splitlines()
    assert '## PR compare: PR 233, run 40557839336' in lines
    assert f'| PR merge commit | `{"d" * 40}` |' in lines
    assert 'Rebuilt run 40557839336 vs commit cccccccc: no differences' in lines
    assert 'Rebuilt run 40557839336 vs /tmp/before/rebuilt: 1 files differ' in lines
    assert '     1  frontend/data/flag_impact.json: $.x  (number)' in lines
    assert '  number          frontend/data/flag_impact.json: $.x: 5 -> 4' in lines
    assert not any('(kept ' in line for line in lines)
    for row in ('| Guard | 4 |', '| Download | 30 |', '| Fetch | 10 |', '| Before | 60 |', '| After | 70 |'):
        assert row in lines
    total = next(line for line in lines if line.startswith("| Total (from the guard's start) |"))
    assert 200 <= int(total.split('|')[2]) <= 260
    assert '- Before: lowest available 9.0 GB, peak used 7.0 GB, total 16.0 GB (3 samples)' in lines
    assert '- After: lowest available 11.0 GB, peak used 5.0 GB, total 16.0 GB (1 samples)' in lines
    assert "Packages: main's scripts/requirements.txt" in text
