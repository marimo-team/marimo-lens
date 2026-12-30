import type { Agents, Delivery } from "@marimo-lens/protocol";

import { formatMoment } from "@/ui/relative-time";

export function canPair(agents: Agents): boolean {
  return agents.agents.length === 0 && agents.pair !== null;
}

type Agent = Agents["agents"][number];

/** What the dock asks the analyst to tell their agent where Lens cannot message it. */
export const ASK_AGENT = "Ask your agent to “address my Lens selection.”";

/**
 * What the dock says about the connected agents: "Claude Code connected",
 * "2 agents connected", or "No agent connected". Null outside a live editor
 * notebook, where Lens cannot message agents.
 */
export function agentsLabel(agents: Agents): string | null {
  if (!agents.messaging) {
    return null;
  }
  const [only] = agents.agents;
  if (agents.agents.length === 0 || only === undefined) {
    return "No agent connected";
  }
  if (agents.agents.length === 1) {
    return `${agentName(only, agents.agents)} connected`;
  }
  return `${agents.agents.length} agents connected`;
}

/** An agent's name, with its ID when another connected agent has the same name. */
export function agentName(agent: Agent, agents: ReadonlyArray<Agent>): string {
  const shared = agents.some((other) => other.id !== agent.id && other.name === agent.name);
  return shared ? `${agent.name} (${agent.id})` : agent.name;
}

export type SentStatus = { kind: "error" | "sent" | "waiting"; text: string };

/**
 * Where the request the analyst just sent is, in one line: with an agent, on
 * its way to one, or waiting for one.
 */
export function sentStatus(
  label: string,
  agents: Agents,
  delivery: Delivery | undefined,
): SentStatus {
  if (delivery?.state === "sent") {
    return { kind: "sent", text: `${label} sent to ${delivery.agent ?? "the agent"}.` };
  }
  if (delivery?.state === "failed") {
    const agent = delivery.agent ?? "the agent";
    return { kind: "error", text: `${label} could not reach ${agent}. It waits for an agent.` };
  }
  if (!agents.messaging) {
    return { kind: "waiting", text: `${label} saved. ${ASK_AGENT}` };
  }
  const recipient = agents.agents.find((agent) => agent.id === agents.recipient);
  if (recipient) {
    return { kind: "waiting", text: `Sending ${label} to ${agentName(recipient, agents.agents)}.` };
  }
  return {
    kind: "waiting",
    text:
      agents.agents.length === 0
        ? `${label} waits for an agent.`
        : `${label} waits. Pick its agent in Requests.`,
  };
}

/** The last line of a committed request's tooltip: where it went, or that it waits. */
export function deliveryText(delivery: Delivery, now: number): string {
  const when = delivery.at === undefined ? "" : ` ${formatMoment(delivery.at, now)}`;
  const agent = delivery.agent ?? "the agent";
  if (delivery.state === "sent") {
    return `Sent to ${agent}${when}`;
  }
  if (delivery.state === "failed") {
    return `Could not send to ${agent}${when}: ${delivery.error ?? "the send failed"}. Waits for an agent`;
  }
  return "Waits for an agent";
}

/** A committed request's delivery, as its row's accessible name ends with it. */
export function deliveryLabel(delivery: Delivery): string {
  const agent = delivery.agent ?? "the agent";
  if (delivery.state === "sent") {
    return `sent to ${agent}`;
  }
  if (delivery.state === "failed") {
    return `could not send to ${agent}, waits for an agent`;
  }
  return "waits for an agent";
}
