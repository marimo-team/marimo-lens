import { Effect, Schema } from "effect";
import { execFile } from "node:child_process";
import { promisify } from "node:util";

import { StreamLost } from "./protocol";

const discover = `
import json
import sys
from urllib.parse import urlsplit

from marimo._server.host import HOST_API_PATH
from marimo._server.host.record import discover_hosts

for record in discover_hosts():
    url = urlsplit(record.url)
    if f"{url.scheme}://{url.netloc}" == sys.argv[1] and url.path == HOST_API_PATH:
        print(json.dumps({"url": record.url, "token": record.token}))
        break
`;

const run = promisify(execFile);
const Endpoint = Schema.fromJsonString(Schema.Struct({ url: Schema.String, token: Schema.String }));

export const discoverHost = Effect.fn("Host.discover")(function* (origin: string) {
  const state = process.env.MARIMO_LENS_E2E_STATE;
  if (!state) {
    return yield* new StreamLost({ message: "Playwright did not set the marimo state directory" });
  }
  const { stdout } = yield* Effect.tryPromise({
    try: (signal) =>
      run("uv", ["run", "--locked", "python", "-c", discover, origin], {
        env: { ...process.env, XDG_STATE_HOME: state },
        signal,
      }),
    catch: () => new StreamLost({ message: "Running marimo host discovery with uv failed" }),
  });
  return yield* Schema.decodeUnknownEffect(Endpoint)(stdout).pipe(
    Effect.mapError(
      () =>
        new StreamLost({
          message: `No running marimo editor published a host record for ${origin}`,
        }),
    ),
  );
});
