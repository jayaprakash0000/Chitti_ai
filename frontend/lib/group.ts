import type { Conversation } from "./types";

/** Sidebar sections like ChatGPT and Gemini: pinned first, then by recency. */
export function groupConversations(list: Conversation[], now = new Date()): [string, Conversation[]][] {
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const today = day(now);
  const sections: Record<string, Conversation[]> = {};
  const order = ["Pinned", "Today", "Yesterday", "Previous 7 days", "Older"];
  for (const c of list) {
    const age = Math.round((today - day(new Date(c.updated_at))) / 86400000);
    const name = c.pinned ? "Pinned" : age <= 0 ? "Today" : age === 1 ? "Yesterday" : age <= 7 ? "Previous 7 days" : "Older";
    (sections[name] ??= []).push(c);
  }
  return order.filter((n) => sections[n]).map((n) => [n, sections[n]]);
}
