import { codingSignIn } from "./codingAgents.ts";

export type DetectedLocalTool = {
  name: string;
  label: string;
  kind: string;
  installed: boolean;
  connected: boolean;
  signed_in?: boolean | null;
  coding_available?: boolean;
  candidate?: string;
  candidate_path?: string;
  unsafe_location?: boolean;
  unsafe_location_message?: string;
  build_blocked_message?: string;
  app_path?: string | null;
  cli_path?: string | null;
};

export function localToolStatus(tool: DetectedLocalTool, opened = false): string {
  if (!tool.installed) return "Not found on this Mac";
  if (!tool.cli_path) {
    return `${tool.label} app found; coding CLI not found. Reviewed coding tasks need the CLI.`;
  }
  const location = tool.name === "codex" && /ChatGPT\.app/i.test(tool.cli_path)
    ? "Codex CLI found inside ChatGPT"
    : `${tool.label} CLI found`;
  if (tool.signed_in === true && !localToolCanStartBuilder(tool)) return `${location}; signed in; build connection not verified`;
  if (tool.signed_in === false) return `${location}; sign-in not confirmed`;
  if (tool.signed_in === true) return `${location}; signed in${tool.coding_available ? "; subscription login verified" : "; subscription login not verified"}`;
  return `${location}; ${opened ? "app opened; " : ""}CLI sign-in unverified`;
}

export function localToolNextStep(tool: DetectedLocalTool): string {
  if (!tool.installed) return `Install ${tool.label}, then re-detect. Open Settings > Keys and connections > Coding tools to connect it.`;
  if (!tool.cli_path) {
    return `Install the ${tool.label} CLI and sign in there. Signing in to the app alone does not enable Supymem coding tasks. Then open Settings > Keys and connections > Coding tools and re-detect.`;
  }
  const settings = "Settings > Keys and connections > Coding tools";
  if (tool.signed_in && tool.coding_available) {
    return `In ${settings}, allow Charlie to use ${tool.label}. Then ask Charlie to build your app. Your request starts a local build and nothing is deployed.`;
  }
  return `${codingSignIn(tool.name)} Then choose Check connection under ${settings}.`;
}

export function localToolCanStartBuilder(tool: DetectedLocalTool | undefined): boolean {
  if (!tool?.installed) return false;
  return Boolean(tool.cli_path) && (["claude", "codex"].includes(tool.name)
    || ["cursor", "opencode"].includes(tool.name) && tool.signed_in === true && tool.coding_available === true);
}
