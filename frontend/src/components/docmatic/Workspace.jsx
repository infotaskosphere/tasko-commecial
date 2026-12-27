// One tool at work: add files, set it up, run it, download what comes back.
import React, { useRef, useState } from 'react';
import { ArrowDown, ArrowLeft, ArrowUp, CheckCircle2, Download, FileArchive, HardDrive, Info, Loader2, Upload, X } from 'lucide-react';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import { downloadOne, downloadZip, extOf, run, size, why } from './client';
import Editor, { marks } from './Editor';
import FillForm from './FillForm';
import { Organiser, PagePicker } from './Pages';
import Settings, { defaults, prepare } from './Settings';
import Steps from './Steps';

const EDITOR = new Set(['edit', 'sign', 'redact', 'crop', 'forms']);
const PICK = new Set(['remove', 'extract']);
const VIEW = new Set(['split']);
const AI = new Set(['summary', 'translate']);
const WORD = new Set(['.doc', '.docx']);
const ACTION = {
  merge: 'Merge', split: 'Split PDF', remove: 'Remove pages', extract: 'Extract pages', organise: 'Make the new PDF', scan: 'Make PDF',
  compare: 'Compare', redact: 'Redact', sign: 'Sign PDF', edit: 'Save changes', forms: 'Save the form', workflow: 'Run the workflow',
  summary: 'Summarise', translate: 'Translate',
};

