# Your local Supymem app

## Start with one command

Run `./start` from your Mac or Linux source checkout to prepare the app and open your desktop. Unix setup lists missing tools and asks before installing them. `./start --yes` accepts that prompt. `./start --check` checks desktop prerequisites without installing or launching; `./start --build` builds an installer with checksum-verified standalone Node and Python downloads; `./start --web` starts the browser interface without Rust or desktop webview tools.

On Windows, run `.\start.ps1` for the desktop or `.\start.ps1 --web` for the browser. Browser mode needs only Python 3.12 and Node 22 or newer. Use `.\start.ps1 --check` to list desktop prerequisites or `.\start.ps1 --build` to build an installer. Use **Keys and connections** to save keys or import your private data-folder `.env`. See [installation](install.md) for downloads and data locations.

## Choose your model

Choose **Try without a key (sample mode)** for fictional results, or save your model provider, model name, endpoint, and key. For a model already running on your laptop, choose OpenAI-compatible, its loopback `/v1` URL, and installed model name. A keyless loopback model needs no cloud key. Choose **Test your connection** before using real generated answers.

Keys belong on **Settings > Keys and connections**, not in chat. [The connection reference](keys.md) lists every accepted import name and per-field precedence. Sample mode does not require developer environment flags.

## Do one inspectable task

Create a venture and describe your idea. Ask Charlie to summarize it, then request one narrow research question. Built-in search and reading use the public web without a key. Check sources yourself. Ask for a small experiment plan and record your result.

Your request authorizes that work; saving a connection or enabling a switch does not authorize unrelated work. Outreach keeps disclosure, opt-out, postal address, suppression, permission checks, and caps; guessed emails stay off.

## Choose a build method

Open **Builds** and describe one task.

- **Build with my model** creates a browser prototype using your saved idea and request. Choose **Download app and source**, extract the ZIP and review **index.html** before opening it. Exports start with no records. Use **Back up data** and **Import data** to move them. **README.txt** explains the local storage and deployment options.
- For larger projects, [connect a coding tool](keys.md#coding-tools) and choose its named button, such as **Build with Codex**. Ask Charlie in chat for a landing page. Watch or stop the run in **Build activity**. The desktop app can open the result folder, Cursor or VS Code. On Windows, connected tools can build static pages, but runnable web-app checks are unavailable.

Neither option deploys automatically. In chat, a general app request can use your model when no tool is connected. If you name a tool, Charlie needs that tool.

### Change existing code

1. Ask **Open my project folder** in private chat. Supymem opens a separate folder for this venture, even before your first build.
2. Copy in just the source files your connected tool needs. Preserve their relative paths. Leave out credentials, `.env` files and production data.
3. Try “Use Codex to fix reports/revenue.sql so refunds reduce monthly revenue. Keep teams separate.” Use the name of your connected tool and your own file path.
4. Check the changed files in **Build activity**. Choose **Export** when the source archive is ready. Test the change on sample data before you move it into your project. A saved edit alone cannot prove the result is correct.

## Known issues

You can ask Charlie to find customers or run a scan. See [Known issues](../../README.md#known-issues) for what completed offline, what remains to check live, and where to retry or rebuild a failed page.

For a desktop stuck on loading, quit the app and run `./start --web` on Mac or Linux, or `.\start.ps1 --web` in Windows PowerShell. Open the exact printed loopback URL. See [troubleshooting](troubleshooting.md) if it still stalls. The browser launcher has a different default data folder. [Protect a backup](backups-security.md) before changing paths.
