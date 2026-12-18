# Supymem

Charlie helps you decide what to try next with your startup. Describe your idea, bring in research, and record what happened when you tested it. Ask **“What should I do next?”** to get a recommendation you can act on.

Supymem is an Apache-2.0 desktop app. It runs on your computer with your model and accounts. You don't need a Supymem account or a Supymem server.

## Start from source

If you have a trusted installer, open the disk image, drag **Supymem Local** to **Applications**, and open it. This repository currently provides source and release candidates.

To run from source, open Terminal and run these commands.

```sh
git clone --branch codex/local-download https://github.com/contextplz/supymem.git
cd supymem
./start
```

The first launch downloads packages and can take several minutes. The launcher lists missing tools before installing them. For Windows, use `.\start.ps1` in PowerShell. See [installation](docs/self-hosting/install.md) for prerequisites and troubleshooting.

## Connect a model

Choose **Connect a model** and enter your provider's key and model name. You can also use Ollama or LM Studio on your computer with no key. [Model setup and .env settings](docs/self-hosting/keys.md) cover both paths. To explore without a provider, choose **Try without a key**. Sample results are fictional.

1. Describe the problem and who has it. For example, “Warehouse managers lose an hour each day reconciling shift notes.”
2. Ask Charlie to research alternatives or find potential customers. Review the sources before relying on a finding.
3. Design a test, then record the outcome in **Experiments**. Include what surprised you.
4. Ask what to do next. Where multiple steps are available, your model can choose one and explain why. The app supplies the button and decides which actions are available. A recommendation alone starts no work.

Model calls can include your idea, saved preferences, research, build status and results. Search services receive queries. Connected tools receive the inputs needed for the work you request. You can review connections in **Settings > Keys and connections**.

## Work while you’re away

In a private chat, ask “Run a founder review now.” Charlie uses saved evidence to choose a next step and prepare a private draft. To build on a draft with sources, ask in the same chat. Charlie can use the latest cited draft there. Choose **Add pilot result** or type “Pilot result: 4 of 10 trials passed. We needed 8.” Charlie compares it with the previous review in that chat and prepares the next private work immediately. Mark simulations explicitly. A reported result is not a verified payment.

For a recurring review, ask “Every morning run a founder review.” Keep the desktop app open and the computer awake. An unchanged review can skip a model call. Open **Company controls** to adjust time zones and quiet hours. Ask “Pause routine Private founder review” to stop it. Reviews can use your model budget. They can’t send, publish or spend on your behalf.

## Draft a form on Mac or Windows

Choose **Fill a form** and review the prefilled company facts. Try the practice application, enter a public HTTPS address or paste questions from an application behind a login. Supymem opens a temporary Chrome window and sends the facts, field labels and an image of the blank draft to your vision model. It checks the entered values and shows which questions it skipped.

The draft uses an offline copy of blank text fields and dropdowns. It can’t access your signed-in browser, run website scripts or submit. Check the answers before using them. Keep private details out of the facts box.

## Use a reply on your Mac

On a saved venture reply, choose **Use on Mac**. Describe the document you need or let Charlie choose an app. For example, ask for a follow-up tracker in Numbers or a one-page brief in Pages. Your model receives the selected reply and instructions. Supymem writes a new file in `Desktop drafts` inside its local data folder. It opens only that document in Numbers, Pages or TextEdit and checks what the app read back. macOS may ask for Automation permission. Without it, check the document yourself. Choose **Revise a copy** to ask for another version while the draft is open in chat. Charlie starts from the last generated draft and leaves your manual edits in the native app private. No existing document is edited. This feature does not provide general desktop control.

## Build an app

Open **Builds**, describe one task and choose **Build with my model**. Your configured model receives the request and saved idea. It can make a small, self-contained browser app such as a quote calculator. Download the ZIP, review the source and open `index.html`. The included guide explains how to deploy on your own Cloudflare Pages account. No separate coding subscription is required. Reloading clears in-memory data. This option does not create a backend or shared accounts.

For larger projects, choose **Build with your coding tool**.

Codex, Claude Code, Cursor and OpenCode support builds. Connect your tool in **Settings > Keys and connections > Coding tools** and approve its location. Cursor requires a CLI that supports its sandbox. If no tool is connected, a general app request in chat can use your configured model. Requests naming a specific coding tool still require that tool. [Coding tool setup](docs/self-hosting/SECURITY_MODEL.md#connected-coding-tools) explains sign-in and permissions.

To continue in your own Coder workspace, extract the ZIP or open your coding tool’s result folder. Upload the project files through [Coder File Browser](https://coder.com/docs/workspaces/workspace-access/filebrowser) if your workspace offers it. Supymem does not control remote Coder sessions.

## How it runs

The desktop app starts the interface, background worker, local API and coding tools bridge on this computer. Quit the app to stop them.

## Your data

Your workspace uses SQLite. On a Mac it lives in `~/Library/Application Support/Supymem Local`. On Windows it lives in `%LOCALAPPDATA%\Supymem Local`.

Go to **Settings > Keys and connections > Your data and recovery** to export your data, create a backup, or restore a backup. Importing replaces the current workspace after backing it up. Read [backup and recovery](docs/self-hosting/backups-security.md) before moving data.

## Build an installer

Use `./start --build` on Mac or `.\start.ps1 --build` on Windows. Look in `src-tauri/target/release/bundle/` for the result. The manual **Build desktop installers** workflow makes test artifacts without publishing a release. [Release checks](docs/self-hosting/ACCEPTANCE.md) cover clean installations and live workflows.

## Known issues

Customer searches can return fewer matches than requested. In a live Mac trial, one of three requested bakeries matched. Check each candidate against its source. For a focused search, try “Run a competitor scan. Find existing tools for warehouse inventory planning.” Check each suggested product against its original page. If built-in search is limited, you can choose OpenAI with your existing OpenAI connection, Tavily or Exa under **Settings > Keys and connections > Your search and page reader**. Provider charges may apply. If your request stalls, open **Settings > Capabilities** and check **Research**, plus **Find customers** for a search or **Run your experiments** for a scan. Follow the setup steps shown, then retry and verify that the work finishes. Partial leads or a scan plan alone are not completed results.

A failed landing page build cannot be published. Connect a supported tool in **Settings > Keys and connections > Coding tools**, then request a new page. A failed check leaves your previous saved page in place.

Read [Contributing](CONTRIBUTING.md) to work on the app and [Security](SECURITY.md) to report a vulnerability privately. The code is licensed under [Apache-2.0](LICENSE). Keep [NOTICE](NOTICE) and check the [third-party inventory](docs/self-hosting/THIRD_PARTY.md) before redistributing.
