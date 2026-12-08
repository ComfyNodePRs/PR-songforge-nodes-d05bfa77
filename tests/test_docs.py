"""The node reference in docs/nodes is generated from the code; it must match the current nodes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import make_node_docs  # noqa: E402


def test_node_reference_is_up_to_date():
    assert make_node_docs.main(check=True) == 0, "Run: python tools/make_node_docs.py"
