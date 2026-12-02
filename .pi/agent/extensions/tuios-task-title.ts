// Give unnamed interactive Pi sessions in TUIOS a stable first-task label.

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const MAX_TITLE_LENGTH = 40;
const MAX_TITLE_WORDS = 6;
const PROMPT_PREFIX =
  /^(?:(?:hi|hey|hello|okay|ok|great|thanks)[,.!]\s*|(?:please|can you|could you|would you|i want you to|i['’]d like you to)\s+)+/iu;

function taskTitleFromPrompt(prompt: string): string | undefined {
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
    if (!/^[\p{L}\p{N}][\p{L}\p{M}\p{N}-]*,?$/u.test(word)) {
      break;
    }
    const cleanWord = word.replace(/,$/u, "");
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

export default function tuiosTaskTitle(pi: ExtensionAPI) {
  if (process.env.TUIOS_ENV !== "1" && !process.env.TUIOS_AGENT) return;

  function setTaskTitle(prompt: string) {
    if (pi.getSessionName()) return;
    const title = taskTitleFromPrompt(prompt);
    if (title) pi.setSessionName(title);
  }

  pi.on("input", (event, ctx) => {
    if (ctx.mode === "tui" && event.source === "interactive") setTaskTitle(event.text);
  });

  pi.on("session_start", (_event, ctx) => {
    if (ctx.mode !== "tui" || pi.getSessionName()) return;

    for (const entry of ctx.sessionManager.getBranch()) {
      if (entry.type !== "message" || entry.message.role !== "user") continue;
      const { content } = entry.message;
      const text = typeof content === "string"
        ? content
        : content.find((block) => block.type === "text")?.text;
      if (text) setTaskTitle(text);
      if (pi.getSessionName()) break;
    }
  });
}
