// Give unnamed interactive Pi sessions in TUIOS a stable first-task label
// and render session names in pi-open-tui's footer without its 24-char cap.

import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const MAX_TITLE_LENGTH = 64;
const MAX_TITLE_WORDS = 10;
const MAX_FOOTER_LENGTH = 64;
const COMPACT_FOOTER_LENGTH = 32;
const FOOTER_SEGMENT_KEY = "tuios-task-title:session-name";
const SESSION_ICON = "\uf02b";

const PROMPT_PREFIX =
  /^(?:(?:hi|hey|hello|okay|ok|great|thanks)[,.!]\s*|(?:please|can you|could you|would you|i want you to|i['’]d like you to|i would like to|i want to|i need to|we want to|we need to|let['’]?s|help me|help us)\s+)+/iu;

export function taskTitleFromPrompt(prompt: string): string | undefined {
  const firstLine = prompt.trimStart().split(/\r?\n/u, 1)[0].trim();
  if (!firstLine || /^[\/!<`]/u.test(firstLine)) return;

  const task = firstLine
    .replace(PROMPT_PREFIX, "")
    .replace(/[`"'’“”]/gu, "")
    .split(/[.!?;](?:\s|$)/u, 1)[0]
    .trim();
  if (/^(?:yes|no|ok(?:ay)?|sure|thanks|continue|go ahead|(?:lets )?go for it|do it)$/iu.test(task)) return;

  const promptWords = task.split(/\s+/u);
  const words: string[] = [];
  let length = 0;
  for (const word of promptWords) {
    if (!/^[\p{L}\p{N}][\p{L}\p{M}\p{N}_./-]*[,:;]?$/u.test(word)) {
      break;
    }
    const cleanWord = word.replace(/[,:;]$/u, "");
    const addedLength = cleanWord.length + Number(words.length > 0);
    if (length + addedLength > MAX_TITLE_LENGTH || words.length === MAX_TITLE_WORDS) break;
    words.push(cleanWord);
    length += addedLength;
  }
  if (words.length < 2) return;

  let title = words.join(" ");
  if (words.length < promptWords.length) {
    title = title.replace(/(?: (?:a|an|the|of|to|for|in|on|by|with|from|and|or))+$/iu, "");
  }
  if (!title.includes(" ")) return;
  return title[0].toLocaleUpperCase() + title.slice(1);
}

function truncateText(text: string, maxLength: number): string {
  if (text.length <= maxLength) return text;
  return `${text.slice(0, Math.max(1, maxLength - 3)).trimEnd()}...`;
}

function sanitizeSessionName(raw: string | undefined): string {
  if (!raw) return "";
  return raw.replace(/[\r\n\t]+/gu, " ").trim();
}

export default function tuiosTaskTitle(pi: ExtensionAPI) {
  const isTuios = process.env.TUIOS_ENV === "1" || Boolean(process.env.TUIOS_AGENT);
  let footerLifecycle: string | undefined;
  let lastCtx: ExtensionContext | undefined;

  function syncFooter(ctx?: ExtensionContext) {
    if (ctx) lastCtx = ctx;
    if (!footerLifecycle) return;

    const name = sanitizeSessionName(pi.getSessionName());
    if (!name) {
      pi.events.emit("open-tui:footer:remove", {
        lifecycle: footerLifecycle,
        key: FOOTER_SEGMENT_KEY,
      });
      return;
    }

    const theme = lastCtx?.ui?.theme;
    const format = (label: string) =>
      theme
        ? `${theme.fg("dim", SESSION_ICON)} ${theme.fg("text", label)}`
        : `${SESSION_ICON} ${label}`;

    const fullLabel = truncateText(name, MAX_FOOTER_LENGTH);
    const compactLabel = fullLabel.length > COMPACT_FOOTER_LENGTH
      ? truncateText(name, COMPACT_FOOTER_LENGTH)
      : undefined;

    pi.events.emit("open-tui:footer:set", {
      lifecycle: footerLifecycle,
      key: FOOTER_SEGMENT_KEY,
      position: { before: "git" },
      text: format(fullLabel),
      compactText: compactLabel ? format(compactLabel) : undefined,
      priority: 2,
    });
  }

  pi.events.on("open-tui:footer:state", (data: unknown) => {
    if (typeof data !== "object" || data === null) return;
    const state = data as { available?: boolean; lifecycle?: string };
    if (state.available && typeof state.lifecycle === "string") {
      footerLifecycle = state.lifecycle;
      syncFooter();
    } else {
      footerLifecycle = undefined;
    }
  });

  function setTaskTitle(prompt: string, ctx: ExtensionContext) {
    if (!isTuios || pi.getSessionName()) return;
    const title = taskTitleFromPrompt(prompt);
    if (title) {
      pi.setSessionName(title);
      syncFooter(ctx);
    }
  }

  pi.on("input", (event, ctx) => {
    if (ctx.mode !== "tui") return;
    lastCtx = ctx;
    if (event.source === "interactive") setTaskTitle(event.text, ctx);
    syncFooter(ctx);
  });

  pi.on("session_info_changed", (_event, ctx) => {
    if (ctx.mode !== "tui") return;
    syncFooter(ctx);
  });

  pi.on("session_start", (_event, ctx) => {
    if (ctx.mode !== "tui") return;
    lastCtx = ctx;

    if (isTuios && !pi.getSessionName()) {
      for (const entry of ctx.sessionManager.getBranch()) {
        if (entry.type !== "message" || entry.message.role !== "user") continue;
        const { content } = entry.message;
        const text = typeof content === "string"
          ? content
          : content.find((block) => block.type === "text")?.text;
        if (text) setTaskTitle(text, ctx);
        if (pi.getSessionName()) break;
      }
    }

    pi.events.emit("open-tui:footer:query");
    syncFooter(ctx);
  });
}
