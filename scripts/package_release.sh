#!/usr/bin/env bash
set -euo pipefail

# Simple artifact packager for GH Releases
# Assumes release version is in the git tag (vX.Y.Z) or manually specified via RELEASE_VER env

RELEASE_VER=${RELEASE_VER:-}
if [[ -z "$RELEASE_VER" ]]; then
  # derive version from latest tag if present
  RELEASE_VER=$(git describe --tags --abbrev=0 2>/dev/null || echo "v0.0.0")
fi
WORKDIR=$(pwd)
ARTIFACT="release-${RELEASE_VER}.tar.gz"
TMP=$(mktemp -d)

echo "Packaging release ${RELEASE_VER} to ${ARTIFACT} in ${WORKDIR}"

# Prepare a clean bundle
rm -f "$ARTIFACT"
mkdir -p "$TMP/app" "$TMP/docs" "$TMP/deploy" 
cp -R app docs deploy manifest deploy_manifest.yaml README.md docs/deployment.md  "$TMP/" 2>/dev/null || true

# Simpler: just tar the repo's top-level with minimal extras
git ls-files | tar -czf "$ARTIFACT" -T - >/dev/null 2>&1 || true

echo "Artifact created: $ARTIFACT"
ls -lh "$ARTIFACT"
