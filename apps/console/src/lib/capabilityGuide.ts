// Update this guide in the same PR whenever a founder-visible capability ships or changes.
/** Editorial help content. Availability follows mounted founder paths, not work orders. */
export const GUIDE_TOPICS = ["All topics", "Start & shape", "Research", "Website", "Customers", "Work & memory", "Account & tools"] as const;
export const GUIDE_STAGES = ["Any stage", "Exploring", "An idea", "A prototype", "A live landing page", "Customers"] as const;
export type GuideTopic = typeof GUIDE_TOPICS[number];
export type GuideStage = typeof GUIDE_STAGES[number];
export type GuideDestination = "new" | "overview" | "idea" | "research" | "site" | "gtm" | "leads" | "experiments"
  | "market-map" | "settings" | "connections" | "coding-tools" | "local-models" | "data" | "builds";
type GuideSettingsLink = { title: string; href: string };
export type GuideCapability = {
  id: string;
  title: string;
  topic: GuideTopic;
  stages: readonly GuideStage[];
  description: string;
  result: string;
  note?: string;
  prompt?: string;
  destination: GuideDestination;
  action: string;
  requires?: readonly string[];
  privateChat?: boolean;
  settingsLink?: GuideSettingsLink;
};

const allStages = GUIDE_STAGES.slice(1);
const REVIEW_REQUIREMENTS = ["routines", "background_work", "content"] as const;
const LOCAL_LIMIT_HELP = "If you reach your Monthly spending limit, open Settings > Keys and connections and adjust it before retrying. If your provider reports a quota limit, open your provider account and check its balance or limit, then retry. Your saved work is kept.";
const SEARCH_SETTINGS = { title: "Your search and page reader", href: "/settings/local#search-title" };
const PUBLISH_SETTINGS = { title: "Your page publishing account", href: "/settings/local#publishing-title" };
const APP_SETTINGS = { title: "Your connected apps", href: "/settings/local#composio-title" };
const LOCAL_PUBLISH_HELP = `Open Settings > Keys and connections > ${PUBLISH_SETTINGS.title} and choose Vercel, Netlify or S3. Save your publishing credentials and destination. Review your private preview, then ask Charlie to publish when you want your page live.`;
const LOCAL_CODING_TOOL_HELP = "Open Settings > Keys and connections > Coding tools. Use your own subscription login for Claude Code, Codex, Cursor or OpenCode. Check the connection, review the detected location and choose Allow Charlie. If your connection is not ready, follow How to sign in under your tool, then check again.";
const LOCAL_BUILD_WATCH = "Watch or stop your build in Build activity. In your desktop app, choose Open result folder to see the files. Nothing is published until you ask.";
const LOCAL_PRIVACY = "Your workspace is stored on your laptop. Supymem sends no telemetry, and automatic updates are off by default. Web search sends your query to the web. The model, coding tool, mail or publishing service you choose receives the data it needs for that request. Use a model on your laptop to keep model requests local.";

const LOCAL_PROMPTS = {
  "clarify": "Start a new venture. Pick one service I can sell in five hours a week. Choose the customer and price.",
  "research": "Research the market for my idea.",
  "customers": "Find customers who fit my venture.",
  "drafts": "Draft outreach emails for my saved contacts. Do not send them.",
  "experiments": "Design an experiment to test whether my audience has this problem.",
  "record-results": "We interviewed five people. Three already pay for a workaround. Record these experiment results.",
  "page": "Build my landing page with my coding tool.",
  "app-build": "Build my product with my coding tool.",
  "publish": "Publish my landing page."
};

