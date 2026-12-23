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

Choose **Connect a model**. Enter your key and choose **List available models** if your provider supports it, or enter the model name yourself. You can also [run a local model](docs/self-hosting/keys.md#your-ai-provider) with Ollama or LM Studio. **Try without a key** uses fictional data.

## Try one experiment

In [Settings > Capabilities](docs/self-hosting/configuration.md#your-capabilities), enable **Research** and **Run your experiments**.

Start a venture with a goal and a limit. For example,

> I have five hours a week and no audience. Pick a B2B service I could sell on my own. Choose a customer and a price. Run the first test. Don’t build anything, contact anyone, publish or create accounts.

Review the proposed test and its stop rule. After it runs, ask **“What’s our plan and why?”** Check the sources in chat. If Charlie read six sites but only one fit the customer description, you have one observation. You can [draft a question based on that match](docs/self-hosting/first-venture.md#research-one-question). You still need evidence that someone will pay.

[Run a private review or schedule the next one](docs/self-hosting/first-venture.md#review-the-results). Scheduled work uses your model budget and needs the app open and the computer awake.

## Build and draft

| Task | What you get |
| --- | --- |
| **Builds > Build with my model** | A private, single-user app. Try “Flag duplicate invoice numbers in a pasted list.” **Open app** keeps records on this computer. **Test my app** in private chat tries an example in a fresh copy. |
| **[Run a calculation on Mac](docs/self-hosting/first-venture.md#run-a-calculation-on-mac)** | A result, two sample checks and a reusable script in Builds. Run it with a new sample in the same chat without another model call. |
| **Watch my pilot** | Give Charlie a target and deadline. [Enter observations or drop a file](docs/self-hosting/first-venture.md#watch-a-private-pilot) to see which checks passed and what still blocks release. |
| **Fill a form** | Practice in an offline copy, or [review answers on the original site](docs/self-hosting/first-venture.md#practice-filling-a-form). You control sign-in, what the model sees and which answers Charlie types. Websites can autosave. You submit. |
| **Use on Mac** | A saved reply in a new Numbers, Pages or TextEdit file. **Revise a copy** starts from Charlie’s last draft and preserves your original file. |

## Build with your own coding tool

Codex, Claude Code, Cursor and OpenCode support builds. Sign in and approve the tool in **Settings > Keys and connections > Coding tools**. Cursor requires a CLI that supports its sandbox. [Check tool requirements and permissions](docs/self-hosting/SECURITY_MODEL.md#connected-coding-tools).

Open **Builds** and choose a tool, such as **Build with Codex**. If your chosen tool is unavailable, Charlie pauses. Supymem does not fall back to its own builder without your direction.

To use your model even when a tool is connected, try **“Build a private app to flag overdue invoices without Codex.”** Your model can build a separate prototype. It won’t edit an existing project.

Already have code? Ask **“Open my project folder”** in private chat and [edit a copy with your tool](docs/self-hosting/QUICKSTART.md#change-existing-code). Check the build report to see which tests ran. On Windows, connected tools support static pages. Runnable web-app checks are unavailable there.

## Your data

Open **Settings > Keys and connections > Your data and recovery** to export your data, create a backup or restore a backup. A [restore](docs/self-hosting/backups-security.md) replaces your local SQLite workspace.

## Known issues

- Customer searches and website checks can return incomplete samples. On one Mac run, Charlie read six websites and could verify only one against the buyer criteria. Check the sources before drawing conclusions. [Troubleshoot incomplete work](docs/self-hosting/troubleshooting.md#customer-search-stops-page-qa-fails-or-a-requested-scan-never-runs).
- A failed page build cannot be published. Connect a tool in **Settings > Keys and connections > Coding tools**, then request a new page. A failed check leaves your previous saved page in place.

## Contribute

[Contributing](CONTRIBUTING.md) · [Architecture](docs/self-hosting/architecture.md) · [Release checks](docs/self-hosting/ACCEPTANCE.md) · [Report a security issue](SECURITY.md) · [Apache-2.0 license](LICENSE) · [Notices](NOTICE) · [Third-party licenses](docs/self-hosting/THIRD_PARTY.md)
