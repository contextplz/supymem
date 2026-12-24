---
name: Desktop release checklist
about: Verify the source and each desktop installer before distribution.
title: 'Desktop release: '
labels: ''
assignees: ''
---

## Candidate

Record the public source commit, version, release owner and test platforms. Link the relevant workflow runs. Keep private logs, user data, signing credentials and recovery material out of this issue.

## Source

- [ ] The version matches the changelog and `python3 scripts/desktop_version.py check`.
- [ ] [Public CI](../workflows/public-ci.yml) passed for the recorded commit.
- [ ] The [source review](../../docs/self-hosting/PUBLIC_RELEASE_CHECKLIST.md) covers all public refs, licenses, notices and the actual installer contents.

## Installer checks

[Build desktop installers](../workflows/desktop-installers.yml) runs manually on macOS and Windows. It uploads test artifacts. It does not publish a release.

- [ ] The Mac sample journeys passed for the candidate.
- [ ] The Windows installation, restart and sample venture passed. Check the final job status because the installer uploads before the UI test.
- [ ] For each platform offered, record OS, architecture, SHA-256 and [installed acceptance results](../../docs/self-hosting/ACCEPTANCE.md). Separate sample results from live provider checks and record any blockers.
- [ ] Confirm workspace recovery and record the [rollback plan](../../docs/self-hosting/RELEASING.md#roll-back).

## Website downloads

- [ ] Keep signing and notarization in the private distribution process. Verify the Mac signature and notarization on the final website build.
- [ ] Verify the downloaded bytes against the recorded SHA-256 and repeat installation and first launch on a clean machine.
