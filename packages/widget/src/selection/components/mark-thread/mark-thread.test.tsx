import { expect, test } from "vite-plus/test";

import { MarkAuthor } from "@/selection/components/mark-thread";
import { render } from "@/testing/render";

test.each([
  ["Codex", "codex"],
  ["openai-codex-cli", "codex"],
  ["Claude", "claude"],
  ["Claude Code", "claudecode"],
  [" CLAUDE_CODE v2.1.9 ", "claudecode"],
  ["opencode", "opencode"],
  ["OpenCode 2.0", "opencode"],
  ["Antigravity", "antigravity"],
  ["Google Antigravity", "antigravity"],
  ["Grok", "grok"],
  ["Gemini CLI", "geminicli"],
  ["GitHub Copilot", "githubcopilot"],
])("shows a decorative icon beside the reported agent name %s", (name, brand) => {
  const { container } = render(<MarkAuthor author={{ kind: "agent", name, color: "cyan" }} />);
  const icon = container.querySelector("svg");
  expect(icon?.getAttribute("data-marimo-lens-agent-icon")).toBe(brand);
  expect(icon?.getAttribute("aria-hidden")).toBe("true");
  expect(container.textContent).toBe(name);
});

test("uses a neutral icon for an unrecognized agent and leaves person names alone", () => {
  const { container, rerender } = render(
    <MarkAuthor author={{ kind: "agent", name: "Claude reviewer", color: "cyan" }} />,
  );
  expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  expect(container.querySelector("[data-marimo-lens-agent-icon]")).toBeNull();
  rerender(<MarkAuthor author={{ kind: "person", name: "Claude", color: "blue" }} />);
  expect(container.querySelector("svg")).toBeNull();
  expect(container.textContent).toBe("Claude");
});
