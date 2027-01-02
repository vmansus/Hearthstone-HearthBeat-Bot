"""Produce one changed-files ZIP per supported base release, never execute its contents."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.update_files import MAX_INDEX, validate_index
from src.app_updates import REPOSITORY, version_key


def build_delta(directory, old, new, *, output=None):
    validate_index(old)
    validate_index(new)
    if version_key(old["version"]) >= version_key(new["version"]):
        raise ValueError("Not an upgrade")
    original = {e["path"]: e["sha256"] for e in old["files"]}
    changed = [e for e in new["files"] if original.get(e["path"]) != e["sha256"]]
    patch = (output or directory) / ("update-from-" + old["version"] + ".zip")
    with zipfile.ZipFile(directory / "update-files.zip") as src, zipfile.ZipFile(
        patch, "x", zipfile.ZIP_DEFLATED, compresslevel=1
    ) as dest:
        for entry in changed:
            name = entry["path"]
            with src.open(name) as source, dest.open(name, "w") as out:
                shutil.copyfileobj(source, out, 1024 * 1024)
    with zipfile.ZipFile(patch) as z:
        for entry in changed:
            with z.open(entry["path"]) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                    raise ValueError("Incorrect delta member")
    print(old["version"], len(changed), "changed files", patch.stat().st_size, "bytes")
    return patch


def main(directory):
    new = validate_index(json.loads((directory / "update-manifest.json").read_bytes()))
    previous = json.loads(subprocess.check_output([
        "gh", "api", "repos/" + REPOSITORY + "/releases?per_page=30"
    ]))
    count = 0
    for release in previous:
        if release["draft"] or release["prerelease"]:
            continue
        tag = release["tag_name"]
        if not tag.startswith("v") or version_key(tag[1:]) >= version_key(new["version"]):
            continue
        asset = next((a for a in release["assets"] if a["name"] == "update-manifest.json"), None)
        if not asset:
            continue
        url = f"https://github.com/{REPOSITORY}/releases/download/{tag}/update-manifest.json"
        with urlopen(url, timeout=60) as response:
            raw = response.read(MAX_INDEX + 1)
        if len(raw)>MAX_INDEX or "sha256:"+hashlib.sha256(raw).hexdigest()!=asset["digest"]:
            raise ValueError("Invalid previous update manifest")
        old = json.loads(raw)
        if old["version"] != tag[1:]:
            raise ValueError("Mismatched previous release")
        build_delta(directory, old, new)
        count += 1
        if count == 3:
            break
    if not count:
        raise RuntimeError("No published base release found")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    main(parser.parse_args().directory)
