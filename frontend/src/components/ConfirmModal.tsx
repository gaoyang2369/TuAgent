import { useEffect, useRef, useState } from "react";
import { ErrorNotice, Modal } from "./ui";

export interface Confirmation { title: string; message: string; action: () => Promise<void> }
export default function ConfirmModal({ title, message, action, onClose }: Confirmation & { onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const pending = useRef(false);
  const cancelButton = useRef<HTMLButtonElement>(null);
  useEffect(() => { cancelButton.current?.focus(); }, []);
  async function confirm() {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError(undefined);
    try { await action(); onClose(); }
    catch (e) { setError(e); }
    finally { pending.current = false; setBusy(false); }
  }
  return <Modal title={title} onClose={() => { if (!pending.current) onClose(); }}>
    <p>{message}</p><ErrorNotice error={error} />
    <div className="confirm-actions">
      <button ref={cancelButton} disabled={busy} onClick={onClose}>取消</button>
      <button className="danger" disabled={busy} onClick={() => void confirm()}>{busy ? "正在处理…" : "确认"}</button>
    </div>
  </Modal>;
}
