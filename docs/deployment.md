# Deployment runbook (DRRP-enabled, release-agnostic)

This document describes how to deploy a release artifact to a host (Mac mini) in a way that is independent of the specific deployment target and includes a data-reversible rollback policy (DRRP).

## Release artifact model
- Artifacts are produced by GH Releases and include: code, deploy_manifest, and a database backup for that version.
- The artifact does not assume host OS specifics beyond what is declared in the manifest.
- The artifact contains a one-click deploy bootstrap script (one_click_deploy.sh).

## One-click deploy (Mac mini)
- Fetch the artifact from GitHub Releases (or a configured URL).
- Extract to /opt/quantumlending/releases/<version>.
- Create or reuse a Python virtual environment and install requirements.
- Update and load the launchd plist to point to the new release.
- Start the app via launchd and verify health.
- On success, keep the new release as the current; on failure, revert to old release using the rollback script.

## Canary deployment (optional)
- If enabled, deploy to a canary port first; run quick health checks; if healthy, switch the tunnel to point at the canary or roll forward as appropriate.

## Rollback policy (DRRP)
- Retain up to 3 recent releases as rollback targets (see deploy_manifest.yaml per artifact).
- Data reversibility gating: each release includes a reversible migrations flag and an associated backup.
- Rollback only possible if reversible; backups present.
- Admin UI shows rollout status and can trigger a rollback to any eligible version.
- Rollback procedure is defined in scripts/rollback_to_release.sh and in the deploy_manifest.

## Verification and runbooks
- Health checks on 8050; Cloudflare Access gate stays in front of public URL.
- Rollback can be executed with the rollback script using a historical version tag.
- All artifacts and backups are published through GH Releases.
