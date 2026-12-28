import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rig.adapters import parse  # noqa: E402
from rig.adapters.base import Options  # noqa: E402


@pytest.fixture(scope="session")
def samples(tmp_path_factory):
    """Build the fixtures once per run.

    They are generated rather than committed so that a change to the generator
    can never silently disagree with a stale PDF checked in beside it.
    """
    import tools.make_sample as mk
    import tools.make_samples_more as mk2

    d = tmp_path_factory.mktemp("samples")
    mk.main(d / "flatpack.pdf")
    # The how-to's photos are panels cropped out of the flat-pack manual.
    panels = tmp_path_factory.mktemp("panels")
    parse(d / "flatpack.pdf", Options(out_dir=panels))
    mk2.main(d, panels / "panels")
    return d


@pytest.fixture
def opts(tmp_path):
    return Options(out_dir=tmp_path)
