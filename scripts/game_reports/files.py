"""
Writing and hashing Game Reports files with LF line endings on every machine
============================================================================
Ty runs the writer and verifier on Windows; the publish gate re-checks verify.json's
hashes on Linux (#269, #270). A line-ending difference must never fail that check, so:

  write_text / write_json   always write LF bytes (never the platform's text mode)
  content_hash              hashes the file with CRLF turned to LF: a real edit changes
                            the hash, a line-ending change alone does not

.gitattributes keeps content/game-reports/ as LF in the repo and on checkout.
"""
import hashlib
import os
from pathlib import Path

from jsonsafe import dumps


def _lf(text: str) -> str:
    return text.replace('\r\n', '\n')


def write_text(path, text: str):
    """Write UTF-8 text with LF line endings, atomically (a .tmp renamed into place)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    try:
        tmp.write_bytes(_lf(text).encode('utf-8'))
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_json(path, obj):
    """JSON (NaN-safe, 2-space indent, UTF-8 kept as is) with a final newline, LF."""
    write_text(path, dumps(obj, ensure_ascii=False) + '\n')


def content_hash(path) -> str:
    """sha256 of the file with CRLF turned to LF, as hex."""
    return hashlib.sha256(Path(path).read_bytes().replace(b'\r\n', b'\n')).hexdigest()
