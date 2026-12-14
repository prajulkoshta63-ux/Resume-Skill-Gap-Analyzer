import { spawn } from "node:child_process";
import http from "node:http";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const HOST = "127.0.0.1";
const PORT = 5174;
const SERVER_URL = `http://${HOST}:${PORT}/`;
const STARTUP_TIMEOUT_MS = 30000;

function checkServerAvailable(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      res.resume();
      resolve(res.statusCode >= 200 && res.statusCode < 500);
    });
    req.on("error", () => resolve(false));
    req.setTimeout(1500, () => {
      req.destroy();
      resolve(false);
    });
  });
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export default async function globalSetup() {
  const alreadyRunning = await checkServerAvailable(SERVER_URL);
  if (alreadyRunning) {
    if (!process.env.CI) {
      return async () => {};
    }
    throw new Error(`${SERVER_URL} is already in use in CI mode.`);
  }

  const testsDir = path.dirname(fileURLToPath(import.meta.url));
  const frontendDir = path.resolve(testsDir, "..");
  const viteBin = path.join(frontendDir, "node_modules", "vite", "bin", "vite.js");

  const server = spawn(
    process.execPath,
    [viteBin, "--host", HOST, "--port", String(PORT), "--strictPort"],
    {
      cwd: frontendDir,
      shell: false,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, BROWSER: "none" },
    },
  );

  let startupStderr = "";
  let exitedEarly = null;

  server.stderr?.on("data", (chunk) => {
    startupStderr += chunk.toString();
  });
  server.once("exit", (code, signal) => {
    exitedEarly = { code, signal };
  });

  const stopServer = async () => {
    if (!server.killed && exitedEarly === null) {
      server.kill();
      await new Promise((resolve) => {
        const timer = setTimeout(() => {
          try {
            server.kill("SIGKILL");
          } catch {
            // Ignore errors if already exited.
          }
          resolve();
        }, 5000);
        server.once("close", () => {
          clearTimeout(timer);
          resolve();
        });
      });
    }
    server.stdout?.destroy();
    server.stderr?.destroy();
  };

  const deadline = Date.now() + STARTUP_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (exitedEarly !== null) {
      await stopServer();
      throw new Error(
        `Vite server exited early (code=${exitedEarly.code}, signal=${exitedEarly.signal}): ${startupStderr}`,
      );
    }
    if (await checkServerAvailable(SERVER_URL)) {
      return stopServer;
    }
    await sleep(200);
  }

  await stopServer();
  throw new Error(`Timed out waiting for Vite server at ${SERVER_URL}. ${startupStderr}`);
}
