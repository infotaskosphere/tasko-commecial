// The ribbon of the Trademark Document editor, laid out like Word's Home tab:
// Clipboard · Font · Paragraph · Styles · Editing (+ Insert). It only draws buttons; WordEditor does the work.
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  AlignCenter, AlignJustify, AlignLeft, AlignRight, ArrowUpDown, Bold, CaseSensitive, ChevronDown, ClipboardPaste, Copy, Eraser,
  Highlighter, IndentDecrease, IndentIncrease, Italic, List, ListOrdered, Loader2, MousePointer2, PaintBucket, Paintbrush, Pilcrow, Redo2, Replace,
  Scissors, Search, SeparatorHorizontal, Square, Strikethrough, Subscript, Superscript, Table as TableIcon, Underline, Undo2,
} from 'lucide-react';
import { BLOCK_STYLES, CASES, CHAR_STYLES, LINE_SPACINGS } from './styles';
import { SIZES, FONT_GROUPS, stackFor } from './fonts';
import { BULLET_FORMATS, NUMBER_FORMATS } from './lists';

const NAVY = '#0D3B66';
// Word's standard colour grid (first row: the usual standard colours)
const PALETTE = ['#000000', '#7F7F7F', '#C00000', '#FF0000', '#FFC000', '#FFFF00', '#92D050', '#00B050', '#00B0F0', '#0070C0', '#002060', '#7030A0',
  '#FFFFFF', '#D9D9D9', '#F8CBAD', '#FFE699', '#FFF2CC', '#C6E0B4', '#BDD7EE', '#DDEBF7', '#D9D2E9', '#E2EFDA', '#FCE4D6', '#EDEDED'];

function useOutside(ref, close) {
  useEffect(() => {
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) close(); };
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, [ref, close]);
}

const LetterA = () => <span className="text-[14px] font-bold leading-none">A</span>;
const stop = (e) => e.preventDefault();      // clicking a ribbon button must not take the caret out of the page

function Btn({ title, on, onClick, children, className = '', disabled, wide }) {
  return (
    <button type="button" title={title} aria-label={title} aria-pressed={on === undefined ? undefined : !!on} disabled={disabled} onMouseDown={stop} onClick={onClick}
      className={`tmw-btn inline-flex items-center justify-center gap-1 whitespace-nowrap h-[26px] ${wide ? 'px-2' : 'w-[26px]'} text-[12px] border ${on ? 'border-[#0D3B66] bg-[#DCE8F5] text-[#0D3B66]' : 'border-transparent text-slate-700 dark:text-slate-200 hover:bg-slate-200/70 dark:hover:bg-slate-700'} disabled:opacity-40 ${className}`}>
      {children}
    </button>
  );
}

/**
 * A drop-down panel under its button. The ribbon scrolls sideways on a very narrow window, and a scrolling box would cut a
 * panel that hangs below it, so the panel is placed with position:fixed under the button and closes when anything scrolls.
 */
function Popup({ anchor, onClose, width = 200, align = 'left', className = '', children, ...rest }) {
  const box = useRef(null);
  const [pos, setPos] = useState({ top: -9999, left: -9999 });
  useLayoutEffect(() => {
    const r = anchor.current?.getBoundingClientRect();
    if (!r) return;
    const left = align === 'right' ? r.right - width : r.left;
    const h = box.current?.offsetHeight || 0;
    // under the button; above it when the window is not tall enough below (the ribbon can sit near the bottom of the screen)
    let top = r.bottom + 2;
    if (top + h > window.innerHeight - 8) top = r.top - h - 2 >= 8 ? r.top - h - 2 : Math.max(8, window.innerHeight - h - 8);
    setPos({ top, left: Math.max(8, Math.min(left, window.innerWidth - width - 8)) });
  }, [anchor, width, align]);
  useEffect(() => {
    const born = Date.now();
    // scrolling the list itself is fine, and so is the tail of the scroll that brought the button into view
    const away = (e) => { if (e.type === 'scroll' && (box.current?.contains(e.target) || Date.now() - born < 400)) return; onClose(); };
    window.addEventListener('resize', away);
    window.addEventListener('scroll', away, true);
    return () => { window.removeEventListener('resize', away); window.removeEventListener('scroll', away, true); };
  }, [onClose]);
  return <div ref={box} style={{ position: 'fixed', top: pos.top, left: pos.left }} className={`z-[60] ${className}`} {...rest}>{children}</div>;
}

