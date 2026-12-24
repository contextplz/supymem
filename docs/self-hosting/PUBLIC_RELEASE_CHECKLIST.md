# Public release checklist

Use this checklist for the exact commit you intend to distribute.

## Before publishing

- Start with a clean checkout of the public repository with full history. Review every public ref. Build the source archive and installer from the same reviewed commit.
- Exclude real `.env`, keys, credential-tool folders, private data, local databases, encrypted settings, logs, spending receipts, and backup archives. Encryption does not make them public.
- Scan the public Git history and the archive separately. A missing scanner, shallow history, unreadable file, malformed report, or remaining finding must block publication. Do not suppress findings by weakening the guard.
- Investigate suspected credentials privately. Revoke any confirmed exposed key and remove it from every public ref; never record its value in an issue or command.
- Review binary attachments, archives, asset metadata, LFS objects, and release artifacts separately. Text scanning is not proof of their safety or redistribution rights.
- Retain root LICENSE, NOTICE, and required upstream notices. Review [the inventory](THIRD_PARTY.md) for uncleared data and artwork. Confirm redistribution rights for each included asset.
- Run installed acceptance on every target and preserve actual failure evidence. Repeat customer search and requested scans live; offline completion does not pass this gate. Earlier failed pages are not publishable; check new builds through your connected coding tool before claiming completion. See [Known issues](../../README.md#known-issues).

## Must-resolve upstream notices

Do not publish copied algorithms without retaining their complete upstream copyright and permission notices. Root [NOTICE](../../NOTICE) now contains the Paperclip and Munder copyright notices and complete MIT terms. Attribution alone is not a complete license notice.

- `services/company_os/app/paperclip/`: retain root NOTICE. The referenced `vendor/paperclip/LICENSE` clone path is absent; that is not an absence of the source-tree notice.
- `services/company_os/app/munder/`: retain root NOTICE. The referenced `vendor/munder-difflin/LICENSE` clone path is absent. Do not include separately licensed non-commercial artwork.

Review the notices against the exact upstream revisions and include them in your actual source and binary distribution. Other unresolved data or asset rights remain separate release gates.

## Verify the public archive

Follow the [maintainer release procedure](../RELEASING.md#prepare-the-public-source) to scan the repository, create the archive with `git archive` and check its contents. Stop on any failed check. Keep required runtime files in the archive.

## Preserve the local product and safety

Your local desktop uses saved connections, built-in reading and keyless search, and owner capability switches. No hosted identity service, platform wallet, hidden flag, policy row, administrator, or old hosted bridge compatibility is required to enable a shipped local feature.

Do not weaken ownership, URL validation, atomic storage, backup validation, consent, suppression, disclosure, opt-out, postal address, or send caps. Guessed emails stay off. Saving credentials or enabling a switch must not start work you did not request.

Follow [Releasing](RELEASING.md#release-gates) and [acceptance](ACCEPTANCE.md). Keep the release draft until source scans, notices, installed startup, private storage, settings, and recovery gates pass with evidence from the actual candidate.