export const GUIDE_CAPABILITIES: readonly GuideCapability[] = [
  { id: "clarify", title: "Choose a first offer", topic: "Start & shape", stages: ["Exploring", "An idea"],
    description: "Share your idea or ask Charlie to pick one. Give a limit, like the hours you have each week.",
    result: "Select the suggested offer to review it and name the venture. The first test is a proposal. If Charlie asks questions, answer them or choose to continue with what you shared.",
    prompt: LOCAL_PROMPTS.clarify, destination: "new", action: "Start with an idea" },
  { id: "record-results", title: "Check the plan or change direction", topic: "Start & shape", stages: allStages,
    description: "Open Idea to see what to test next and why. After a change, look under “How the idea changed” for your idea history.",
    result: "Ask “Why did we pivot?” to check status without changing anything. To change direction, give a direct instruction like “Pivot our audience to small law firms because agencies declined.”",
    note: `Record results in chat using your own numbers. For example, “${LOCAL_PROMPTS["record-results"]}”`,
    prompt: "Show our current market plan", destination: "idea", action: "Open Idea" },
  { id: "competitors", title: "Run a private first test", topic: "Research", stages: allStages,
    description: "Set a limit and a test. “Check six sites” stops after six. “Assess six qualified businesses, screen up to twelve” allows more attempts if some don’t fit.",
    result: "Check up to 20 sites and review the quotes behind each match. If the sample is incomplete, missing facts stay unknown. Finding a problem doesn’t prove anyone will pay.",
    note: "Nobody is contacted. For one match, ask “Draft a private question for [business name] using the saved website check.” For a broader comparison, ask “Run a competitor scan for my venture.”",
    prompt: "Run a private test. Check 10 public payroll software websites for a published price. Stop if fewer than 3 qualify.",
    privateChat: true, destination: "overview", action: "Open chat", requires: ["research", "run_for_me_experiments"] },
  { id: "application", title: "Draft YC application answers", topic: "Work & memory", stages: allStages,
    description: "Use your confirmed idea for practice questions. For your own application, add the questions below the request, one per line.",
    result: "Charlie flags missing answers for your input. Nothing is submitted. Review the facts before using a draft.",
    note: "Fill a form starts with an offline copy. Your vision model receives your facts, labels and a screenshot of the blank draft. On the original site, sign in yourself, choose the questions and approve each answer before typing. Sites may autosave. On Mac, save checked answers in TextEdit before closing Chrome.",
    prompt: "Draft YC application answers.", privateChat: true, destination: "overview", action: "Open chat" },
  { id: "pilot", title: "Decide what to do with a pilot result", topic: "Research", stages: allStages,
    description: "Run a founder review in a private chat. Choose Add pilot result, then give Charlie the numbers, your target and what changed.",
    result: "Charlie uses the previous review in this chat to recommend whether to continue, revise or stop. Mark simulations clearly. Only verified payment receipts establish revenue.",
    prompt: "Run a founder review now.", destination: "overview", action: "Open chat", privateChat: true, requires: REVIEW_REQUIREMENTS },
  { id: "watch-pilot", title: "Watch a customer pilot", topic: "Research", stages: allStages,
    description: "Give Charlie a target and a time limit. Check the proposed rules, then choose Start watching. Enter a trial in chat or add a CSV or JSON file to the pilot folder.",
    result: "Each trial stands on its own. If a check fails, Charlie holds the release. You can allow a private revision within a daily model limit. A new version needs fresh customer evidence.",
    note: "Keep Supymem open and your computer awake. Ask “Show my pilot status” or “Stop watching my pilot”.",
    prompt: "Watch my pilot for a week. At least four of five people must finish setup unaided. Nobody should use the wrong endpoint.",
    destination: "overview", action: "Open chat", privateChat: true, requires: ["background_work"] },
  { id: "routines", title: "Schedule a morning review", topic: "Work & memory", stages: allStages,
    description: "Keep Supymem open and your computer awake. Charlie can check saved evidence and draft the next step in a private chat.",
    result: "Say “Pause my founder review” or “Resume my founder review”. Change quiet hours in Company controls. Reviews use your model budget.",
    prompt: "Every morning run a founder review.", destination: "overview", action: "Open chat", privateChat: true, requires: REVIEW_REQUIREMENTS },
  { id: "model-build", title: "Build a small app with your model", topic: "Website", stages: allStages,
    description: "In Builds, choose Build with my model and describe one task. No coding subscription is required. Choose Open app for a single-user preview that saves records on your computer.",
    result: "Review the example check. In private chat, try “Test my latest app with four seats at $25 each. Expected: $100”. Revise saves a new copy. Use Back up data and Import data to move records between versions.",
    note: "Download app and source includes a private server and a guide to hosting on your own account. Publishing and shared accounts are separate work.",
    prompt: "Use my model to build an app that calculates monthly cost from seats and price per seat. Save every quote.",
    privateChat: true,
    destination: "builds", action: "Open Builds" },
  { id: "calculation", title: "Run a calculation on Mac", topic: "Work & memory", stages: allStages,
    description: "Describe the calculation. Put sample rows below Input and add an expected result if you know one. Charlie writes a script, tests it and runs it offline.",
    result: "See the result in chat and the reusable tool in Builds. In this chat, say “Run my script again” with new input to use the same code without another model call.",
    note: "Your model writes the code from the instructions. Chat history may be sent to your model later. For private records, use the saved app directly.",
    prompt: "Calculate net revenue in cents from a single row of sales cents,refund cents. Return only the integer.\nInput:\n3451,823\nExpected: 2628",
    privateChat: true, destination: "overview", action: "Open chat" },
  { id: "documents", title: "Turn a reply into a Mac document", topic: "Work & memory", stages: allStages,
    description: "On macOS, choose Use on Mac under a longer saved answer or a CSV table. Ask for a spreadsheet in Numbers, a brief in Pages or notes in TextEdit.",
    result: "Look in Desktop drafts. Revise a copy starts from the last generated version in chat and preserves the original. Edits in the native app stay private. Allow Automation in Mac settings for readback.",
    destination: "overview", action: "Open chat" },
  { id: "research", title: "Research your idea", topic: "Research", stages: allStages,
    description: "Built-in keyless web search and page reading are on by default. If search is limited, select OpenAI with your existing connection or add a Tavily or Exa key in Settings > Keys and connections > Your search and page reader.",
    result: "Review sources and what they suggest about demand and alternatives. Missing evidence does not mean your idea failed.", prompt: LOCAL_PROMPTS.research,
    destination: "research", action: "Open Research", requires: ["research"], settingsLink: SEARCH_SETTINGS },
  { id: "customers", title: "Find potential customers", topic: "Customers", stages: allStages,
    description: "Use your chosen search service to find companies and public contact pages that fit your audience. You do not need a mail account to look.",
    result: "Review the sources and use public contact details when available. Charlie does not guess email addresses or contact anyone during the search.",
    prompt: LOCAL_PROMPTS.customers, destination: "gtm", action: "Open Customers", requires: ["find_customers"] },
  { id: "drafts", title: "Draft, review and send outreach", topic: "Customers", stages: allStages,
    description: "Prepare drafts without sending. Each outreach email keeps source disclosure, an opt-out and your postal address. Suppression checks and send caps still apply.",
    result: "To check SMTP, import your saved mailbox address in Customers, draft an email to that address, and approve only that draft. Under Review sending, choose Send a test to yourself. Nothing is sent to leads until you approve and send the reviewed drafts.",
    note: "Save your SMTP connection, sender name and postal address in Settings > Keys and connections > Your mail account. To send reviewed outreach, turn on Send email in Settings > Capabilities.",
    prompt: LOCAL_PROMPTS.drafts, destination: "gtm", action: "Open Customers", settingsLink: { title: "Your mail account", href: "/settings/local#smtp-title" } },
  { id: "experiments", title: "Design a small experiment", topic: "Research", stages: allStages,
    description: "Name what you want to learn. Charlie helps you design a small test and decide what result would change your mind.",
    result: "Run the test you choose. Record what actually happened, then open Experiments to review your evidence and decide what to do next.",
    prompt: LOCAL_PROMPTS.experiments, destination: "experiments", action: "Open Experiments" },
  { id: "page", title: "Build a landing page with your tool", topic: "Website", stages: allStages,
    description: "Your own connected coding tool builds your page. Charlie writes the brief from your saved idea, audience and offer, starts your tool when you ask and checks the result.",
    result: `${LOCAL_BUILD_WATCH} Charlie asks your tool for one fix round if needed. In Website, review your private preview and export the ZIP.`,
    note: `Without a connected tool, Charlie offers the connection steps instead. ${LOCAL_CODING_TOOL_HELP}`,
    prompt: LOCAL_PROMPTS.page, destination: "site", action: "Open Website", requires: ["landing_pages"] },
  { id: "app-build", title: "Build with a connected coding tool", topic: "Work & memory", stages: allStages,
    description: "Charlie helps you choose what to build on your laptop, writes the brief, starts it when you ask and shows which checks ran. Try the files yourself if the tool only checked the code.",
    result: `${LOCAL_BUILD_WATCH} For existing code, ask “Open my project folder” in private chat. Copy in the files without credentials. Try “Use Codex to fix reports/revenue.sql so refunds reduce revenue.”`,
    note: `Without a connected tool, Charlie offers the connection steps instead. ${LOCAL_CODING_TOOL_HELP}`,
    prompt: LOCAL_PROMPTS["app-build"], destination: "builds", action: "Open Builds" },
  { id: "coding-tools", title: "Connect your coding tool", topic: "Account & tools", stages: allStages,
    description: LOCAL_CODING_TOOL_HELP, result: "Connecting a tool does not start a build. Return to your venture and ask for what you want to build.", destination: "coding-tools", action: "Open Coding tools" },
  { id: "publish", title: "Publish when you are ready", topic: "Website", stages: allStages,
    description: LOCAL_PUBLISH_HELP, result: "Your preview stays private until you set up publishing and ask to go live. Check the status in Website before retrying an uncertain deployment.",
    prompt: LOCAL_PROMPTS.publish, destination: "site", action: "Open Website", requires: ["publish_pages"], settingsLink: PUBLISH_SETTINGS },
  { id: "local-models", title: "Use a model on your laptop", topic: "Account & tools", stages: allStages,
    description: "Start Ollama, LM Studio or another OpenAI-compatible server on your laptop. In Settings > Keys and connections > Your AI provider, choose the service and enter its URL and the exact installed model ID.",
    result: "Save your settings, then choose Test connection. You can leave the API key blank for a local server that does not require one.", destination: "local-models", action: "Open Your AI provider" },
  { id: "export-support", title: "Back up, export or restore your work", topic: "Account & tools", stages: allStages,
    description: "Open Settings > Keys and connections > Your data and recovery to export your data, create a backup or restore a backup.",
    result: "An export excludes saved keys. Full backups include encrypted settings, not your recovery key. Importing a ZIP replaces your workspace and does not merge it. Your current data is backed up first.",
    note: "Keep your archives private. To recover saved connections from a backup, use your original system keychain or matching private recovery key file. Otherwise, reconnect your accounts in Keys and connections.",
    destination: "data", action: "Open Your data and recovery" },
  { id: "privacy", title: "Know what stays private", topic: "Account & tools", stages: allStages,
    description: LOCAL_PRIVACY, result: "Review the connections you use in Settings > Keys and connections. Save keys there, never in chat.", destination: "settings", action: "Open Keys and connections" },
  { id: "account", title: "Control your spending", topic: "Account & tools", stages: allStages,
    description: "Your app uses your own provider accounts.", result: LOCAL_LIMIT_HELP, destination: "settings", action: "Open Keys and connections" },
  { id: "connections", title: "Connect your other apps", topic: "Account & tools", stages: allStages,
    description: `Save your Composio key and app configuration in Settings > Keys and connections > ${APP_SETTINGS.title}.`,
    result: "Open Connections to connect the apps you choose.", destination: "connections", action: "Open Connections", requires: ["connected_apps"], settingsLink: APP_SETTINGS },
  { id: "idea-board", title: "Pressure-test your idea", topic: "Start & shape", stages: ["An idea", "A prototype", "Customers"],
    description: "Ask three AI reviewers to challenge your offer and compare where they disagree.",
    result: "Review the risks and questions. You can turn suggested conditions into optional tasks.",
    note: "Your requested review starts directly. AI opinion is not evidence and never changes your research verdict.",
    prompt: "Pressure-test my idea", destination: "overview", action: "Open chat" },
  { id: "competitor-grid", title: "Compare competitors", topic: "Research", stages: ["An idea", "A prototype", "A live landing page", "Customers"],
    description: "Compare prices, ratings and recurring complaints in your saved research.",
    result: "Themes under three distinct reviews are thin. If the sources show no consistent opening, Charlie reports “no clear gap found”.",
    note: "Missing prices stay unknown. A complaint alone cannot tell you what people will pay.",
    prompt: "Show my competitor grid", destination: "overview", action: "Open chat", requires: ["research"] },
  { id: "price-band", title: "Choose prices to test", topic: "Start & shape", stages: allStages,
    description: "Paste four price answers per person from real interviews or survey replies. Use one currency and billing period.",
    result: "See the acceptable price range and how many responses counted.",
    note: "You need at least 5 valid answers. Stated preferences alone cannot establish sales.",
    prompt: "Work out my price range", destination: "overview", action: "Open chat" },
  { id: "unit-economics", title: "Calculate when you break even", topic: "Start & shape", stages: allStages,
    description: "Share your prices, costs, customer growth and cancellations. Starting cash is optional.",
    result: "Compare what each customer contributes, when you recover acquisition costs and how much cash you need.",
    note: "Charlie asks for missing inputs, one at a time. The calculation starts with zero customers.",
    prompt: "Do the numbers for my venture", destination: "overview", action: "Open chat" },
  { id: "leads", title: "Review saved leads", topic: "Customers", stages: allStages,
    description: "Search contacts you saved or imported. Filter by source or status.",
    result: "Open a lead to check its source, contact details and draft. Viewing a lead sends nothing.",
    destination: "leads", action: "Open Leads" },
  { id: "market-beliefs", title: "Test your assumptions", topic: "Research", stages: allStages, destination: "market-map",
    description: "Choose an assumption about your audience, price or message to test.",
    result: "Review the proposed tests and their limits before deciding which to run. Check the Market map for results.",
    prompt: "Show my market beliefs and prepare a seven-day test plan.", action: "Open Market map" },
];

