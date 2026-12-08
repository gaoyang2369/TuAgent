// Only the navigation nonce enters browser history. Reload/back cannot resend an utterance.
interface VoiceDraft {
  text: string;
  source: string;
  standby: boolean;
  userId: string;
}
let pending: (VoiceDraft & { nonce: string }) | undefined;

export function handoffVoice(draft: VoiceDraft) {
  pending = { ...draft, nonce: crypto.randomUUID() };
  return pending.nonce;
}

export function takeVoiceDraft(nonce: unknown, userId?: string) {
  if (!pending || nonce !== pending.nonce || userId !== pending.userId) return;
  const draft = pending;
  pending = undefined;
  return draft;
}
