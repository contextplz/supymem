# Contributing

[Run the desktop app from source](README.md#start-from-source). Choose **Try without a key** for fictional examples. Reproduce the issue in a disposable workspace before changing code.

## Choose a check

Run the checks that cover your change. The [Public CI workflow](.github/workflows/public-ci.yml) lists the exact dependencies and full test commands.

**Interface** · In `apps/console`, use Node 22 and pnpm 10.11.0.

```sh
pnpm install --frozen-lockfile --node-linker=hoisted
pnpm run typecheck
pnpm test
```

**Python and documentation** · From the repository root, use Python 3.12 in a virtual environment. Follow the “Install locked ./start source dependencies and test tools” step in Public CI. With that environment active, run a focused test. For example, check the setup guides and links with

```sh
python -m pytest -q tests/unit/infra/test_docs_match_code.py tests/unit/infra/test_local_docs_contract.py
```

For desktop changes, exercise the affected path in the app. See [installed acceptance](docs/self-hosting/ACCEPTANCE.md) for checks that need a packaged build.

## Open a pull request

1. Keep the change focused. Add a regression test and update affected instructions.
2. Explain what changed for the user, how to verify it, and which checks passed, failed or remain untested.
3. Preserve existing data, permissions, consent and spending limits. Connecting an account alone must never start unrelated work. Outreach must retain source disclosure, opt-out, suppression and send caps. Keep guessed email addresses off.

Use fictional examples and redact logs. Keep keys, environment dumps and customer data private. Follow [Security](SECURITY.md) for vulnerability reports and the [Code of Conduct](CODE_OF_CONDUCT.md) for discussions. Check [LICENSE](LICENSE) and [NOTICE](NOTICE) before adding third-party materials.
