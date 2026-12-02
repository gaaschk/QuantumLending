#!/usr/bin/env bash
set -euo pipefail

RELEASE_VER=${RELEASE_VER:-$(git describe --tags --abbrev=0 2>/dev/null || echo v0.0.0)}
if [[ "$RELEASE_VER" == */* ]]; then
  echo "Release version cannot contain '/': $RELEASE_VER" >&2
  exit 1
fi

artifact="release-${RELEASE_VER}.tar.gz"
git archive --format=tar.gz --output="$artifact" HEAD
echo "Artifact created: $artifact"