function Menu({ trigger, children, align = 'left', title, wide, keepOpen, width = 190, anchorRef }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useOutside(ref, () => setOpen(false));
  return (
    <span ref={ref} className="relative inline-block">
      <button type="button" title={title} aria-label={title} aria-expanded={open} onMouseDown={stop} onClick={() => setOpen((o) => !o)}
        className={`inline-flex items-center gap-0.5 h-[26px] ${wide ? 'px-2' : 'px-1'} text-[12px] border ${open ? 'border-[#0D3B66] bg-[#DCE8F5]' : 'border-transparent hover:bg-slate-200/70 dark:hover:bg-slate-700'} text-slate-700 dark:text-slate-200`}>
        {trigger}<ChevronDown className="w-3 h-3 opacity-70" />
      </button>
      {open && (
        <Popup anchor={anchorRef || ref} onClose={() => setOpen(false)} width={width} align={align} onMouseDown={keepOpen ? undefined : stop} onClick={keepOpen ? undefined : () => setOpen(false)} role="menu"
          className="min-w-[160px] whitespace-nowrap bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-600 shadow-lg py-1">
          {typeof children === 'function' ? children(() => setOpen(false)) : children}
        </Popup>
      )}
    </span>
  );
}

const Item = ({ children, onClick, active }) => (
  <button type="button" role="menuitem" onClick={onClick} className={`block w-full text-left px-3 py-1.5 text-[12.5px] whitespace-nowrap hover:bg-slate-100 dark:hover:bg-slate-800 ${active ? 'font-bold text-[#0D3B66] dark:text-blue-300' : 'text-slate-700 dark:text-slate-200'}`}>{children}</button>
);

/** Bullets / Numbering: the button toggles the list, the arrow opens the library of number and bullet styles (like Word). */
function ListButton({ kind, on, current, onToggle, onPick }) {
  const numbered = kind === 'ol';
  const formats = numbered ? NUMBER_FORMATS : BULLET_FORMATS;
  const active = current || (numbered ? 'decimal' : 'disc');
  const box = useRef(null);
  return (
    <span ref={box} className="inline-flex items-center" data-testid={numbered ? 'tm-numbering' : 'tm-bullets'}>
      <Btn title={numbered ? 'Numbering' : 'Bullets'} on={on} onClick={onToggle} className="!w-[26px]">{numbered ? <ListOrdered className="w-4 h-4" /> : <List className="w-4 h-4" />}</Btn>
      <Menu title={numbered ? 'Numbering library — choose 1. 2. 3., a) b) c), i. ii. iii. …' : 'Bullet library'} trigger={null} keepOpen width={258} anchorRef={box}>
        {(close) => (
          <div className="p-2 w-[258px]">
            <div className="px-1 pb-1.5 text-[11px] font-semibold text-slate-500 dark:text-slate-400">{numbered ? 'Numbering library' : 'Bullet library'}</div>
            <div className="grid grid-cols-3 gap-1.5">
              {formats.map((x) => (
                <button key={x.id} type="button" title={x.label} aria-label={x.label} data-format={x.id} onMouseDown={stop} onClick={() => { onPick(x.id); close(); }}
                  className={`border px-1.5 py-1 text-left hover:border-[#0D3B66] hover:bg-slate-50 dark:hover:bg-slate-800 ${active === x.id ? 'border-[#0D3B66] bg-[#DCE8F5] dark:bg-slate-800' : 'border-slate-300 dark:border-slate-600'}`}>
                  {x.sample.map((m, i) => (
                    <span key={i} className="flex items-center gap-1 text-[10.5px] leading-[15px] text-slate-700 dark:text-slate-200">
                      <span className="w-[18px] text-right shrink-0">{m}</span><span className="h-[3px] flex-1 bg-slate-400/80" />
                    </span>
                  ))}
                </button>
              ))}
            </div>
            <button type="button" onMouseDown={stop} onClick={() => { onToggle(); close(); }} className="mt-2 block w-full text-left px-1 py-1 text-[12px] text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800">
              {on ? (numbered ? 'Remove numbering' : 'Remove bullets') : (numbered ? 'Start a numbered list' : 'Start a bulleted list')}
            </button>
          </div>
        )}
      </Menu>
    </span>
  );
}

