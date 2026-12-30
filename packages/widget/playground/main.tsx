import {
  AgentsSchema,
  CellNamesSchema,
  LensStateSchema,
  RequestsSchema,
} from "@marimo-lens/protocol";
import { useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import { object, optional, parse } from "valibot";

import { LensErrorBoundary } from "@/app/lens-error-boundary";
import { LensViewOwner } from "@/app/lens-view-owner";
import { MarimoLensContent } from "@/app/marimo-lens-content";
import "@/widget.css";
import { defaultDependencies } from "@/app/use-lens-controller";

import type { LensFields } from "./page-lens";

import { PageLens } from "./page-lens";
import { SCENARIOS, scenarioNamed } from "./scenarios";

const PublishedSchema = object({
  state: LensStateSchema,
  requests: RequestsSchema,
  cell_names: CellNamesSchema,
  agents: optional(AgentsSchema),
});

async function publishedTraits(file: string): Promise<Partial<LensFields>> {
  const response = await fetch(`/@fs${file}`);
  const published = parse(PublishedSchema, await response.json());
  const traits: Partial<LensFields> = {
    state: published.state,
    requests: published.requests,
    cellNames: published.cell_names,
  };
  if (published.agents) {
    traits.agents = published.agents;
  }
  return traits;
}

const params = new URLSearchParams(location.search);
// Each host page starts from its own scenario, and the notebook page from the gallery.
const PAGE_SCENARIOS = new Map([
  ["/studio.html", "studio"],
  ["/report.html", "report"],
]);
const name = params.get("scenario") ?? PAGE_SCENARIOS.get(location.pathname) ?? "gallery";
const scenario = scenarioNamed(name);
const lens = new PageLens(scenario.fields());
// `python -m marimo_lens.dev scenario <name> --traits <file>` writes the traits
// a headless Lens published, and `?traits=<file>` renders them.
const traits = params.get("traits");
if (traits !== null) {
  lens.set(await publishedTraits(traits));
}

// The Lens root lives in a shadow tree, so it takes the widget's stylesheet
// and StyleX's dev CSS as one text, and takes them again after each update.
async function adoptStyles(): Promise<void> {
  const page = Array.from(document.head.querySelectorAll("style"), (style) => style.textContent);
  const stylex = await (await fetch("/virtual:stylex.css")).text();
  lens.setCss([...page, stylex].join("\n"));
}
void adoptStyles();
new MutationObserver(() => void adoptStyles()).observe(document.head, {
  childList: true,
  subtree: true,
  characterData: true,
});
import.meta.hot?.on("vite:afterUpdate", () => void adoptStyles());

function useScenarioModel() {
  return useSyncExternalStore(lens.subscribe, lens.model);
}

createRoot(control("lens", "div")).render(
  <LensViewOwner lensId="playground">
    <LensErrorBoundary>
      <MarimoLensContent
        dependencies={{ ...defaultDependencies, useLensModel: useScenarioModel }}
      />
    </LensErrorBoundary>
  </LensViewOwner>,
);

const picker = control("scenario", "select");
for (const [key, value] of Object.entries(SCENARIOS)) {
  picker.add(new Option(value.title, key, false, key === name));
}
picker.addEventListener("change", () => {
  location.search = `?scenario=${picker.value}${params.has("dark") ? "&dark" : ""}`;
});

const theme = control("theme", "button");
function applyTheme(dark: boolean): void {
  document.body.classList.toggle("dark", dark);
  document.body.classList.toggle("dark-theme", dark);
  theme.textContent = dark ? "Light" : "Dark";
}
applyTheme(params.has("dark"));
theme.addEventListener("click", () => applyTheme(!document.body.classList.contains("dark")));

const step = control("step", "button");
let next = 0;
function showStep(): void {
  const upcoming = scenario.steps[next];
  step.hidden = scenario.steps.length === 0;
  step.disabled = upcoming === undefined;
  step.textContent = upcoming ? `Next: ${upcoming.label}` : "Done";
}
step.addEventListener("click", () => {
  scenario.steps[next]?.apply(lens);
  next += 1;
  showStep();
});
showStep();

function control<Tag extends keyof HTMLElementTagNameMap>(
  id: string,
  tag: Tag,
): HTMLElementTagNameMap[Tag] {
  const found = document.querySelector<HTMLElementTagNameMap[Tag]>(`${tag}#${id}`);
  if (!found) {
    throw new Error(`The playground page has no #${id} control`);
  }
  return found;
}
