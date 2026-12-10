"""What produced a result: the model, the prompt fingerprint and the code commit, saved with every experiment."""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]  # the repository root


def run_info(with_model=True):
    from parcel import model
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5).stdout.strip() or None
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "code/parcel", "code/app.py"], cwd=ROOT, capture_output=True, text=True, timeout=5).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        commit, dirty = None, None
    return {"model": os.environ.get("LLM_MODEL") if with_model else None, "prompt_version": model.prompt_version(),
            "code_commit": commit, "uncommitted_changes": dirty}