function ColorButton({ icon: Icon, title, color, onPick, noneLabel }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useOutside(ref, () => setOpen(false));
  return (
    <span ref={ref} className="relative inline-flex">
      <button type="button" title={title} aria-label={title} onMouseDown={stop} onClick={() => onPick(color)}
        className="inline-flex flex-col items-center justify-center w-[26px] h-[26px] border border-transparent hover:bg-slate-200/70 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200">
        <Icon className="w-3.5 h-3.5" /><span className="block w-4 h-[3px] mt-0.5" style={{ background: color || 'transparent', outline: color ? 'none' : '1px solid #94a3b8' }} />
      </button>
      <button type="button" title={`${title} — more colours`} aria-label={`${title} — more colours`} aria-expanded={open} onMouseDown={stop} onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center justify-center w-3.5 h-[26px] border border-transparent hover:bg-slate-200/70 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"><ChevronDown className="w-3 h-3" /></button>
      {open && (
        <Popup anchor={ref} onClose={() => setOpen(false)} width={188} onMouseDown={stop} className="w-[188px] p-2 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-600 shadow-lg">
          <button type="button" onClick={() => { onPick(''); setOpen(false); }} className="block w-full text-left text-[12px] px-1 py-1 mb-1 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200">{noneLabel}</button>
          <div className="grid grid-cols-12 gap-[2px]">
            {PALETTE.map((c) => <button key={c} type="button" title={c} aria-label={c} onClick={() => { onPick(c); setOpen(false); }} className="w-3.5 h-3.5 border border-slate-300" style={{ background: c }} />)}
          </div>
          <label className="mt-2 flex items-center gap-2 text-[12px] text-slate-700 dark:text-slate-200">More colours…
            <input type="color" value={color || '#000000'} onChange={(e) => onPick(e.target.value)} className="w-6 h-6 p-0 border-0 bg-transparent" />
          </label>
        </Popup>
      )}
    </span>
  );
}

function FontPicker({ current, extra, recent, loading, canLoadAll, onLoadAll, onPick }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const ref = useRef(null);
  useOutside(ref, () => setOpen(false));
  const match = (f) => !q || f.toLowerCase().includes(q.toLowerCase());
  return (
    <span ref={ref} className="relative inline-block">
      <div className="inline-flex items-center h-[26px] w-[150px] border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900">
        <input aria-label="Font" value={open ? q : current || ''} placeholder={current || 'Font'} onFocus={() => { setOpen(true); setQ(''); }}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (q.trim()) { onPick(q.trim()); setOpen(false); } } if (e.key === 'Escape') setOpen(false); }}
          className="min-w-0 flex-1 h-full px-1.5 text-[12px] bg-transparent outline-none text-slate-800 dark:text-slate-100" />
        <button type="button" aria-label="Show fonts" onMouseDown={stop} onClick={() => setOpen((o) => !o)} className="px-1 text-slate-600"><ChevronDown className="w-3 h-3" /></button>
      </div>
      {open && (
        <Popup anchor={ref} onClose={() => setOpen(false)} width={260} onMouseDown={stop} className="w-[260px] max-h-[320px] overflow-y-auto bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-600 shadow-lg">
          {q.trim() && !FONT_GROUPS.some((g) => g.fonts.some((f) => f.toLowerCase() === q.toLowerCase())) && (
            <button type="button" onClick={() => { onPick(q.trim()); setOpen(false); }} className="block w-full text-left px-3 py-1.5 text-[12.5px] hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200">Use “{q.trim()}”</button>
          )}
          {recent.filter(match).length > 0 && <Heading>Recently used</Heading>}
          {recent.filter(match).map((f) => <FontRow key={`r-${f}`} name={f} onPick={(n) => { onPick(n); setOpen(false); }} />)}
          {FONT_GROUPS.map((g) => {
            const list = g.fonts.filter(match);
            return list.length ? (<div key={g.label}><Heading>{g.label}</Heading>{list.map((f) => <FontRow key={f} name={f} onPick={(n) => { onPick(n); setOpen(false); }} />)}</div>) : null;
          })}
          {extra.filter(match).length > 0 && <Heading>On this computer ({extra.length})</Heading>}
          {extra.filter(match).slice(0, 400).map((f) => <FontRow key={`x-${f}`} name={f} onPick={(n) => { onPick(n); setOpen(false); }} />)}
          {canLoadAll && !extra.length && (
            <button type="button" onClick={onLoadAll} disabled={loading} className="flex items-center gap-2 w-full text-left px-3 py-2 text-[12.5px] font-semibold text-[#0D3B66] dark:text-blue-300 border-t border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">
              {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}Load every font on this computer…
            </button>
          )}
        </Popup>
      )}
    </span>
  );
}
const Heading = ({ children }) => <div className="px-3 pt-2 pb-0.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">{children}</div>;
const FontRow = ({ name, onPick }) => (
  <button type="button" onClick={() => onPick(name)} className="block w-full text-left px-3 py-1 text-[14px] hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-800 dark:text-slate-100 truncate" style={{ fontFamily: stackFor(name) }}>{name}</button>
);

