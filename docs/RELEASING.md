# Release Supymem Local

## Prepare the public source

Use a clean checkout of the public repository with full history. The reviewed commit supplies both the source archive and the installer. Never export a private checkout or include its history.

Install Gitleaks 8.30 or later and follow the Python 3.12 setup in [Public CI](../.github/workflows/public-ci.yml). Run these commands in Bash from the repository root.

```sh
set -euo pipefail
test -z "$(git status --porcelain)"
export PUBLIC_CHECK_PYTHON="$PWD/.venv/bin/python"
python3 scripts/desktop_version.py check
bash scripts/check_public.sh
candidate=$(git rev-parse HEAD)
snapshot=$(mktemp -d)
git archive "$candidate" | tar -xf - -C "$snapshot"
bash scripts/check_public.sh "$snapshot"
bash scripts/check_public.sh --check-tree "$snapshot"
```

Stop on a failed scan or test. Review the [notices and assets](self-hosting/THIRD_PARTY.md) for the source and each installer. Verify that the archive preserves the Charlie portrait and swing. Check the version against the [changelog](../CHANGELOG.md).

## Verify the candidate

Run Public CI on the same commit. Check all 16 SQLite shards, the offline journey, console, Compose and Tauri checks. The [desktop installer workflow](../.github/workflows/desktop-installers.yml) produces test builds. GitHub enables manual runs once the workflow exists on the default branch. Select the reviewed commit’s branch when starting a run and verify its commit ID. Keep signing credentials off GitHub.

Build from a clean checkout of the verified commit. On macOS run `./start --check --build` and `./start --build`. On Windows run `.\start.ps1 --check` and `.\start.ps1 --build`. See the [desktop guide](self-hosting/DESKTOP.md) for bundle paths and the [Linux guide](self-hosting/linux-service.md) for AppImage packaging.

## Website downloads

Sign the final Mac build locally with Developer ID, notarize it with Apple and staple the ticket. Anyone inspecting the signed app can see the certificate holder’s name. Keep certificates, private keys, signing profiles and signed installers out of the repository. Ad-hoc builds are for local testing.

Run the [release gates](self-hosting/RELEASING.md#release-gates) and [installed acceptance](self-hosting/ACCEPTANCE.md) on each final installer. Record SHA-256 checksums with `shasum -a 256` or `Get-FileHash -Algorithm SHA256`. Verify the files served by the website against those checksums and link the corresponding public source commit. Complete the [release checklist](self-hosting/PUBLIC_RELEASE_CHECKLIST.md) before announcing a release.
