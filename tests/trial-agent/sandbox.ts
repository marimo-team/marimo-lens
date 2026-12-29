import type { HarnessV2NetworkSandboxSession } from "@ai-sdk/harness";

import { extractLines } from "@ai-sdk/provider-utils";
import { spawn } from "node:child_process";
import { mkdir, readdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { Readable, Writable } from "node:stream";
import { buffer, text } from "node:stream/consumers";

type Session = HarnessV2NetworkSandboxSession;
type Command = Parameters<Session["run"]>[0] & { stdin?: boolean };

/**
 * This machine as a harness's sandbox, since the notebook an agent works on
 * runs here. It confines nothing, so the caller confines this process.
 *
 * An adapter gives its commands a placeholder for each credential and asks the
 * sandbox to put the real one into their requests. This one puts it into their
 * environment.
 */
export function localSandbox(options: { folder: string; env: Record<string, string> }): Session {
  const { folder, env } = options;
  const credentials = new Map<string, string>();
  const at = (path: string) => resolve(folder, path);

  function start({ command, workingDirectory = ".", env: extra, abortSignal, stdin }: Command) {
    const child = spawn("bash", ["-c", `${BASE64}\n${command}`], {
      cwd: at(workingDirectory),
      env: Object.fromEntries(
        Object.entries({ ...env, ...extra }).map(([name, value]) => [
          name,
          credentials.get(value) ?? value,
        ]),
      ),
      signal: abortSignal,
      stdio: "pipe",
    });
    if (!stdin) {
      child.stdin.end();
    }
    const exited = new Promise<{ exitCode: number }>((done, failed) => {
      child.once("error", failed);
      child.once("close", (code) => done({ exitCode: code ?? 1 }));
    });
    return { child, exited };
  }

  async function write(path: string, content: Uint8Array | string) {
    await mkdir(dirname(at(path)), { recursive: true });
    await writeFile(at(path), content);
  }

  const read = async (path: string) => await present(readFile(at(path)));

  const session: Session = {
    id: folder,
    description: "The machine that runs the trial.",
    defaultWorkingDirectory: folder,
    ports: [],
    getPortEndpoint: async ({ port }) => ({ url: `http://127.0.0.1:${port}` }),
    getPortUrl: async ({ port }) => `http://127.0.0.1:${port}`,
    addRequestTransformations: async (transformations) => {
      for (const { match, transform } of transformations) {
        for (const { key, value } of match.headers ?? []) {
          if (key && "exact" in key && value && "exact" in value) {
            const credential = transform.headers[key.exact];
            if (credential !== undefined) {
              credentials.set(bare(value.exact), bare(credential));
            }
          }
        }
      }
    },
    stop: async () => {},
    destroy: async () => {},
    restricted: () => session,
    spawn: async (command: Command) => {
      const { child, exited } = start(command);
      return {
        pid: child.pid,
        stdin: Writable.toWeb(child.stdin),
        stdout: Readable.toWeb(child.stdout),
        stderr: Readable.toWeb(child.stderr),
        wait: async () => await exited,
        kill: async () => void child.kill(),
      };
    },
    run: async (command) => {
      const { child, exited } = start(command);
      const [stdout, stderr, { exitCode }] = await Promise.all([
        text(child.stdout),
        text(child.stderr),
        exited,
      ]);
      return { exitCode, stdout, stderr };
    },
    readBinaryFile: async ({ path }) => await read(path),
    readFile: async ({ path }) => {
      const content = await read(path);
      return content && new Blob([content]).stream();
    },
    readTextFile: async ({ path, startLine, endLine }) => {
      const content = await read(path);
      return content && extractLines({ text: content.toString(), startLine, endLine });
    },
    writeBinaryFile: async ({ path, content }) => await write(path, content),
    writeFile: async ({ path, content }) => await write(path, await buffer(content)),
    writeTextFile: async ({ path, content }) => await write(path, content),
    stat: async ({ path }) => {
      const found = await present(stat(at(path)));
      return found && { type: kind(found), size: found.size };
    },
    listDirectory: async ({ path }) => {
      const entries = await present(readdir(at(path), { withFileTypes: true }));
      return entries && entries.map((entry) => ({ name: entry.name, type: kind(entry) }));
    },
    deleteFile: async ({ path }) => {
      const found = await present(stat(at(path)));
      if (found) {
        await rm(at(path));
      }
      return found !== null;
    },
  };
  return session;
}

/**
 * Pi reads each file with `base64 FILE`, which macOS refuses, since its own
 * `base64` takes a file after `-i` or on stdin.
 */
const BASE64 = `base64() {
  if [ $# = 1 ] && [ -f "$1" ]; then command base64 < "$1"; else command base64 "$@"; fi
}`;

/** The credential in a header, with or without its scheme. */
function bare(header: string) {
  return header.replace(/^Bearer /, "");
}

function kind(entry: { isFile: () => boolean; isDirectory: () => boolean }) {
  if (entry.isFile()) {
    return "file";
  }
  return entry.isDirectory() ? "directory" : "other";
}

/** `null` for a path that does not exist, as a sandbox answers. */
async function present<T>(result: Promise<T>): Promise<T | null> {
  try {
    return await result;
  } catch (error) {
    if (Error.isError(error) && "code" in error && error.code === "ENOENT") {
      return null;
    }
    throw error;
  }
}