function SizeBox({ value, onPick }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const ref = useRef(null);
  useOutside(ref, () => setOpen(false));
  const commit = () => { const n = parseFloat(String(text).replace(',', '.')); if (n >= 1 && n <= 400) onPick(Math.round(n * 2) / 2); setOpen(false); };
  return (
    <span ref={ref} className="relative inline-block">
      <div className="inline-flex items-center h-[26px] w-[56px] border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900">
        <input aria-label="Font size" inputMode="decimal" value={open ? text : value ?? ''} onFocus={() => { setText(value ?? ''); setOpen(true); }} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); commit(); } if (e.key === 'Escape') setOpen(false); }}
          className="min-w-0 w-full h-full px-1.5 text-[12px] bg-transparent outline-none text-slate-800 dark:text-slate-100" />
        <button type="button" aria-label="Show sizes" onMouseDown={stop} onClick={() => setOpen((o) => !o)} className="px-0.5 text-slate-600"><ChevronDown className="w-3 h-3" /></button>
      </div>
      {open && (
        <Popup anchor={ref} onClose={() => setOpen(false)} width={64} onMouseDown={stop} className="w-[64px] max-h-[260px] overflow-y-auto bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-600 shadow-lg">
          {SIZES.map((s) => <button key={s} type="button" onClick={() => { onPick(s); setOpen(false); }} className={`block w-full text-left px-3 py-1 text-[12.5px] hover:bg-slate-100 dark:hover:bg-slate-800 ${s === value ? 'font-bold' : ''} text-slate-800 dark:text-slate-100`}>{s}</button>)}
        </Popup>
      )}
    </span>
  );
}

function Group({ label, children, className = '' }) {
  return (
    <div className={`tmw-group shrink-0 flex flex-col justify-between px-2 border-r border-slate-300 dark:border-slate-600 last:border-r-0 ${className}`}>
      <div className="flex-1 min-w-0 flex flex-col justify-center gap-0.5">{children}</div>
      <div className="text-center text-[10.5px] text-slate-500 dark:text-slate-400 pt-0.5">{label}</div>
    </div>
  );
}
const Row = ({ children, className = '' }) => <div className={`flex items-center gap-0.5 ${className}`}>{children}</div>;

