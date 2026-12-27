// Make a signature: draw it, type it, or take a photo of one (white paper becomes see-through).
import React, { useRef, useState } from 'react';
import { NAVY } from '@/components/roc/pvt/ui';

const INK = '#10224d';

// the signed part only, as a PNG file with a see-through background
function trimmed(canvas) {
  const { width, height } = canvas;
  const data = canvas.getContext('2d').getImageData(0, 0, width, height).data;
  let x0 = width; let y0 = height; let x1 = -1; let y1 = -1;
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      if (data[(y * width + x) * 4 + 3] > 20) {
        x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      }
    }
  }
  if (x1 < 0) return null;
  const out = document.createElement('canvas');
  out.width = x1 - x0 + 9;
  out.height = y1 - y0 + 9;
  out.getContext('2d').drawImage(canvas, x0, y0, x1 - x0 + 1, y1 - y0 + 1, 4, 4, x1 - x0 + 1, y1 - y0 + 1);
  return out;
}

export default function Signature({ onDone, s }) {
  const [way, setWay] = useState('draw');
  const [typed, setTyped] = useState('');
  const [note, setNote] = useState('');
  const pad = useRef(null);
  const last = useRef(null);

  const at = (e) => {
    const box = pad.current.getBoundingClientRect();
    return [(e.clientX - box.left) * (pad.current.width / box.width), (e.clientY - box.top) * (pad.current.height / box.height)];
  };
  const down = (e) => { e.currentTarget.setPointerCapture(e.pointerId); last.current = at(e); };
  const move = (e) => {
    if (!last.current) return;
    const pen = pad.current.getContext('2d');
    const next = at(e);
    pen.strokeStyle = INK; pen.lineWidth = 4; pen.lineCap = 'round'; pen.lineJoin = 'round';
    pen.beginPath(); pen.moveTo(...last.current); pen.lineTo(...next); pen.stroke();
    last.current = next;
  };

  const give = (canvas) => {
    const cut = canvas && trimmed(canvas);
    if (!cut) { setNote('Nothing to use yet.'); return; }
    setNote('');
    onDone(cut);
  };
  const useTyped = () => {
    if (!typed.trim()) { setNote('Type your name first.'); return; }
    const c = document.createElement('canvas');
    c.width = 900; c.height = 180;
    const pen = c.getContext('2d');
    pen.fillStyle = INK;
    pen.font = 'italic 84px "Segoe Script", "Brush Script MT", "Snell Roundhand", cursive';
    pen.textBaseline = 'middle';
    pen.fillText(typed.trim(), 16, 90, 868);
    give(c);
  };
  const usePhoto = (file) => {
    if (!file) return;
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      const k = Math.min(1, 900 / Math.max(img.width, img.height));
      const c = document.createElement('canvas');
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      const pen = c.getContext('2d');
      pen.drawImage(img, 0, 0, c.width, c.height);
      const d = pen.getImageData(0, 0, c.width, c.height);
      for (let i = 0; i < d.data.length; i += 4) {
        const light = (d.data[i] * 3 + d.data[i + 1] * 6 + d.data[i + 2]) / 10;
        if (light > 150) d.data[i + 3] = 0;
        else if (light > 110) d.data[i + 3] = Math.round(d.data[i + 3] * (150 - light) / 40);
      }
      pen.putImageData(d, 0, 0);
      URL.revokeObjectURL(url);
      give(c);
    };
    img.onerror = () => { URL.revokeObjectURL(url); setNote('That picture could not be read.'); };
    img.src = url;
  };

  return (
    <div className={`border p-2 ${s.line} ${s.soft}`}>
      <div className="flex flex-wrap items-center gap-1.5 mb-2">
        {[['draw', 'Draw'], ['type', 'Type'], ['photo', 'Upload']].map(([k, label]) => (
          <button key={k} type="button" className={s.btn} style={way === k ? { borderColor: NAVY, color: NAVY } : undefined} onClick={() => { setWay(k); setNote(''); }}>{label}</button>
        ))}
        {note && <span className="text-[12px] font-semibold text-red-600">{note}</span>}
      </div>
      {way === 'draw' && (
        <>
          <canvas ref={pad} width={900} height={240} className="w-full max-w-[450px] bg-white border border-slate-300 touch-none cursor-crosshair"
            onPointerDown={down} onPointerMove={move} onPointerUp={() => { last.current = null; }} onPointerCancel={() => { last.current = null; }} />
          <div className="flex gap-1.5 mt-1.5">
            <button type="button" className={s.primary} style={{ background: NAVY }} onClick={() => give(pad.current)}>Use this signature</button>
            <button type="button" className={s.btn} onClick={() => pad.current.getContext('2d').clearRect(0, 0, 900, 240)}>Erase</button>
          </div>
        </>
      )}
      {way === 'type' && (
        <div className="flex flex-wrap gap-1.5">
          <input className={`${s.input} !w-64`} value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Your name" autoComplete="off" />
          <button type="button" className={s.primary} style={{ background: NAVY }} onClick={useTyped}>Use this signature</button>
        </div>
      )}
      {way === 'photo' && <input type="file" accept=".png,.jpg,.jpeg" className={`text-[12px] ${s.text}`} onChange={(e) => usePhoto(e.target.files[0])} />}
    </div>
  );
}
