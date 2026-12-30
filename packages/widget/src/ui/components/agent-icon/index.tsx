import { create, props as styleProps } from "@stylexjs/stylex";
import { Bot } from "lucide-react";

import { artwork } from "./artwork";

type Brand = keyof typeof artwork;

const harnesses: ReadonlyArray<[Brand, ...Array<string>]> = [
  ["amp", "Amp Code"],
  ["antigravity", "Google Antigravity", "Antigravity CLI"],
  ["claude", "Anthropic Claude"],
  ["claudecode", "Anthropic Claude Code", "Claude Code CLI"],
  ["cline"],
  ["codex", "OpenAI Codex", "Codex CLI", "OpenAI Codex CLI"],
  ["cursor", "Cursor Agent", "Cursor CLI"],
  ["gemini", "Google Gemini"],
  ["geminicli", "Google Gemini CLI"],
  ["githubcopilot", "Copilot", "Copilot CLI", "GitHub Copilot CLI"],
  ["grok", "xAI Grok", "Grok CLI"],
  ["opencode", "OpenCode CLI"],
];

// Match a whole reported name. A version suffix like "OpenCode 2.0" can vary by session.
function agentKey(name: string) {
  return name
    .trim()
    .toLowerCase()
    .replace(/[\s_-]+v?\d+(?:\.\d+)*$/, "")
    .replaceAll(/[\s_-]+/g, "");
}

const brands = new Map<string, Brand>();
for (const [brand, ...aliases] of harnesses) {
  brands.set(brand, brand);
  for (const alias of aliases) {
    brands.set(agentKey(alias), brand);
  }
}

export function AgentIcon({
  name,
  size = 13,
  className = styleProps(styles.inline).className,
}: {
  name?: string;
  size?: number;
  className?: string;
}) {
  const brand = name && brands.get(agentKey(name));
  if (!brand) {
    return <Bot className={className} size={size} aria-hidden="true" />;
  }
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      fillRule="evenodd"
      aria-hidden="true"
      data-marimo-lens-agent-icon={brand}
    >
      {artwork[brand]}
    </svg>
  );
}

export function AgentLabel({ name }: { name: string }) {
  return (
    <span>
      <AgentIcon name={name} />
      {name}
    </span>
  );
}

const styles = create({
  inline: {
    display: "inline-block",
    verticalAlign: "-2px",
    marginRight: 4,
  },
});
