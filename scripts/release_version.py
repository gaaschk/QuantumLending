"""Select a QuantumLending version from fetched Git tags."""

import argparse
import re
import subprocess

VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).splitlines()


def versions(tags):
    return {
        tuple(map(int, match.groups())): tag
        for tag in tags
        if (match := VERSION.fullmatch(tag))
    }


def next_tag(mode, commit, run_id=""):
    current = versions(git("tag", "--points-at", commit))
    builds = [v for v in current if v[2] != 0]
    if mode == "build" and builds:
        return ""  # A retried main push must not increment twice.
    if mode != "build":
        if not builds:
            raise ValueError("This commit has no build tag yet; wait for its main push run.")
        for v, tag in current.items():
            if v[2] == 0 and git(
                "for-each-ref", "--format=%(contents:subject)", f"refs/tags/{tag}"
            ) == [f"QuantumLending release run {run_id}"]:
                return tag

    major, minor, build = max(versions(git("tag", "--list")), default=(0, 0, 0))
    if mode == "major":
        return f"v{major + 1}.0.0"
    if mode == "minor":
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{build + 1}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "major", "minor"))
    parser.add_argument("commit")
    parser.add_argument("--run-id", default="")
    args = parser.parse_args()
    if args.mode != "build" and not args.run_id:
        parser.error("a release requires --run-id")
    try:
        print(next_tag(args.mode, args.commit, args.run_id))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
