import type { CheckResult } from "tla";

import { readFile } from "node:fs/promises";
import { check, formatValue, parseConfig } from "tla";
import { expect } from "vite-plus/test";

type Model = { source: string; config: string };

export async function readModel(name: string, directory: string): Promise<Model> {
  const [source, config] = await Promise.all(
    ["tla", "cfg"].map((suffix) => readFile(new URL(`./${name}.${suffix}`, directory), "utf8")),
  );
  return { source, config };
}

/** The first word of a TLC action label, such as `Busy line 35, col 9 to ...`. */
const actionName = (label: string) => label.split(" ", 1)[0];

/** The status, broken property, counterexample, and its last state. */
function describe({ status, violation, failure, distinctStates, depth }: CheckResult) {
  const lines = [`${status} after ${distinctStates} distinct states, depth ${depth}`];
  if (violation) {
    lines.push(`violates ${(violation.properties ?? [violation.name]).join(", ")}`);
  }
  if (failure) {
    lines.push(failure.message);
  }
  const trace = violation?.trace ?? failure?.trace ?? [];
  const last = trace.at(-1);
  if (last) {
    const steps = trace.map((step, index) => `${index + 1} ${step.action ?? "Init"}`).join(", ");
    const { loopStart, loopLabel } = violation ?? {};
    const loop =
      loopStart === undefined
        ? ""
        : loopLabel
          ? `, then ${actionName(loopLabel)} returns to step ${loopStart + 1}`
          : `, then stays at step ${loopStart + 1}`;
    const state = Object.entries(last.state)
      .map(([name, value]) => `${name} = ${formatValue(value)}`)
      .join(", ");
    lines.push(`trace: ${steps}${loop}`, `state ${trace.length}: ${state}`);
  }
  return lines.join("\n");
}

/** Compare a check's outcome with `expected`, and report the check and `advice` when they differ. */
function expectOutcome<Outcome>(
  result: CheckResult,
  outcome: Outcome,
  expected: Outcome,
  advice: ReadonlyArray<string> = [],
) {
  try {
    expect(outcome).toEqual(expected);
  } catch (error) {
    if (error instanceof Error) {
      error.message = [error.message, describe(result), ...advice].join("\n");
    }
    throw error;
  }
}

/**
 * The checker explores every reachable state, finds no violation, and takes
 * every action of the next-state relation at least once. List in `disabled`
 * the actions this configuration keeps off, such as a step that only a
 * disabled guard enables. Each listed action must stay unused.
 */
export async function expectComplete(
  model: Model,
  { disabled = [] }: { disabled?: ReadonlyArray<string> } = {},
) {
  // Counting each action's runs slows a check many times over, so the temporal
  // properties run in a check of their own.
  const [counted, result] = await Promise.all([
    check({
      source: model.source,
      config: { ...parseConfig(model.config), properties: [] },
      coverage: 1,
    }),
    check(model),
  ]);
  const actions = counted.coverage?.relations.filter(({ kind }) => kind === "next") ?? [];
  expect(actions, "the checker reports coverage for each action").not.toEqual([]);
  const unused = actions.filter(({ generated }) => generated === 0).map(({ label }) => label);
  const neverRuns = unused.filter((label) => !disabled.includes(actionName(label)));
  const disabledButRuns = disabled.filter(
    (name) => !unused.some((label) => actionName(label) === name),
  );
  const { status, queuedStates, failure, violation } = result;
  expectOutcome(
    result,
    {
      status,
      queuedStates,
      failure: failure?.message,
      violation: violation?.name,
      neverRuns,
      disabledButRuns,
    },
    {
      status: "success",
      queuedStates: 0,
      failure: undefined,
      violation: undefined,
      neverRuns: [],
      disabledButRuns: [],
    },
    [
      ...neverRuns.map(
        (label) => `${label} never runs: fix its guard or bounds, or list it in disabled`,
      ),
      ...disabledButRuns.map((name) => `${name} runs: remove it from disabled`),
    ],
  );
}

/** Some reachable state satisfies `scenario`, shown by violating its negation. */
export async function expectReachable({ source, config }: Model, scenario: string) {
  const result = await check({
    source: source.replace(/^=+$/m, `Witness == ~(${scenario})\n$&`),
    config: `${config}\nINVARIANT Witness\n`,
  });
  expectOutcome(
    result,
    { scenario, failure: result.failure?.message, violation: result.violation?.name },
    { scenario, failure: undefined, violation: "Witness" },
  );
}

/**
 * Turning off `guard` breaks `invariant`, and the counterexample takes the
 * `ordered` actions in that order, possibly with other actions between them.
 */
export async function expectViolation(
  { source, config }: Model,
  guard: string,
  invariant: string,
  ordered: ReadonlyArray<string>,
) {
  const disabled = config.replace(`${guard} = TRUE`, `${guard} = FALSE`);
  expect(disabled, `the configuration sets ${guard} = TRUE`).not.toBe(config);
  const result = await check({ source, config: disabled });
  const { status, failure, violation } = result;
  const actions = violation?.trace.map((step) => step.action) ?? [];
  const matched: Array<string> = [];
  let from = 0;
  for (const action of ordered) {
    const index = actions.indexOf(action, from);
    if (index === -1) {
      break;
    }
    matched.push(action);
    from = index + 1;
  }
  expectOutcome(
    result,
    { status, failure: failure?.message, invariant: violation?.name, matched },
    { status: "invariant-violation", failure: undefined, invariant, matched: ordered },
  );
}

/** Check progress on the full graph even when the same guard also protects an invariant. */
export async function expectLivenessViolation(
  { source, config }: Model,
  guard: string,
  property: string,
) {
  const disabled = config.replace(`${guard} = TRUE`, `${guard} = FALSE`);
  expect(disabled, `the configuration sets ${guard} = TRUE`).not.toBe(config);
  const result = await check({
    source,
    config: { ...parseConfig(disabled), invariants: [] },
    livenessCheck: "final",
  });
  const { status, failure, violation } = result;
  expectOutcome(
    result,
    { status, failure: failure?.message, properties: violation?.properties },
    { status: "liveness-violation", failure: undefined, properties: [property] },
  );
}

/**
 * `Spec` needs its `WF_vars(action)` conjunct for `property`: without it a
 * behavior can stop while the action stays enabled, and `property` fails.
 */
export async function expectFairnessRequired(
  { source, config }: Model,
  action: string,
  property: string,
) {
  const fairness = `WF_vars(${action})`;
  const parts = source.split(fairness);
  expect(parts.length - 1, `Spec states ${fairness} once`).toBe(1);
  const result = await check({ source: parts.join("TRUE"), config, livenessCheck: "final" });
  const { status, failure, violation } = result;
  expectOutcome(
    result,
    { status, failure: failure?.message, properties: violation?.properties },
    { status: "liveness-violation", failure: undefined, properties: [property] },
  );
}
