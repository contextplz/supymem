# Supymem

Supymem is an open-source desktop app for running a business experiment while you’re away. Give Charlie a goal, a budget and a reason to stop. Charlie can research buyers, draft a prototype and use the results to choose the next test. Ask “What’s our plan and why?” or open **Idea** to see what changed.

Your workspace stays on your computer. Bring your own model and accounts. No Supymem account or server is required. Cloud models receive prompts and relevant context, search services receive queries, and connected tools receive task inputs.

## Start from source

Clone the desktop branch with Git in Terminal or PowerShell.

```sh
git clone --branch codex/local-download https://github.com/contextplz/supymem.git
cd supymem
```

| Desktop | Check prerequisites | Launch | Build an installer |
| --- | --- | --- | --- |
| macOS | `./start --check` | `./start` | `./start --build` |
| Windows | `.\start.ps1 --check` | `.\start.ps1` | `.\start.ps1 --build` |

Install any tools the check lists. First launch downloads dependencies and can take several minutes. See [installation](docs/self-hosting/install.md) for Linux and installer details.

Choose **Connect a model** and enter your provider’s model name and API key, or [run a local model](docs/self-hosting/keys.md#your-ai-provider) with Ollama or LM Studio. **Try without a key** uses fictional data.

## Try one experiment

In [Settings > Capabilities](docs/self-hosting/configuration.md#your-capabilities), enable **Research** and **Run your experiments**.

1. Start a venture. “I want to help freight brokers spot duplicate charges on carrier invoices.”
2. Ask “Run a competitor scan. Find tools that already check freight invoices.” Open the sources and check what each product does.
3. Ask “Design a test I can run with three brokers before I build anything.” Record what happened in **Experiments**.
4. For a private review, enable **Routines**, **Background work** and **Draft content** in Capabilities. Choose **New chat** and ask “Run a founder review now.” This runs once. Use **Add pilot result** in that chat to compare your outcome with the target. Label simulations clearly.

To schedule daily reviews, choose a time and time zone in **Company controls > Your routines**. Pause them there anytime. Keep the app open and the computer awake. Reviews use your model budget and prepare private drafts without sending or publishing.

## Build and draft

- **Builds > Build with my model** creates a small browser app without a coding subscription. Try “Flag duplicate invoice numbers in a pasted list.” The desktop app saves the ZIP in **Supymem Exports** in your home folder. Extract the ZIP, review the code and open **index.html**. Data resets on reload. The deployment guide uses your own Cloudflare Pages account.
- **Fill a form** drafts answers in a private Chrome window. Your vision model receives the facts, questions and a screenshot of the blank draft. In private chat, try “Fill the practice YC application. Facts: ParcelLens checks freight bills for duplicate charges.” Review the filled copy and the fields left blank. Supymem cannot submit forms.
- **Use on Mac** turns a saved reply into a new Numbers, Pages or TextEdit file. **Revise a copy** starts from Charlie’s last draft and leaves manual edits alone.

## Build with your own coding tool

Codex, Claude Code, Cursor and OpenCode support builds. Sign in and approve the tool in **Settings > Keys and connections > Coding tools**. Cursor requires a CLI that supports its sandbox. [Check tool requirements and permissions](docs/self-hosting/SECURITY_MODEL.md#connected-coding-tools).

Choose **Builds > Build with your coding tool**. If a named tool is unavailable, Supymem does not fall back to its own builder. General app requests can use your model.

## How it runs

The desktop app starts and stops the local API and worker. See [desktop architecture](docs/self-hosting/DESKTOP.md) and [release checks](docs/self-hosting/ACCEPTANCE.md).

## Your data

Open **Settings > Keys and connections > Your data and recovery** to export your data, create a backup or restore a backup. A [restore](docs/self-hosting/backups-security.md) replaces your local SQLite workspace.

## Known issues

- Customer searches and website checks can return incomplete samples. On one Mac run, Charlie read six websites and could verify only one against the buyer criteria. Check the sources before drawing conclusions. [Troubleshoot incomplete work](docs/self-hosting/troubleshooting.md#customer-search-stops-page-qa-fails-or-a-requested-scan-never-runs).
- A failed page build cannot be published. Connect a tool in **Settings > Keys and connections > Coding tools**, then request a new page. A failed check leaves your previous saved page in place.

## Contribute

[Contributing](CONTRIBUTING.md) · [Report a security issue](SECURITY.md) · [Apache-2.0 license](LICENSE) · [Notices](NOTICE) · [Third-party licenses](docs/self-hosting/THIRD_PARTY.md)
