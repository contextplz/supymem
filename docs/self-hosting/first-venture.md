# Your first venture

A venture keeps your idea, conversation, sources, documents, and progress together. Start with a task you can inspect.

## Open your app

Run `./start`, `.\start.ps1` on Windows, or open your installed app. Choose sample mode for fictional examples, or save your model on **Settings > Keys and connections > Your AI provider** and choose **Test your connection**. Keys never go in chat. Use [troubleshooting](troubleshooting.md) if it fails.

## Describe your idea

Choose **New venture**. Tell Charlie what you want to make, who would use it, the problem, and your constraints. Ask for a summary, inspect it, and request corrections. You do not need a company name first.

## Research one question

Start in private chat. Built-in search and page reading need no separate key. For example, ask “Assess 4 qualified businesses, screen up to 8 public websites of US payroll providers for a published monthly price. Stop if fewer than 2 sites qualify.”

Check how many sites Charlie could assess and open the sources behind each match. A missing price on the page doesn’t tell you what the company charges.

To follow up, enable **Draft content**. Ask “Draft a private question for Example Payroll using the saved website check. Quote the price and ask what changes at 50 employees. Do not send anything.” Use one business name or domain marked as a match in the latest check. The draft stays in chat.

## Plan an experiment

Ask for a small experiment with a measurable result. Your request authorizes that work; saving credentials or enabling a switch authorizes no unrelated work. **Settings > Capabilities** opens **Your capabilities** and names missing fields to complete on Keys and connections.

## Review the results

1. Open **Idea** to compare the current plan with earlier ideas. Ask “Why did we pivot?” in chat to see what influenced the change.
2. For a one-time review, enable **Routines**, **Background work** and **Draft content** in **Settings > Capabilities**. Choose **New chat** and ask “Run a founder review now.” Check the recommendation against the original target. Use **Add pilot result** to record what happened. Label simulations clearly.
3. For daily reviews, choose a time and time zone in **Company controls > Your routines**. Keep the computer awake and the app open. Reviews use your model budget and prepare private drafts. Pause them there or ask “Pause my daily founder review.”

## Practice filling a form

With Chrome and a vision model, ask in private chat “Fill the practice YC application. Facts: ParcelLens checks freight bills for duplicate charges.” Check that unknown details stay blank. The draft stays unsubmitted.

By default, **Fill a form** makes an offline copy. Your vision provider receives the facts, questions and a picture of the blank copy. If you already have the questions, choose **Paste questions**.

To work on the website itself, enter its public HTTPS address and select **Use the original form**. You can also start in private chat with “Fill the original form at https://example.org/apply. Facts: ParcelLens checks freight bills.” Replace the example address and facts with your own.

1. Open the link in the temporary Chrome window. Sign in there yourself. Keep passwords and codes out of chat.
2. Return to **Fill a form**. Review the blank text fields and select which questions to send to your model with the public facts. This mode sends no page images.
3. Check the answer, source quote and destination before approving. The website may save changes immediately. Charlie skips existing answers and stops if the page changes.
4. Review the result in Chrome. You control navigation and submission. Use **Inspect next page** for another page on the same site.
5. On Mac, choose **Save checked answers in TextEdit** before closing the temporary window. The file includes answers Charlie verified across pages. Closing the window ends the session. The website may keep any changes it saved.

## Known issues

You can ask Charlie to find customers or run a scan. Partial leads, failed page builds, and proposed scans are not completed work. See [what to check before retrying](../../README.md#known-issues).

## Try the smallest useful prototype

Start a venture with a task a customer could test. Try “Let me paste invoice numbers and highlight duplicates. Keep this private.” If Charlie proposes a private app, review the test, then choose **Build and test with my model**. You can also describe the task in **Builds** and choose **Build with my model**.

1. Choose **Open app**. Try a repeated number and a list with no duplicates. Check the save indicator and reload the page.
2. In private chat ask “Test my app.” Charlie runs the saved example in a clean copy of Chrome. You can also choose **Run example again** in Builds. Replaying the saved example uses no model call. A new example may use your model.
3. Choose **Download app and source** to keep the code. Each version and export starts with empty records. Use **Back up data** and **Import data** to move records. See **README.txt** in the ZIP for storage and deployment instructions.

For a landing page or a larger project, [build with a connected coding tool](QUICKSTART.md#choose-a-build-method). Nothing publishes automatically.

## Run a calculation on Mac

Ask in private chat, “We make $29 per account and spend $4 serving it. Fixed costs are $2,201 a month. How many accounts cover our costs?” Charlie can choose to run code. A **Calculated on this Mac** result shows the actual output. Here 88 accounts leave you $1 short, so you need 89.

To keep a reusable calculation, try this with invented figures.

```text
Calculate net revenue in cents from a single row of sales cents,refund cents. Return only the integer.
Input:
3451,823
Expected: 2628
```

Charlie writes a JavaScript function and runs two examples with Node on your Mac. If a check fails, Charlie can try one correction using the original examples. The optional **Expected** line checks your own result separately. A mismatch leaves the previous script in place.

In the same chat, send the following to reuse the code without another model call. The answer should be 153.

```text
Run my script again.
Input:
199,46
```

For private figures, use **Builds > Open app**. Your chat may be included in later model requests. **Use example** lets you try the sample without changing your saved data. A local script stays separate from the product you’re testing with customers.

**Download app and source** includes the same function and runner Charlie used. Review the code before running it outside Supymem’s sandbox. With Node 22 or newer, `node run.mjs` prints the results for both examples. To process one file from your own project, run `node run.mjs input.csv` from the extracted folder.

## Watch a private pilot

Ask in private chat “Watch my pilot for a week. At least four of five people must complete setup unaided. Nobody may use the wrong endpoint.” Review the criteria and choose **Start watching**. Keep **Background work** enabled, Supymem open and your computer awake.

Choose **Enter results** for a small group, or **Open folder** and add one CSV or JSON file per trial. **Use files instead** lists the exact columns. Give each person a distinct anonymous observation. Leave out passwords and personal details. The app checks observations you supply. It does not recruit testers.

If four people finish but one uses the wrong endpoint, the decision is **Hold release**. Ask “What’s next?” in the same private chat or open **Idea** for the reason. An automated example can pass while the pilot still fails. Keep practice data in a separate venture.

Paid revisions start off. You can choose one saved app and a daily limit before starting the watch. A failed trial can then prompt a private revision. The original stays available. Use a fresh group to check the change. Ask “Stop watching my pilot” to end the watch.

## Use only the accounts you need

For requested outreach to eligible contacts, save SMTP, mailbox credentials, sender name, and postal address under **Your mail account**. Test outgoing mail and enable **Send email**. Add IMAP and **Test incoming mail** for replies. Enter an existing HTTPS booking link for invitations. Every outreach message retains disclosure, opt-out, postal address, suppression, permission checks, and caps; guessed emails stay off. A mail connection does not promise a booked call.

For an existing validated page, save and test your publishing account, enable **Publish pages**, and request deployment. Test its public URL and signup destination before sharing. Email-based signup opens a visitor's mail app, not an automatic signup record.

For another app, save your Composio project and authorization IDs, enable **Connected apps**, and authorize the account on **Connections** before requesting an action. Record results, choose your next question, set an optional monthly spend cap and provider budget, and [protect a backup](backups-security.md).
