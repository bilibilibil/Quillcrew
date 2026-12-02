"""Create an independent, local Signal Shelf practice repository."""
import argparse
from pathlib import Path
import shutil
import subprocess

SOURCE = Path(__file__).resolve().parents[1] / "examples" / "signal-shelf"


def initialize(target):
    target = target.expanduser().resolve()
    if target == SOURCE or SOURCE in target.parents:
        raise ValueError("请选择模板之外的空目录")
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        raise ValueError("目标目录必须为空")
    shutil.copytree(SOURCE, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    def git(*args):
        subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=target, check=True)
    git("init", "-b", "main")
    git("add", ".")
    git("-c", "user.name=Quillcrew", "-c", "user.email=local@quillcrew.invalid",
        "-c", "commit.gpgSign=false", "commit", "-qm", "Initialize Signal Shelf")
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    try:
        initialize(parser.parse_args().target)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
