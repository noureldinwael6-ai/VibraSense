"""Windows portable regression. Supply only the raw input file and a new output path."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "studio"))
from app.exhibition.replay import parity

if __name__ == "__main__":
    result = parity(json.loads(Path(sys.argv[1]).read_text(encoding="utf8")))
    with open(sys.argv[2], "x", encoding="utf8") as f:
        json.dump(result, f, allow_nan=False, indent=2, sort_keys=True)
