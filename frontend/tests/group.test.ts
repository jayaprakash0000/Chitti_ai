import { expect, it } from "vitest";
import { groupConversations } from "@/lib/group";
import type { Conversation } from "@/lib/types";

const c = (id: string, daysAgo: number, pinned = false): Conversation => ({
  id, persona: "1.0", title: id, pinned, archived: false, updated_at: new Date(Date.UTC(2026, 11, 15, 12) - daysAgo * 86400000).toISOString() });

it("groups chats like ChatGPT", () => {
  const groups = groupConversations([c("p", 40, true), c("a", 0), c("b", 1), c("c", 4), c("d", 30)], new Date(Date.UTC(2026, 11, 15, 12)));
  expect(groups.map(([n, l]) => [n, l.map((x) => x.id)])).toEqual([["Pinned", ["p"]], ["Today", ["a"]], ["Yesterday", ["b"]], ["Previous 7 days", ["c"]], ["Older", ["d"]]]);
});
