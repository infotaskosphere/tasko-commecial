// Databridge: add, change or remove a client who is not in the client list. These clients live only inside Databridge.
import React, { useEffect, useState } from 'react';
import { Check, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { dbApi, errText } from './api';
import Modal from './Modal';
import { Btn, Field, Note, inputCls } from './ui';

export default function ClientDialog({ open, mode, client, onClose, onSaved, onRemoved }) {
  const editing = mode === 'edit';
  const [name, setName] = useState('');
  const [gstin, setGstin] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [confirmRemove, setConfirmRemove] = useState(false);

  useEffect(() => {
    if (!open) return;
    setName(editing ? client?.company_name || '' : '');
    setGstin(editing ? client?.gstin || '' : '');
    setErr(''); setConfirmRemove(false); setBusy(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const save = async () => {
    if (name.trim().length < 2) { setErr("Type the client's name."); return; }
    setBusy(true); setErr('');
    try {
      const body = { name: name.trim(), gstin: gstin.trim().toUpperCase() };
      const saved = editing ? await dbApi.editClient(client.id, body) : await dbApi.addClient(body);
      toast.success(editing ? 'Client details saved.' : `${saved.company_name} added. You can start now.`);
      onSaved(saved);
    } catch (e) { setErr(errText(e, 'The client could not be saved.')); setBusy(false); }
  };

  const remove = async () => {
    setBusy(true); setErr('');
    try {
      await dbApi.removeClient(client.id);
      toast.success('Client removed.');
      onRemoved(client.id);
    } catch (e) { setErr(errText(e, 'The client could not be removed.')); setConfirmRemove(false); setBusy(false); }
  };

  return (
    <Modal
      open={open} onClose={onClose} busy={busy} testId="db-client-dialog"
      title={editing ? 'Client details' : 'Add a client not in your list'}
      subtitle={editing ? 'This client is kept only inside Databridge.' : 'For someone you prepare entries for who is not in ClientSync. They stay inside Databridge and are not added to your client list.'}
      footer={confirmRemove ? (
        <>
          <span className="mr-auto text-[13px] font-semibold text-red-700">Remove {client?.company_name}? This cannot be undone.</span>
          <Btn onClick={() => setConfirmRemove(false)} disabled={busy}>Keep</Btn>
          <Btn kind="danger" icon={Trash2} busy={busy} onClick={remove} data-testid="db-client-remove-yes">Yes, remove</Btn>
        </>
      ) : (
        <>
          {editing && <Btn kind="danger" icon={Trash2} className="mr-auto" onClick={() => setConfirmRemove(true)} disabled={busy} data-testid="db-client-remove">Remove client</Btn>}
          <Btn onClick={onClose} disabled={busy}>Cancel</Btn>
          <Btn kind="navy" icon={Check} busy={busy} onClick={save} data-testid="db-client-save">{editing ? 'Save' : 'Add and open'}</Btn>
        </>
      )}
    >
      <div className="space-y-4">
        <Field label="Client name">
          <input
            autoFocus value={name} maxLength={160} onChange={(e) => setName(e.target.value)} placeholder="e.g. Shree Ganesh Traders"
            onKeyDown={(e) => { if (e.key === 'Enter') save(); }} className={inputCls} data-testid="db-client-name"
          />
        </Field>
        <Field label="GSTIN (optional)">
          <input
            value={gstin} maxLength={15} onChange={(e) => setGstin(e.target.value.toUpperCase())} placeholder="24ABCDE1234F1Z5"
            onKeyDown={(e) => { if (e.key === 'Enter') save(); }} className={`${inputCls} font-mono`} data-testid="db-client-gstin"
          />
          <span className="mt-1 block text-xs text-slate-500">15 letters and digits. Leave it empty if you do not have it.</span>
        </Field>
        {err && <Note tone="red">{err}</Note>}
      </div>
    </Modal>
  );
}