export default function Workspace({ tool, onBack, isDark }) {
  const s = styles(isDark);
  const [files, setFiles] = useState([]);
  const [values, setValues] = useState(() => defaults(tool.key));
  const [download, setDownload] = useState('each');
  const [state, setState] = useState({ busy: false, sent: 0, error: '', result: null });
  const [selected, setSelected] = useState({});          // turns of single pages
  const [plan, setPlan] = useState([]);
  const [items, setItems] = useState([]);
  const [pictures, setPictures] = useState({});
  const [fill, setFill] = useState({});
  const [flatten, setFlatten] = useState(false);
  const [words, setWords] = useState('');
  const [steps, setSteps] = useState([]);
  const started = useRef(false);
  const Icon = tool.icon;
  const limit = tool.one ? 1 : tool.key === 'compare' ? 2 : 30;

  const reset = () => { setSelected({}); setPlan([]); setItems([]); setPictures({}); setFill({}); setState((x) => ({ ...x, error: '', result: null })); };
  const add = (list) => {
    const accepted = tool.accept.split(',');
    const chosen = Array.from(list);
    const good = chosen.filter((f) => accepted.includes(extOf(f.name)));
    setState((x) => ({ ...x, result: null, error: good.length < chosen.length ? `${tool.name} takes ${accepted.join(', ')} files. Others were left out.` : '' }));
    if (!good.length) return;
    if (tool.one) { setItems([]); setPictures({}); setFill({}); setFiles([good[0]]); return; }
    setFiles((all) => [...all, ...good].slice(0, limit));
    setSelected({});
  };
  const move = (i, by) => { setSelected({}); setFiles((all) => { const next = [...all]; const [f] = next.splice(i, 1); next.splice(i + by, 0, f); return next; }); };
  const drop = (i) => { reset(); setFiles((all) => all.filter((_, j) => j !== i)); };

  const exts = files.map((f) => extOf(f.name));
  const merging = tool.key === 'merge';
  const pdfOut = tool.out === 'pdf';
  const single = tool.one || tool.key === 'organise' || tool.key === 'compare';
  const choices = merging ? [['pdf', 'One merged PDF'], ['word', 'One merged Word']]
    : single ? []
      : [['each', 'Each file separately'], ['zip', 'All of them in one ZIP'],
        ...(pdfOut && !['unlock', 'protect'].includes(tool.key) ? [['pdf', 'One merged PDF']] : []),
        ...(((pdfOut && !['unlock', 'protect'].includes(tool.key)) || tool.key === 'pdfword') ? [['word', 'One merged Word']] : [])];
  const picked = choices.some(([k]) => k === download) ? download : choices[0]?.[0] || 'each';
  const needed = merging || tool.key === 'compare' ? 2 : tool.key === 'html' ? 0 : 1;
  const enough = files.length >= needed && (tool.key !== 'html' || files.length || String(values.url || '').trim());

  const request = () => {
    const made = prepare(tool.key, values, { files: files.length });
    if (made.error) return made;
    const options = made.options;
    const extras = [];
    if (tool.key === 'watermark' && values.image) extras.push(new File([values.image], `image${extOf(values.image.name)}`, { type: values.image.type }));
    if (tool.key === 'rotate' && Object.keys(selected).length) options.turns = selected;
    if (tool.key === 'organise') {
      if (!plan.length) return { error: 'Arrange at least one page.' };
      options.plan = plan.map(({ file, page, rotate, blank }) => (blank ? { blank: true, rotate } : { file, page, rotate }));
    }
    if (tool.key === 'edit' || tool.key === 'sign') {
      const m = marks(tool.key, items, pictures);
      if (!m.items.length) return { error: tool.key === 'sign' ? 'Place your signature on the page first.' : 'Add something to the page first.' };
      options.items = m.items;
      extras.push(...m.extras);
    }
    if (tool.key === 'redact') {
      options.words = words.split(/[\n,;]/).map((w) => w.trim()).filter(Boolean);
      options.areas = marks('redact', items, pictures).areas;
      if (!options.words.length && !options.areas.length) return { error: 'Draw a box over what to remove, or type the words to black out.' };
    }
    if (tool.key === 'crop') {
      if (!items.length) return { error: 'Drag a box over the part of the page to keep.' };
      const { x, y, w, h } = items[0];
      options.box = { x, y, w, h };
    }
    if (tool.key === 'forms') {
      options.values = fill;
      options.new = marks('forms', items, pictures).new;
      options.flatten = flatten;
      if (!Object.keys(fill).length && !options.new.length && !flatten) return { error: 'Fill in a field, or add one.' };
    }
    if (tool.key === 'workflow') {
      if (!steps.length) return { error: 'Add at least one step.' };
      const list = [];
      for (const step of steps) {
        const one = prepare(step.tool, step.values);
        if (one.error) return { error: `Step ${list.length + 1}: ${one.error}` };
        if (step.tool === 'watermark' && step.values.image) extras.push(new File([step.values.image], `image${extOf(step.values.image.name)}`));
        list.push({ tool: step.tool, options: one.options });
      }
      options.steps = list;
    }
    return { options, extras };
  };

  const get = async (job, file) => {
    try { await downloadOne(job, file); } catch (e) { const error = await why(e); setState((x) => ({ ...x, error })); }
  };
  const zip = async (job) => {
    try { await downloadZip(job, tool.name); } catch (e) { const error = await why(e); setState((x) => ({ ...x, error })); }
  };

  const go = async () => {
    if (started.current) return;
    const made = request();
    if (made.error) { setState((x) => ({ ...x, error: made.error, result: null })); return; }
    started.current = true;
    setState({ busy: true, sent: 0, error: '', result: null });
    try {
      const result = await run({
        tool: tool.key, options: made.options, extras: made.extras, files, download: picked === 'zip' ? 'each' : picked,
        onProgress: (sent) => setState((x) => ({ ...x, sent })),
      });
      setState({ busy: false, sent: 1, error: '', result });
      if (picked === 'zip' && result.files.length > 1) await zip(result.job);
      else if (result.files.length <= 10) {
        for (const file of result.files) await get(result.job, file);        // each on its own, named like its upload
      }
    } catch (e) {
      setState({ busy: false, sent: 0, error: await why(e), result: null });
    }
    started.current = false;
  };

  const result = state.result;
  return (
    <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_320px] mb-8">
      <div className={`border min-w-0 ${s.card}`}>
        <div className={`flex flex-wrap items-center gap-2 p-2 border-b ${s.line}`}>
          <button type="button" className={s.btn} onClick={onBack}><ArrowLeft className="w-3.5 h-3.5" />All tools</button>
          <span className="w-8 h-8 flex items-center justify-center text-white" style={{ background: NAVY }}><Icon className="w-4 h-4" /></span>
          <span className={`text-[14px] font-bold mr-auto ${s.text}`}>{tool.name}</span>
          {!!files.length && <button type="button" className={s.btn} onClick={() => { reset(); setFiles([]); }}>Clear</button>}
        </div>
        <label className={`m-2 flex flex-col items-center justify-center gap-1 border-2 border-dashed cursor-pointer ${files.length ? 'py-2' : 'py-12'} ${s.line} ${s.soft}`}
          onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); add(e.dataTransfer.files); }}>
          <Upload className="w-5 h-5" style={{ color: NAVY }} />
          <span className={`text-[13px] font-semibold ${s.text}`}>{!files.length ? 'Choose files or drop them here' : tool.one ? 'Choose a different file' : 'Add more files'}</span>
          <span className={`text-[11.5px] ${s.muted}`}>
            {tool.accept.replace(/\./g, '').toUpperCase().split(',').join(', ')}{tool.key === 'compare' ? ' · the older file first, then the newer one' : ''}
          </span>
          <input type="file" multiple={!tool.one} accept={tool.accept} className="hidden" data-testid="docmatic-files" onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
        </label>
        {!!files.length && (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse">
              <tbody>
                {files.map((f, i) => (
                  <tr key={`${f.name}-${f.lastModified}-${i}`} className={`border-t ${s.line} text-[12.5px] ${s.text}`}>
                    <td className={`px-2.5 py-1 w-8 ${s.muted}`}>{i + 1}</td>
                    <td className="px-2.5 py-1 font-semibold w-full [overflow-wrap:anywhere]">{f.name}</td>
                    <td className={`px-2.5 py-1 whitespace-nowrap ${s.muted}`}>{size(f.size)}</td>
                    <td className="px-2.5 py-1 whitespace-nowrap text-right">
                      {limit > 1 && (
                        <>
                          <button type="button" className="p-1 disabled:opacity-30" aria-label={`Move ${f.name} up`} disabled={!i} onClick={() => move(i, -1)}><ArrowUp className="w-3.5 h-3.5" /></button>
                          <button type="button" className="p-1 disabled:opacity-30" aria-label={`Move ${f.name} down`} disabled={i === files.length - 1} onClick={() => move(i, 1)}><ArrowDown className="w-3.5 h-3.5" /></button>
                        </>
                      )}
                      <button type="button" className="p-1" aria-label={`Remove ${f.name}`} onClick={() => drop(i)}><X className="w-3.5 h-3.5" /></button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {tool.key === 'workflow' && <Steps steps={steps} onSteps={setSteps} s={s} />}
        {!!files.length && PICK.has(tool.key) && (
          <PagePicker file={files[0]} mode="pick" selected={values.pages} onSelect={(pages) => setValues((v) => ({ ...v, pages }))} s={s} />
        )}
        {!!files.length && VIEW.has(tool.key) && <PagePicker file={files[0]} mode="view" s={s} />}
        {!!files.length && tool.key === 'rotate' && <PagePicker file={files[0]} mode="turn" turns={selected} onTurns={setSelected} s={s} />}
        {!!files.length && tool.key === 'organise' && <Organiser files={files} plan={plan} onPlan={setPlan} s={s} />}
        {!!files.length && tool.key === 'forms' && (
          <FillForm file={files[0]} values={fill} onValues={setFill} s={s}
            onSuggest={(blanks) => setItems(blanks.map((b, i) => ({ id: `b${i}`, type: 'field', field: b.type, page: b.page, x: b.x, y: b.y, w: b.w, h: b.h, name: '', options: '' })))} />
        )}
        {!!files.length && EDITOR.has(tool.key) && (
          <Editor key={`${tool.key}-${files[0].name}-${files[0].lastModified}`} tool={tool.key} file={files[0]} items={items} onItems={setItems}
            pictures={pictures} onPictures={setPictures} s={s} />
        )}
      </div>

      <div className={`border self-start lg:sticky lg:top-2 ${s.card}`}>
        <Settings tool={tool.key} values={values} onChange={setValues} s={s} />
        {tool.key === 'redact' && (
          <label className={`block p-2.5 border-b ${s.line}`}>
            <span className={`block text-[11.5px] font-semibold mb-0.5 ${s.muted}`}>Words to black out everywhere (one on each line)</span>
            <textarea rows={3} aria-label="Words to black out everywhere" className={`${s.input} !h-auto py-1`} value={words} onChange={(e) => setWords(e.target.value)} />
          </label>
        )}
        {tool.key === 'forms' && (
          <label className={`flex items-center gap-2 p-2.5 border-b text-[12.5px] ${s.line} ${s.text}`}>
            <input type="checkbox" aria-label="Fix the answers in place" checked={flatten} onChange={(e) => setFlatten(e.target.checked)} />Fix the answers in place (no longer editable)
          </label>
        )}
        <div className="p-2.5 space-y-1.5">
          {!!choices.length && (
            <fieldset className="space-y-1.5">
              <legend className={`text-[11px] font-semibold uppercase mb-1.5 ${s.muted}`}>Download as</legend>
              {choices.map(([k, label]) => (
                <label key={k} className={`flex items-center gap-2 px-2 h-8 border text-[12.5px] cursor-pointer ${picked === k ? 'font-semibold' : ''} ${s.text} ${picked === k ? s.soft : ''} ${s.line}`} style={picked === k ? { borderColor: NAVY } : undefined}>
                  <input type="radio" name="download-as" aria-label={label} checked={picked === k} onChange={() => setDownload(k)} />{label}
                </label>
              ))}
              {merging && exts.some((e) => !WORD.has(e)) && picked === 'word' && <p className={`text-[11.5px] ${s.muted}`}>PDF pages are turned into Word first, so their layout is close, not exact.</p>}
            </fieldset>
          )}
          {AI.has(tool.key) && (
            <p className={`flex items-start gap-1.5 text-[11.5px] ${s.muted}`}><Info className="w-3.5 h-3.5 shrink-0 mt-0.5" />The words of your document are sent to the AI service (Groq) to do this.</p>
          )}
          <button type="button" className={`${s.primary} w-full !h-9`} style={{ background: NAVY }} disabled={state.busy || !enough} onClick={go}>
            {state.busy && <Loader2 className="w-4 h-4 animate-spin" />}
            {state.busy ? (state.sent < 1 ? `Uploading ${Math.round(state.sent * 100)}%` : 'Working…') : (ACTION[tool.key] || tool.name)}
          </button>
          {state.error && <p role="alert" className="text-[12px] font-semibold text-red-600">{state.error}</p>}
          <p className={`flex items-start gap-1.5 pt-1 text-[11.5px] ${s.muted}`}><HardDrive className="w-3.5 h-3.5 shrink-0 mt-0.5" />A copy is kept on the super admin’s computer, not in the database.</p>
        </div>

        {result && (
          <div className={`border-t p-2.5 space-y-1.5 ${s.line}`} data-testid="docmatic-result">
            <p className="flex items-center gap-1.5 text-[12.5px] font-bold text-emerald-700"><CheckCircle2 className="w-4 h-4" />Ready: {result.files.length} {result.files.length === 1 ? 'file' : 'files'}</p>
            <ul className="max-h-56 overflow-y-auto space-y-1">
              {result.files.map((f) => (
                <li key={f.i} className={`flex items-center gap-2 border px-2 py-1 ${s.line}`}>
                  <span className={`min-w-0 flex-1 text-[12px] font-semibold [overflow-wrap:anywhere] ${s.text}`}>{f.name}<span className={`block text-[11px] font-normal ${s.muted}`}>{size(f.size)}</span></span>
                  <button type="button" className={s.btn} aria-label={`Download ${f.name}`} onClick={() => get(result.job, f)}><Download className="w-3.5 h-3.5" /></button>
                </li>
              ))}
            </ul>
            {result.files.length > 1 && <button type="button" className={`${s.btn} w-full`} onClick={() => zip(result.job)}><FileArchive className="w-3.5 h-3.5" />Download all in one ZIP</button>}
            {result.notes.map((n) => <p key={n} className={`text-[11.5px] ${s.muted}`}>{n}</p>)}
            {result.text && (
              <div className={`border p-2 max-h-72 overflow-y-auto whitespace-pre-wrap text-[12px] ${s.line} ${s.text}`}>{result.text}</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

