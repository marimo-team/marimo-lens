import { test } from "vite-plus/test";

import { expectComplete, expectReachable, expectViolation, readModel } from "../check-model";

const model = await readModel("Capture", import.meta.url);

test("a capture returns the chosen view's rendering", () => expectComplete(model));

test("a page capture can finish while the notebook shows the same cell", () =>
  expectReachable(model, String.raw`"notebook" \in ready /\ <<"page", "page">> \in returned`));

test("a reply to the first capture can arrive while the second is pending", () =>
  expectReachable(model, String.raw`record.req = 2 /\ \E r \in replies : r[1] = 1`));

test("a view that runs every command rasterizes captures it was not asked for", () =>
  expectViolation(model, "GuardAddressed", "ChosenWork", ["Ready", "Start", "Ready", "Capture"]));

test("taking the first reply from any view returns another view's rendering", () =>
  expectViolation(
    {
      source: model.source,
      config: model.config
        .replace("GuardAddressed = TRUE", "GuardAddressed = FALSE")
        .replace(/\n\s+ChosenWork/, ""),
    },
    "GuardFromAddressed",
    "IntendedView",
    ["Ready", "Start", "Ready", "Capture", "Accept", "Read"],
  ));
