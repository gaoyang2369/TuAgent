import { useAuth } from "../store/auth";
import { sessionsApi } from "../api/sessions";

/** Per-request lifetime; late run_start events still cancel even after navigation. */
export function createRunControl(onError: (error: unknown) => void) {
  const owner = useAuth.getState().user?.id;
  const controller = new AbortController();
  let runId: string | undefined, ended = false, notified = false;
  function notify() {
    if (!runId || ended || notified || useAuth.getState().user?.id !== owner) return;
    notified = true;
    void sessionsApi.abort(runId).catch((error: unknown) => { notified = false; onError(error); });
  }
  return {
    controller,
    start(id: string) { runId = id; if (controller.signal.aborted) notify(); },
    end() { ended = true; },
    cancel() { controller.abort(); notify(); },
  };
}