export const GUIDE_FAQS: readonly { question: string; answer: string; settingsLink?: GuideSettingsLink }[] = [
  { question: "Do I need a search key?", answer: `No. Use the built-in keyless search and page reader. To use Tavily or Exa instead, add your own key in Settings > Keys and connections > ${SEARCH_SETTINGS.title}.`, settingsLink: SEARCH_SETTINGS },
  { question: "Does anything send automatically when I ask for drafts?", answer: "No. Review the exact recipients and drafts in Customers, then choose what to send. Research and experiment design do not contact anyone." },
  { question: "How do I publish my page?", answer: LOCAL_PUBLISH_HELP, settingsLink: PUBLISH_SETTINGS },
  { question: "Is my data shared?", answer: LOCAL_PRIVACY },
  { question: "What happens when you reach your usage limit?", answer: LOCAL_LIMIT_HELP },
];

export function guidePromptById(id: string | null): string | undefined {
  return id === "clarify" || id === "model-build" ? GUIDE_CAPABILITIES.find(card => card.id === id)?.prompt : undefined;
}

export function guideBlockedMessage(card: GuideCapability, capabilities: readonly { name: string; state: string; next_step: string }[]): string | undefined {
  for (const name of card.requires || []) {
    const item = capabilities.find(value => value.name === name);
    if (!item || item.state !== "ready") return item?.next_step.trim()
      || "Your feature status could not be loaded. Open Settings > Capabilities and choose Try again, then return here to request your work.";
  }
  return undefined;
}

export function filterGuideCapabilities(query: string, topic: GuideTopic, stage: GuideStage): readonly GuideCapability[] {
  const terms = query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  return GUIDE_CAPABILITIES.filter(card =>
    (topic === "All topics" || card.topic === topic) &&
    (stage === "Any stage" || card.stages.includes(stage)) &&
    terms.every(term => [card.title, card.topic, card.description, card.result, card.note, card.prompt].join(" ").toLocaleLowerCase().includes(term)));
}

export function guideDestinationHref(destination: GuideDestination, ventureId?: string): string {
  if (destination === "coding-tools") return "/settings/local#coding-tools";
  if (destination === "local-models") return "/settings/local#providers-title";
  if (destination === "data") return "/settings/local#your-data-title";
  if (destination === "settings") return "/settings/local";
  if (destination === "new") return "/new?guide_prompt=clarify";
  if (destination === "connections" || destination === "gtm")
    return ventureId ? "/" + destination + "?venture=" + encodeURIComponent(ventureId) : "/" + destination;
  if (!ventureId) return "/";
  const base = "/v/" + encodeURIComponent(ventureId);
  if (destination === "idea") return base + "/idea/current";
  return destination === "overview" ? base : base + "/" + destination;
}
