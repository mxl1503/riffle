"""Copy one commit of this repository into a new folder and build it there with MSVC.

    python msvc/install.py FOLDER [COMMIT]

The folder must not exist yet. PokerLab ties a campaign to the exact build it was planned with, so a build in use is
never replaced: install a newer commit into another folder. Uncommitted changes are not included.
"""
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

REPOSITORY = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=REPOSITORY, capture_output=True, check=True).stdout


def main():
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    folder = Path(sys.argv[1]).resolve()
    commit = git("rev-parse", "--verify", (sys.argv[2] if len(sys.argv) == 3 else "HEAD") + "^{commit}").decode().strip()
    if folder.exists():
        raise SystemExit(f"{folder} already exists. Choose a new folder.")
    src = folder / "src"
    src.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", commit))) as files:
        files.extractall(src, filter="data")
    shutil.copytree(src / "msvc", folder, dirs_exist_ok=True)
    (folder / "commit.txt").write_text(commit + "\n")
    print(f"Building {commit[:12]} in {folder}", flush=True)
    raise SystemExit(subprocess.call([sys.executable, "-B", str(folder / "build.py")], cwd=folder))


if __name__ == "__main__":
    main()
