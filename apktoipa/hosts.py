"""Find, download or build the iOS host app each kind of APK needs."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import ConvertError

ROOT = Path(__file__).resolve().parent.parent
HOSTS = Path(os.environ.get("APKTOIPA_HOSTS", ROOT / "hosts"))
REPO_FILE = ROOT / "hosts" / "repo.txt"


def host_name(plan):
    if plan.kind == "godot":
        return "godot-" + plan.data["version"]
    return "love" if plan.kind == "love" else "web"


def _gh(*args, check=True):
    exe = shutil.which("gh")
    if not exe:
        raise ConvertError("This game needs an engine build from GitHub, and the GitHub CLI isn't installed. "
                           "Install it with: winget install GitHub.cli")
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    r = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", **flags)
    if check and r.returncode:
        raise ConvertError("GitHub CLI: " + (r.stderr.strip() or r.stdout.strip()))
    return r


def _download(repo, name):
    HOSTS.mkdir(exist_ok=True)
    r = _gh("release", "download", name, "-R", repo, "-p", f"{name}.zip", "-D", str(HOSTS), "--clobber", check=False)
    return r.returncode == 0 and (HOSTS / f"{name}.zip").exists()


def ensure(plan, log=print, allow_build=True):
    name = host_name(plan)
    path = HOSTS / f"{name}.zip"
    if path.exists():
        return path
    if not REPO_FILE.exists():
        raise ConvertError(f"The iOS host '{name}' is missing from {HOSTS}.")
    repo = REPO_FILE.read_text().strip()
    log(f"Getting the iOS engine '{name}' from GitHub...")
    if _download(repo, name):
        return path
    if plan.kind != "godot" or not allow_build:
        raise ConvertError(f"The iOS host '{name}' isn't available in {repo}.")

    version = plan.data["version"]
    log(f"Godot {version} hasn't been built for iOS yet. Building it on GitHub (one time only, "
        "usually 10-25 minutes)...")
    before = {r["databaseId"] for r in _runs(repo)}
    _gh("workflow", "run", "godot.yml", "-R", repo, "-f", f"version={version}")
    run, deadline = None, time.time() + 90 * 60
    while time.time() < deadline:
        time.sleep(15)
        for r in _runs(repo):
            if run is None and r["databaseId"] not in before and version in r["displayTitle"].split():
                run = r["databaseId"]
                log(f"Build started: https://github.com/{repo}/actions/runs/{run}")
            if r["databaseId"] == run and r["status"] == "completed":
                if r["conclusion"] != "success":
                    raise ConvertError(f"The Godot {version} build failed. Log: "
                                       f"https://github.com/{repo}/actions/runs/{run}")
                if _download(repo, name):
                    return path
                raise ConvertError("The build finished but its result couldn't be downloaded.")
    raise ConvertError("The GitHub build took longer than 90 minutes. Try again later.")


def _runs(repo):
    r = _gh("run", "list", "-R", repo, "-w", "godot.yml", "-L", "20",
            "--json", "databaseId,status,conclusion,displayTitle")
    return json.loads(r.stdout or "[]")
