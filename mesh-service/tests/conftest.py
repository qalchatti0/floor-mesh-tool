import json
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))
FIXTURES = os.path.abspath(os.path.join(HERE, "..", "..", "fixtures"))


def load(kind, story):
    with open(os.path.join(FIXTURES, kind, f"floor_{story}.json")) as f:
        return json.load(f)


@pytest.fixture
def rect_floor():
    """A 1200 x 800 in slab with one column in the middle and one wall on its left edge."""
    return {
        "story_label": "TEST",
        "points": [
            {"uid": "1", "x": 0, "y": 0}, {"uid": "2", "x": 1200, "y": 0},
            {"uid": "3", "x": 1200, "y": 800}, {"uid": "4", "x": 0, "y": 800},
        ],
        "shells": [{"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB_A"}],
        "plan_columns": [{"uid": "C1", "x": 610, "y": 395, "section": "COL"}],
        "plan_segments": [{"uid": "W1", "kind": "WALL", "x1": 0, "y1": 100, "x2": 0, "y2": 700}],
    }
