import shutil
from pathlib import Path
from tempfile import gettempdir
from uuid import uuid4


def temporary_workspace(test):
    path = Path(gettempdir()) / f'talentmetric-test-{uuid4().hex}'
    path.mkdir()
    test.addCleanup(shutil.rmtree, path)
    return path
