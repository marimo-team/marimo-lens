import { createCodex } from "@ai-sdk/harness-codex";
import { createPi } from "@ai-sdk/harness-pi";
import { createHarnessSandboxTemplate, HarnessAgent } from "@ai-sdk/harness/agent";
import { createInterface } from "node:readline";
import { z } from "zod";

import { localSandbox } from "./sandbox.ts";

// Runs one agent, a harness running a model, for one conversation. Each line of
// stdin is JSON and gets one line of JSON back on stdout: first a `Task`, answered
// with `{}` once the harness is ready, then what the person says, answered with
// the agent's turn. A line that fails is answered with its `error`.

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
const Task = Place.extend({ model: Model, api: Api });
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
    input: ["text" as const, "image" as const],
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

/** What an agent asks through its question tool, which waits for the person's answer. */
const Questions = z.object({ questions: z.array(z.object({ id: z.string() })) });

async function converse(task: Task) {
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
  let waiting: Array<Call> = [];

  return async (message: string) => {
    const answers = waiting.map((call) => answerTo(call, message));
    const { steps, totalUsage } = await agent.generate(
      answers.length > 0
        ? { session, messages: [{ role: "tool", content: answers }] }
        : { session, prompt: message },
    );
    const taken = steps.map(({ text, toolCalls, content }) => ({
      text,
      calls: toolCalls.map(({ toolCallId, toolName, input }): Call => {
        const end = content.find(
          (part) =>
            (part.type === "tool-result" || part.type === "tool-error") &&
            part.toolCallId === toolCallId,
        );
        const waits = end === undefined && Questions.safeParse(input).success;
        const call = { toolCallId, toolName, input, waits };
        return end?.type === "tool-error"
          ? { ...call, output: String(end.error) }
          : { ...call, output: end?.type === "tool-result" ? end.output : undefined };
      }),
    }));
    waiting = taken.flatMap(({ calls }) => calls.filter(({ waits }) => waits));
    return {
      text: taken.flatMap(said).join("\n\n"),
      tokens: totalUsage.inputTokens ?? 0,
      steps: taken,
    };
  };
}

type Call = {
  toolCallId: string;
  toolName: string;
  input: unknown;
  output: unknown;
  /** Whether the agent asked a question with it and waits for the person. */
  waits: boolean;
};

function answerTo({ toolCallId, toolName, input }: Call, message: string) {
  const answers = Object.fromEntries(
    Questions.parse(input).questions.map(({ id }) => [id, { optionIds: [], freeform: message }]),
  );
  return {
    type: "tool-result" as const,
    toolCallId,
    toolName,
    output: { type: "json" as const, value: { action: "answered", answers } },
  };
}

/** What the person reads: the agent's words, and any question it still waits on. */
function said({ text, calls }: { text: string; calls: Array<Call> }) {
  const questions = calls.filter(({ waits }) => waits);
  return [text, ...questions.map(({ input }) => JSON.stringify(input))].filter(Boolean);
}

async function install(place: z.infer<typeof Place>) {
  const template = await createHarnessSandboxTemplate({ harnesses: [harnesses[place.harness]()] });
  await template?.prepare({ session: localSandbox(place) });
}

let say: Awaited<ReturnType<typeof converse>> | undefined;

async function answer(line: unknown) {
  if (say) {
    return await say(z.string().parse(line));
  }
  // Without a model, the harness installs itself and nothing runs.
  const place = Place.loose().parse(line);
  if ("model" in place) {
    say = await converse(Task.parse(line));
  } else {
    await install(place);
  }
  return {};
}

for await (const line of createInterface({ input: process.stdin })) {
  const reply = await answer(JSON.parse(line)).catch((error: unknown) => ({
    error: String(error),
  }));
  process.stdout.write(`${JSON.stringify(reply)}\n`);
}
