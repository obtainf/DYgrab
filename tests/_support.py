"""Fixtures for offline tests. Only the disposable workspace can be archived."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / '工具和例程' / '提取工具'))

import documents
import pipeline
import storage


def temporary_files():
    """Use a new, auto-cleaned folder under the workspace cache."""
    cache = storage.directory(storage.CACHE)
    return TemporaryDirectory(dir=cache, prefix='test-')


def workspace(stack):
    """Route storage, generated documents and the coordinator to synthetic data."""
    root = Path(stack.enter_context(temporary_files())).resolve()
    (root / 'AGENTS.md').write_text('DYgrab test', encoding='utf-8')
    out = root / '产物'
    out.mkdir()
    cache = out / '_运行缓存'
    media = cache / '临时音频'
    stack.enter_context(patch.multiple(
        storage, ROOT=root, OUT=out, POOL=cache / '任务池', CACHE=cache, MEDIA=media,
    ))
    stack.enter_context(patch.object(documents, 'OUT', out))
    stack.enter_context(patch.multiple(pipeline, MEDIA=media, CACHE=cache))
    return out
