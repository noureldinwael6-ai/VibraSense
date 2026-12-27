"""Install private numerical assets from the operator's verified kit. No scores or labels."""
import sys
import shutil
import hashlib
import json
from pathlib import Path

def install(kit):
    root = Path(__file__).resolve().parents[2] / "studio"
    dest = root / "reference_data/exhibition"
    dest.mkdir(parents=True, exist_ok=True)
    src = kit / "research/VibraSense_Inverse"
    manifest = json.loads((root / "app/exhibition/frozen.json").read_text())
    for rel, digest in manifest.items():
        p = src / rel
        if hashlib.sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected model revision " + rel)
        shutil.copyfile(p, dest / p.name)
    if __package__:
        from . import rig_assets
    else:
        import rig_assets
    rig_assets.install(root,src)

if __name__ == "__main__":
    install(Path(sys.argv[1]))
