import { createCodex } from "@ai-sdk/harness-codex";
import { createPi } from "@ai-sdk/harness-pi";
import { createHarnessSandboxTemplate, HarnessAgent } from "@ai-sdk/harness/agent";
import { json } from "node:stream/consumers";
import { z } from "zod";

import { localSandbox } from "./sandbox.ts";

// Runs one agent, a harness running a model, on one prompt: a `Task` as JSON on
// stdin, and as JSON on stdout its reply, or the `error` that stopped it.

/** Text that `$NAME` or `${NAME:-default}` reads from the environment, so no caller holds it. */
const Variable = z.string().transform((text) => {
  const [, plain, name = plain, fallback] = /^\$(?:(\w+)|\{(\w+):-(.*)\})$/.exec(text) ?? [];
  if (name === undefined) {
    return text;
  }
  const value = process.env[name] || fallback;
  if (!value) {
    throw new Error(`${name} is not set.`);
  }
  return value;
});

const Model = z.object({
  id: z.string(),
  provider: z.object({ name: z.string(), url: Variable, key: Variable }),
  reasoning_effort: z.boolean(),
});
const Api = z.enum(["anthropic-messages", "openai-completions", "openai-responses"]);
const Place = z.object({
  harness: z.enum(["codex", "pi"]),
  /** The agent's working directory, whose `AGENTS.md` and skills it reads. */
  folder: z.string(),
  /** The whole environment of the agent's commands. */
  env: z.record(z.string(), z.string()),
});
const Task = Place.extend({ model: Model, api: Api, prompt: z.string() });
type Task = z.infer<typeof Task>;

const harnesses = {
  codex: () => createCodex(),
  pi: (task?: Task) => createPi(task && { providers: piProviders(task) }),
};

/** What Pi needs to be told of a model, which is nothing for the providers it knows. */
function piProviders({ api, model: { id, provider, reasoning_effort } }: Task) {
  if (["anthropic", "openai"].includes(provider.name)) {
    return {};
  }
  const model = {
    id,
    name: id,
    reasoning: true,
    compat: { supportsReasoningEffort: reasoning_effort },
    input: ["text" as const],
    contextWindow: 128_000,
    maxTokens: 16_000,
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
  };
  return {
    [provider.name]: { baseUrl: provider.url, apiKey: provider.key, api, models: [model] },
  };
}

/** The variables a harness reads its access from, which follow the API it speaks. */
function access({ api, model: { provider } }: Task) {
  return api === "anthropic-messages"
    ? { ANTHROPIC_API_KEY: provider.key, ANTHROPIC_BASE_URL: provider.url }
    : { OPENAI_API_KEY: provider.key, OPENAI_BASE_URL: provider.url };
}

async function run(task: Task) {
  const sandbox = localSandbox(task);
  const { id, provider } = task.model;
  const agent = new HarnessAgent({
    harness: harnesses[task.harness](task),
    model: task.harness === "pi" ? `${provider.name}/${id}` : id,
    auth: { env: access(task) },
    getSandboxSession: async () => sandbox,
    sandboxConfig: {
      workDir: ".",
      trustPolicy: { workDirAgentInstructions: true, workDirAgentSkills: true },
    },
  });
  const session = await agent.createSession({ sandboxId: sandbox.id });
  const result = await agent.generate({ session, prompt: task.prompt });
  const steps = result.steps.map(({ text, toolCalls, toolResults }) => ({
    text,
    calls: toolCalls.map(({ toolCallId, toolName, input }) => ({
      toolName,
      input,
      output: toolResults.find((done) => done.toolCallId === toolCallId)?.output,
    })),
  }));
  return {
    text: steps.flatMap(said).join("\n\n"),
    tokens: result.totalUsage.inputTokens ?? 0,
    steps,
  };
}

/** What the person reads: the agent's words, and any question it still waits on. */
function said({
  text,
  calls,
}: {
  text: string;
  calls: Array<{ input: unknown; output: unknown }>;
}) {
  const questions = calls.filter(({ output }) => output === undefined);
  return [text, ...questions.map(({ input }) => JSON.stringify(input))].filter(Boolean);
}

async function install(place: z.infer<typeof Place>) {
  const template = await createHarnessSandboxTemplate({ harnesses: [harnesses[place.harness]()] });
  await template?.prepare({ session: localSandbox(place) });
  return {};
}

try {
  const given = await json(process.stdin);
  // Without a prompt, the harness installs itself and nothing runs.
  const place = Place.loose().parse(given);
  const done = "prompt" in place ? await run(Task.parse(given)) : await install(place);
  process.stdout.write(JSON.stringify(done));
} catch (error) {
  process.stdout.write(JSON.stringify({ error: String(error) }));
}
