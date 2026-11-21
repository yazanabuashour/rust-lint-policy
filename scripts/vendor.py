"""Vendor Rust lint policy into a consumer's TOML files."""

import argparse
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEGIN = "# BEGIN rust-lint-policy"
END = "# END rust-lint-policy"
MARKER = re.compile(r"^[ \t]*# (?:BEGIN|END) rust-lint-policy\b[^\n]*\n?", re.MULTILINE)
NAN = object()


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def source(commit, name):
    data = git("show", f"{commit}:policy/{name}")
    if (ROOT / "policy" / name).read_bytes() != data:
        raise ValueError(f"policy/{name} differs from {commit}; commit or restore it")
    return data.decode()


def digest(body):
    return hashlib.sha256(body.encode()).hexdigest()


def parse(text):
    return tomllib.loads(text, parse_float=lambda value: NAN if value.endswith("nan") else float(value))


def merge(local, shared, depth):
    result = local.copy()
    for key, value in shared.items():
        if key not in local:
            result[key] = value
        elif depth and isinstance(local[key], dict) and isinstance(value, dict):
            result[key] = merge(local[key], value, depth - 1)
        else:
            raise ValueError(f"local key {key!r} overlaps the policy")
    return result


def verify(prefix, body, suffix, depth):
    shared = parse(body)
    scope = shared
    if depth:
        for key in (("workspace", "lints") if depth == 3 else ("lints",)):
            if not isinstance(scope, dict) or scope.keys() != {key}:
                raise ValueError("policy region contains keys outside the selected lint scope")
            scope = scope[key]
        if not isinstance(scope, dict) or not all(isinstance(v, dict) for v in scope.values()):
            raise ValueError("policy lints must use tool tables")
    expected = merge(parse(prefix + suffix), shared, depth)
    if parse(prefix + body + suffix) != expected:
        raise ValueError("policy region is not at the expected TOML scope")
    return expected


def render(original, body, commit, depth):
    if not body.endswith("\n"):
        raise ValueError("policy source must end with a newline")
    block = f"{BEGIN} commit={commit} sha256={digest(body)}\n{body}{END}\n"
    markers = list(MARKER.finditer(original))
    if markers:
        if len(markers) != 2:
            raise ValueError("expected one complete policy region")
        start, end = markers
        previous = original[start.end():end.start()]
        header = re.fullmatch(
            rf"{BEGIN} commit=(?:[0-9a-f]{{40}}|[0-9a-f]{{64}}) sha256=([0-9a-f]{{64}})\n",
            start[0],
        )
        if not header or end[0] != END + "\n" or header[1] != digest(previous):
            raise ValueError("malformed or edited policy region; inspect before replacing")
        prefix, suffix = original[:start.start()], original[end.end():]
        verify(prefix, previous, suffix, depth)
    elif match := re.search(rf"^{re.escape(body)}", original, re.MULTILINE):
        prefix, suffix = original[:match.start()], original[match.end():]
    elif depth:
        prefix = original
        if not prefix.endswith("\n"):
            prefix += "\n"
        if not prefix.endswith("\n\n"):
            prefix += "\n"
        suffix = ""
    else:
        prefix, suffix = "", "\n" + original if original else ""

    expected = verify(prefix, body, suffix, depth)
    rendered = prefix + block + suffix
    if parse(rendered) != expected:
        raise ValueError("policy markers change TOML outside the region")
    return rendered


def read_target(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None, None
    if not stat.S_ISREG(mode):
        raise ValueError(f"{path}: expected a regular file, not a symlink or special file")
    return path.read_bytes(), stat.S_IMODE(mode)


def export(consumer, workspace, check):
    consumer = consumer.resolve(strict=True)
    if consumer.is_relative_to(ROOT):
        raise ValueError("export outside the producer tree")
    if os.path.lexists(consumer / ".clippy.toml"):
        raise ValueError(f"{consumer}/.clippy.toml: keep the Clippy config in clippy.toml")
    commit = git("rev-parse", "HEAD^{commit}").decode().strip()
    lints = source(commit, "lints.toml")
    if workspace:
        lints = re.sub(r"^\[lints\.", "[workspace.lints.", lints, flags=re.MULTILINE)

    changes = {}
    for name, body, depth in (
        ("Cargo.toml", lints, 3 if workspace else 2),
        ("clippy.toml", source(commit, "clippy.toml"), 0),
    ):
        path = consumer / name
        before, mode = read_target(path)
        try:
            original = (before or b"").decode()
            if depth:
                scope = "workspace" if workspace else "package"
                manifest = parse(original)
                if scope not in manifest:
                    raise ValueError(f"manifest must declare [{scope}]")
                existing = manifest.get("lints")
                if not workspace and isinstance(existing, dict) and existing.get("workspace") is True:
                    raise ValueError("package inherits lints; export to the workspace root instead")
            after = render(original, body, commit, depth).encode()
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        if before != after:
            changes[path] = ((before, mode), after)

    if not changes:
        print(f"Lint policy matches {commit}")
        return 0
    if check:
        files = ", ".join(path.name for path in changes)
        print(f"Lint policy differs from {commit}: {files}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix=".rust-lint-policy-", dir=consumer) as staging:
        for path, ((_, mode), after) in changes.items():
            staged = Path(staging) / path.name
            staged.write_bytes(after)
            if mode is not None:
                staged.chmod(mode)
        for path, (before, _) in changes.items():
            if read_target(path) != before:
                raise ValueError(f"{path} changed during export; rerun")
        for path in changes:
            (Path(staging) / path.name).replace(path)
            print(f"Exported {commit} to {path}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("consumer", type=Path, help="directory containing Cargo.toml")
    parser.add_argument("--workspace", action="store_true", help="export [workspace.lints]")
    parser.add_argument("--check", action="store_true", help="report drift without writing")
    args = parser.parse_args()
    try:
        return export(args.consumer, args.workspace, args.check)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"rust-lint-policy: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
