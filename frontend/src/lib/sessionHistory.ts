import { sessionsApi } from "../api/sessions";
import type { HistoryPage } from "../api/types";

export type ChatSession = Pick<HistoryPage,
  "id" | "title" | "default_source" | "messages" | "older_cursor" | "latest_cursor">;

export type HistoryDirection = "older" | "newer";

export function mergeHistory(current: ChatSession, page: HistoryPage, direction: HistoryDirection): HistoryPage {
  if (current.id !== page.id) throw new Error("会话不匹配");
  if (page.replaced) return page;
  const bySeq = new Map(current.messages.map((message) => [message.seq_no, message]));
  for (const message of page.messages) bySeq.set(message.seq_no, message);
  return {
    ...page,
    messages: [...bySeq.values()].sort((a, b) => a.seq_no - b.seq_no),
    older_cursor: direction === "older" ? page.older_cursor : current.older_cursor,
    latest_cursor: direction === "older" ? current.latest_cursor : page.latest_cursor,
  };
}

/** Call with the mounted session snapshot. A draft or empty session has no tail yet. */
export async function refreshHistory(current: ChatSession, direction: HistoryDirection = "newer", signal?: AbortSignal) {
  const cursor = direction === "older" ? current.older_cursor : current.latest_cursor;
  const page = await sessionsApi.history(current.id,
    direction === "older" ? { before: cursor } : { after: cursor }, signal);
  signal?.throwIfAborted();
  return cursor ? mergeHistory(current, page, direction) : page;
}
