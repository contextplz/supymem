import type { DetectedLocalTool } from "./localToolGuidance.ts";

export const CODING_AGENTS = [
  { name: "claude", label: "Claude Code", plan: "Claude", login: "claude auth login", guide: "https://code.claude.com/docs/en/setup" },
  { name: "codex", label: "Codex", plan: "ChatGPT", login: "codex login", guide: "https://developers.openai.com/codex/cli/" },
  { name: "cursor", label: "Cursor", plan: "Cursor", login: "cursor-agent login", guide: "https://formulae.brew.sh/cask/cursor-cli" },
  { name: "opencode", label: "OpenCode", login: "opencode auth login", guide: "https://opencode.ai/docs/" },
] as const;

export const CODING_AGENT_USES = "build a small tool for your experiment, fix your landing page, or write a data scraper";
export const OPEN_MAC_APP = "Open or update your Supymem desktop app, then open Settings > Keys and connections > Coding tools and re-detect.";

export function codingSignIn(provider: string): string {
  const tool = CODING_AGENTS.find(agent => agent.name === provider);
  if (!tool) return "Sign in to your coding tool.";
  const command = `Run ${tool.login} in Terminal`;
  switch (tool.name) {
    case "claude": return `Use Claude Code 2.1.284 or newer. ${command} and choose your Claude subscription login.`;
    case "codex": return `Use Codex CLI 0.138.0 or newer. ${command} and sign in with ChatGPT.`;
    case "cursor": return `Update Cursor and sign in with ${tool.login} in Terminal.`;
    case "opencode": return `Use OpenCode 2.2.5 or newer in the 2.x series. ${command} and choose a browser login for OpenAI, Anthropic or GitHub Copilot.`;
  }
}

export type CodingAgentState = "Not installed" | "Installed" | "Signed in" | "Ready" | "Builds unavailable";

export function codingAgentState(tool: DetectedLocalTool): CodingAgentState {
  if (!tool.installed) return "Not installed";
  if (tool.candidate || tool.unsafe_location || tool.build_blocked_message) return "Builds unavailable";
  if (tool.name === "cursor" && tool.coding_available !== true) return "Builds unavailable";
  if (CODING_AGENTS.some(agent => agent.name === tool.name) && tool.cli_path && tool.signed_in === true && tool.coding_available === true) return "Ready";
  if (tool.signed_in === true) return "Signed in";
  return "Installed";
}

/** Tools from list_local_tools, or null when this Mac app does not report sign-in status (web, older Macs). */
export function macReportedTools(value: unknown): Record<string, DetectedLocalTool> | null {
  if (!Array.isArray(value)) return null;
  const found: Record<string, DetectedLocalTool> = {};
  for (const agent of CODING_AGENTS) {
    const tool = value.find(item => item && typeof item === "object" && item.name === agent.name);
    if (!tool && agent.name === "opencode") {
      found[agent.name] = { name: agent.name, label: agent.label, kind: "ide", installed: false,
        connected: false, signed_in: null, coding_available: false, cli_path: null };
      continue;
    }
    if (!tool || typeof tool.installed !== "boolean" || !("signed_in" in tool) ||
      (tool.signed_in !== null && typeof tool.signed_in !== "boolean") || typeof tool.coding_available !== "boolean") return null;
    found[agent.name] = { ...tool, label: agent.label };
  }
  return found;
}
