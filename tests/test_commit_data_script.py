"""Due workflow che scrivono lo stesso file: il secondo aggiornamento non si perde e non cancella il lavoro altrui."""
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "commit_data.sh"


def git(cwd, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


def save(cwd, msg, *files):
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_REF_NAME"}
    return subprocess.run(["bash", str(SCRIPT), msg, *files], cwd=cwd, capture_output=True, text=True, env=env)


def setup(tmp):
    git(tmp, "init", "-q", "--bare", "-b", "main", "o.git")
    git(tmp, "clone", "-q", "o.git", "a")
    a = tmp / "a"
    git(a, "checkout", "-q", "-B", "main")
    (a / "p.csv").write_text("X,1\n")
    (a / "altro.csv").write_text("v1\n")
    git(a, "add", "."), git(a, "commit", "-q", "-m", "base"), git(a, "push", "-q", "origin", "main")
    git(tmp, "clone", "-q", "o.git", "b")
    return a, tmp / "b"


def test_overlapping_updates_are_both_kept(tmp_path):
    a, b = setup(tmp_path)
    (a / "p.csv").write_text("X,2\n")
    (a / "altro.csv").write_text("v2\n")
    assert save(a, "primo", "p.csv", "altro.csv").returncode == 0
    (b / "p.csv").write_text("X,3\n")
    r = save(b, "secondo", "p.csv", "manca.csv")
    assert r.returncode == 0, r.stderr
    assert git(b, "show", "origin/main:p.csv") == "X,3\n"
    assert git(b, "show", "origin/main:altro.csv") == "v2\n"
    assert git(b, "log", "--format=%s", "origin/main").split() == ["secondo", "primo", "base"]


def test_no_change_and_failure_are_reported(tmp_path):
    a, _ = setup(tmp_path)
    assert "Nessuna modifica" in save(a, "x", "p.csv").stdout
    (a / "p.csv").write_text("X,9\n")
    git(a, "remote", "set-url", "origin", str(tmp_path / "assente.git"))
    assert save(a, "x", "p.csv").returncode != 0
