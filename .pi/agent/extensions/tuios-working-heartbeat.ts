// Keep TuiOS aware of long-running active Pi turns so they are not marked silent.
// Lives beside tuios-agent-state.ts so `tuios integration install pi` never overwrites it.

import { spawn } from "node:child_process";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const TUIOS = process.env.TUIOS_BIN || "tuios";
const HEARTBEAT_INTERVAL_MS = 2 * 60 * 1000;

function sendWorkingHeartbeat(ctx: ExtensionContext) {
  let sessionID = "";
  let sessionFile = "";
  try {
    const id = ctx?.sessionManager?.getSessionId?.();
    if (typeof id === "string") sessionID = id;
  } catch {}
  try {
    const file = ctx?.sessionManager?.getSessionFile?.();
    if (typeof file === "string") sessionFile = file;
  } catch {}
  const payload = JSON.stringify({
    hook_event_name: "agent_start",
    session_id: sessionID,
    transcript_path: sessionFile,
  });
  try {
    const child = spawn(TUIOS, ["agent-hook", "pi", "--integration", "2"], {
      stdio: ["pipe", "ignore", "ignore"],
      windowsHide: true,
    });
    child.on("error", () => {});
    child.stdin.on("error", () => {});
    child.stdin.end(payload);
  } catch {
    // Heartbeat failures must never interrupt Pi.
  }
}

export default function tuiosWorkingHeartbeat(pi: ExtensionAPI) {
  if (process.env.TUIOS_ENV !== "1" && !process.env.TUIOS_AGENT) return;

  let tui = false;
  let inPrompt = false;
  let timer: ReturnType<typeof setInterval> | undefined;

  function stopHeartbeat() {
    if (timer) {
      clearInterval(timer);
      timer = undefined;
    }
  }

  function startHeartbeat(ctx: ExtensionContext) {
    stopHeartbeat();
    timer = setInterval(() => {
      if (!tui || inPrompt) return;
      if (ctx.isIdle?.() !== false) {
        stopHeartbeat();
        return;
      }
      sendWorkingHeartbeat(ctx);
    }, HEARTBEAT_INTERVAL_MS);
    timer.unref?.();
  }

  pi.on("session_start", (_event, ctx) => {
    tui = ctx.mode === "tui";
    inPrompt = false;
    if (tui && ctx.isIdle?.() === false) {
      startHeartbeat(ctx);
    } else {
      stopHeartbeat();
    }
  });

  pi.on("agent_start", (_event, ctx) => {
    if (tui) startHeartbeat(ctx);
  });

  pi.on("agent_settled", (_event, ctx) => {
    if (ctx.isIdle?.() !== false) stopHeartbeat();
  });

  pi.on("ui_prompt_start", () => {
    inPrompt = true;
  });

  pi.on("ui_prompt_end", (_event, ctx) => {
    inPrompt = false;
    if (tui && ctx.isIdle?.() === false && !timer) {
      startHeartbeat(ctx);
    }
  });

  pi.on("session_shutdown", () => {
    stopHeartbeat();
  });
}
