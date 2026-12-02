import React, { useState } from "react";
import {
  Type,
  Bold,
  Italic,
  AlignLeft,
  AlignCenter,
  AlignRight,
  Palette,
  Link,
  Check,
  X
} from "lucide-react";
import { PopupHeader } from "@/components/ui/popup-header";

export default function TextInlineModal({
  sectionId,
  fieldKey,
  initialText = "",
  onSave,
  onClose,
}) {
  const [text, setText] = useState(initialText || "");
  const [bold, setBold] = useState(false);
  const [italic, setItalic] = useState(false);
  const [align, setAlign] = useState("left");

  const handleApply = () => {
    onSave(sectionId, fieldKey, text);
    onClose();
  };
  const FIELD_NAMES = { title: "Heading", heading: "Heading", subtitle: "Description", body: "Text", text: "Text",
    badge: "Badge", description: "Description", buttonText: "Button text", name: "Name", button: "Button text" };
  const slide = /^slide:([^:]+):(.+)$/.exec(fieldKey || "");
  const fieldName = slide ? `${FIELD_NAMES[slide[2]] || slide[2]} of the "${slide[1]}" slide` : (FIELD_NAMES[fieldKey] || fieldKey);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-4 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-3xl bg-white shadow-2xl overflow-hidden border border-slate-100">
        {/* Header */}
        <PopupHeader icon={Type} eyebrow="Website Studio" title="Direct Text Editor" subtitle={<>Editing: {fieldName} · Ctrl+Enter to apply, Esc to cancel</>} onClose={onClose} />

        {/* Text Input area */}
        <div className="p-6 space-y-4">
          <div className="relative">
            <textarea
              rows={4}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); handleApply(); } }}
              className="w-full rounded-2xl border border-slate-200 p-4 text-sm font-medium leading-relaxed text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
              autoFocus
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-xs font-bold text-slate-600 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleApply}
              className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-5 py-2.5 text-xs font-black text-white shadow-md hover:bg-blue-700"
            >
              <Check size={14} /> Update Text
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
