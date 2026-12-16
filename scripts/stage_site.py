"""Stage the existing metadata-only companion Site. No game data is copied."""
from pathlib import Path
import argparse
import shutil

ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
(a.output/".openai").mkdir(parents=True,exist_ok=True)
shutil.copy2(ROOT/"site/.openai/hosting.json",a.output/".openai/hosting.json")
shutil.copytree(ROOT/"site/web",a.output/"dist",dirs_exist_ok=True)
print("Staged the companion Site's HTML, CSS, and JavaScript only.")