export default function WordRibbon({ fmt, act, painter, marks, fonts }) {
  const f = fmt || {};
  const [tbl, setTbl] = useState({ r: 3, c: 2 });
  const lineLabel = useMemo(() => (f.line ? String(f.line) : ''), [f.line]);
  return (
    <div role="toolbar" aria-label="Formatting" className="tmw-ribbon flex flex-nowrap items-stretch overflow-x-auto bg-slate-50 dark:bg-slate-800/70 border border-slate-300 dark:border-slate-600 py-1 min-h-[88px]">
      <Group label="Clipboard">
        <Row>
          <Btn title="Paste (plain text)" wide onClick={act.paste} className="flex-col !h-[56px] !w-[54px]"><ClipboardPaste className="w-6 h-6" style={{ color: NAVY }} /><span>Paste</span></Btn>
          <div className="flex flex-col">
            <Btn title="Cut" wide onClick={() => act.cmd('cut')}><Scissors className="w-3.5 h-3.5" /><span className="tmw-label">Cut</span></Btn>
            <Btn title="Copy" wide onClick={() => act.cmd('copy')}><Copy className="w-3.5 h-3.5" /><span className="tmw-label">Copy</span></Btn>
            <Btn title="Format Painter — copy the look of the selected text, then select the text to apply it to" wide on={painter} onClick={act.painter}><Paintbrush className="w-3.5 h-3.5" /><span className="tmw-label">Format Painter</span></Btn>
          </div>
        </Row>
      </Group>

      <Group label="Font">
        <Row>
          <FontPicker current={f.family} extra={fonts.extra} recent={fonts.recent} loading={fonts.loading} canLoadAll={fonts.canLoadAll} onLoadAll={fonts.loadAll} onPick={act.font} />
          <SizeBox value={f.size} onPick={act.size} />
          <Btn title="Increase font size" onClick={() => act.grow(1)}><span className="text-[13px] font-bold">A<sup className="text-[8px]">▲</sup></span></Btn>
          <Btn title="Decrease font size" onClick={() => act.grow(-1)}><span className="text-[11px] font-bold">A<sup className="text-[8px]">▼</sup></span></Btn>
          <Menu title="Change case" trigger={<CaseSensitive className="w-4 h-4" />}>{CASES.map((c) => <Item key={c.id} onClick={() => act.changeCase(c.id)}>{c.label}</Item>)}</Menu>
          <Btn title="Clear all formatting" onClick={act.clear}><Eraser className="w-4 h-4" style={{ color: '#d6336c' }} /></Btn>
        </Row>
        <Row>
          <Btn title="Bold (Ctrl+B)" on={f.bold} onClick={() => act.cmd('bold')}><Bold className="w-3.5 h-3.5" /></Btn>
          <Btn title="Italic (Ctrl+I)" on={f.italic} onClick={() => act.cmd('italic')}><Italic className="w-3.5 h-3.5" /></Btn>
          <Btn title="Underline (Ctrl+U)" on={f.underline} onClick={() => act.cmd('underline')}><Underline className="w-3.5 h-3.5" /></Btn>
          <Btn title="Strikethrough" on={f.strike} onClick={() => act.cmd('strikeThrough')}><Strikethrough className="w-3.5 h-3.5" /></Btn>
          <Btn title="Subscript" on={f.sub} onClick={() => act.cmd('subscript')}><Subscript className="w-3.5 h-3.5" /></Btn>
          <Btn title="Superscript" on={f.sup} onClick={() => act.cmd('superscript')}><Superscript className="w-3.5 h-3.5" /></Btn>
          <ColorButton icon={Highlighter} title="Text highlight colour" color={act.colors.back} noneLabel="No colour" onPick={(c) => act.color('back', c)} />
          <ColorButton icon={LetterA} title="Font colour" color={act.colors.fore} noneLabel="Automatic (black)" onPick={(c) => act.color('fore', c)} />
        </Row>
      </Group>

      <Group label="Paragraph">
        <Row>
          <ListButton kind="ul" on={f.ul} current={f.ul ? f.listFormat : ''} onToggle={() => act.cmd('insertUnorderedList')} onPick={(id) => act.listFormat('ul', id)} />
          <ListButton kind="ol" on={f.ol} current={f.ol ? f.listFormat : ''} onToggle={() => act.cmd('insertOrderedList')} onPick={(id) => act.listFormat('ol', id)} />
          <Btn title="Decrease indent" onClick={() => act.cmd('outdent')}><IndentDecrease className="w-4 h-4" /></Btn>
          <Btn title="Increase indent" onClick={() => act.cmd('indent')}><IndentIncrease className="w-4 h-4" /></Btn>
          <Btn title="Show / hide paragraph marks" on={marks} onClick={act.marks}><Pilcrow className="w-4 h-4" /></Btn>
        </Row>
        <Row>
          <Btn title="Align left (Ctrl+L)" on={f.align === 'left'} onClick={() => act.align('left')}><AlignLeft className="w-4 h-4" /></Btn>
          <Btn title="Centre (Ctrl+E)" on={f.align === 'center'} onClick={() => act.align('center')}><AlignCenter className="w-4 h-4" /></Btn>
          <Btn title="Align right (Ctrl+R)" on={f.align === 'right'} onClick={() => act.align('right')}><AlignRight className="w-4 h-4" /></Btn>
          <Btn title="Justify (Ctrl+J)" on={f.align === 'justify'} onClick={() => act.align('justify')}><AlignJustify className="w-4 h-4" /></Btn>
          <Menu title={`Line spacing${lineLabel ? ` (${lineLabel})` : ''}`} trigger={<ArrowUpDown className="w-4 h-4" />}>
            {LINE_SPACINGS.map((n) => <Item key={n} active={Math.abs((f.line || 0) - n) < 0.03} onClick={() => act.line(n)}>{Number.isInteger(n) ? n.toFixed(1) : String(n)}</Item>)}
          </Menu>
          <ColorButton icon={PaintBucket} title="Shading (paragraph background)" color={act.colors.shade} noneLabel="No shading" onPick={act.shade} />
          <Btn title="Borders — box around the paragraph" onClick={act.border}><Square className="w-3.5 h-3.5" /></Btn>
        </Row>
      </Group>

      <Group label="Styles" className="tmw-styles !shrink flex-1 min-w-[150px] max-w-[640px]">
        <div className="flex gap-1 overflow-x-auto pb-1" role="listbox" aria-label="Styles">
          {BLOCK_STYLES.map((s) => (
            <button key={s.id} type="button" onMouseDown={stop} onClick={() => act.blockStyle(s)} title={s.label}
              className="shrink-0 w-[68px] h-[50px] px-1 border border-transparent hover:border-slate-300 hover:bg-white dark:hover:bg-slate-700 flex flex-col items-start justify-end text-left overflow-hidden">
              <span className="block max-w-full truncate leading-tight text-slate-900 dark:text-slate-100" style={{ fontSize: s.chip.fontSize, color: s.chip.color, letterSpacing: s.chip.letterSpacing }}>AaBbCcDd</span>
              <span className="text-[10.5px] text-slate-600 dark:text-slate-300 truncate max-w-full">{s.mark ? `${s.mark} ` : ''}{s.label}</span>
            </button>
          ))}
          {CHAR_STYLES.map((s) => (
            <button key={s.id} type="button" onMouseDown={stop} onClick={() => act.charStyle(s)} title={`${s.title} — select some words first`}
              className="shrink-0 w-[68px] h-[50px] px-1 border border-transparent hover:border-slate-300 hover:bg-white dark:hover:bg-slate-700 flex flex-col items-start justify-end text-left overflow-hidden">
              <span className="block max-w-full truncate leading-tight text-slate-900 dark:text-slate-100 text-[12px]" style={s.chip}>AaBbCcDd</span>
              <span className="text-[10.5px] text-slate-600 dark:text-slate-300 truncate max-w-full">{s.label}</span>
            </button>
          ))}
        </div>
      </Group>

      <Group label="Insert">
        <Row>
          <Menu title="Insert table" keepOpen trigger={<TableIcon className="w-4 h-4" />}>
            {(close) => (
              <div className="px-3 py-2 text-[12.5px] text-slate-700 dark:text-slate-200 w-[190px]">
                <label className="flex items-center justify-between gap-2 mb-1">Rows <input type="number" min={1} max={30} value={tbl.r} onChange={(e) => setTbl({ ...tbl, r: Math.max(1, Math.min(30, +e.target.value || 1)) })} className="w-16 h-7 px-1 border border-slate-300 bg-white dark:bg-slate-900" /></label>
                <label className="flex items-center justify-between gap-2 mb-2">Columns <input type="number" min={1} max={8} value={tbl.c} onChange={(e) => setTbl({ ...tbl, c: Math.max(1, Math.min(8, +e.target.value || 1)) })} className="w-16 h-7 px-1 border border-slate-300 bg-white dark:bg-slate-900" /></label>
                <button type="button" onMouseDown={stop} onClick={() => { act.table(tbl.r, tbl.c); close(); }} className="h-7 px-3 text-white text-[12px] font-semibold" style={{ background: NAVY }}>Insert</button>
              </div>
            )}
          </Menu>
          <Btn title="Page break" onClick={act.pageBreak}><SeparatorHorizontal className="w-4 h-4" /></Btn>
        </Row>
        <Row>
          <Btn title="Undo (Ctrl+Z)" onClick={() => act.cmd('undo')}><Undo2 className="w-4 h-4" /></Btn>
          <Btn title="Redo (Ctrl+Y)" onClick={() => act.cmd('redo')}><Redo2 className="w-4 h-4" /></Btn>
        </Row>
      </Group>

      <Group label="Editing">
        <Btn title="Find (Ctrl+F)" wide onClick={() => act.find(false)} className="!justify-start"><Search className="w-3.5 h-3.5" /><span className="tmw-label">Find</span></Btn>
        <Btn title="Replace (Ctrl+H)" wide onClick={() => act.find(true)} className="!justify-start"><Replace className="w-3.5 h-3.5" /><span className="tmw-label">Replace</span></Btn>
        <Btn title="Select all (Ctrl+A)" wide onClick={() => act.cmd('selectAll')} className="!justify-start"><MousePointer2 className="w-3.5 h-3.5" /><span className="tmw-label">Select</span></Btn>
      </Group>
    </div>
  );
}
