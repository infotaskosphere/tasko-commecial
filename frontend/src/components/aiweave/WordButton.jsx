import React, { useState } from "react";
import { FileText, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { downloadWord } from "@/lib/aiweaveApi";

/** Saves an answer (a drafted deed or letter) as a Word file. */
export default function WordButton({ text }) {
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await downloadWord(text);
    } catch {
      toast.error("The Word file could not be made. Try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" onClick={save} disabled={busy} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs hover:bg-[var(--aw-hover)]">
      {busy ? <Loader2 size={13} className="animate-spin" /> : <FileText size={13} />}Word
    </button>
  );
}
