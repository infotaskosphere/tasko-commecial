import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowUpRight, BrainCircuit, CalendarClock, Check, CheckCheck, FileText, KeyRound, ListTodo,
  Loader2, Maximize2, Minimize2, Send, Sparkles, User, X
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { toast } from 'sonner';
import Markdown from '@/components/aiweave/Markdown';
import { pname } from '@/components/aiweave/shared';
import { describeFailure } from '@/components/aiweave/chatModel';
import { askAi, askRecords, decideCard } from '@/lib/aiSearchApi';
import { historyFor } from '@/lib/aiSearchHistory';
import '@/components/aiweave/aiweave.css';
import '@/ai-copilot-drawer.css';

const getTimeString = () => new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

// quick buttons: each asks something AI Search answers from the office's own records
const QUICK = [
  { label: 'My Tasks', icon: ListTodo, ask: 'show my pending tasks' },
  { label: 'Due This Week', icon: CalendarClock, ask: 'what is due this week' },
  { label: 'DSCs Expiring', icon: KeyRound, ask: 'which DSCs expire in the next 30 days' },
  { label: 'Unpaid', icon: FileText, ask: 'which invoices are unpaid' },
];

/** Something to be added or changed: nothing happens until Confirm is pressed. */
function ConfirmCard({ card, onDecide, isDark }) {
  const working = card.state === 'working';
  const line = isDark ? 'border-slate-700' : 'border-slate-200';
  return (
    <div className={`border mt-2 ${line} ${isDark ? 'bg-slate-800/90' : 'bg-white'}`} role="group" aria-label={card.title}>
      <div className={`border-b px-3 py-2 text-xs sm:text-sm font-bold ${line}`}>{card.title}</div>
      <dl className="grid grid-cols-[5.5rem_1fr] gap-x-3 gap-y-1.5 px-3 py-2.5 text-xs sm:text-[13px]">
        {card.summary.map(([label, value]) => (
          <React.Fragment key={label}>
            <dt className="text-slate-500 dark:text-slate-400">{label}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </React.Fragment>
        ))}
      </dl>
      <div className={`flex flex-wrap items-center gap-2 border-t px-3 py-2 ${line}`}>
        {card.state === 'pending' || working ? (
          <>
            <button type="button" disabled={working} onClick={() => onDecide(false)} className="inline-flex items-center gap-1.5 bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white px-3 py-1.5 text-xs font-semibold cursor-pointer">
              {working ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}Confirm
            </button>
            <button type="button" disabled={working} onClick={() => onDecide(true)} className={`border px-3 py-1.5 text-xs font-semibold disabled:opacity-40 cursor-pointer ${line}`}>Cancel</button>
          </>
        ) : (
          <span className="text-xs sm:text-[13px]" role="status">{card.result || 'Done.'}</span>
        )}
      </div>
    </div>
  );
}

export default function AICopilotDrawer({ isOpen, onClose, isDark, user }) {
  const firstName = user?.full_name?.split(' ')[0] || 'there';
  const initialTime = useRef(getTimeString()).current;
  const navigate = useNavigate();

  const [messages, setMessages] = useState([{ id: 'welcome', role: 'assistant', time: initialTime, type: 'greeting' }]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [isExpanded, setIsExpanded] = useState(false);
  const scrollRef = useRef(null);
  const messagesContainerRef = useRef(null);
  const requestControllerRef = useRef(null);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const container = messagesContainerRef.current;
    if (container) container.scrollTo({ top: container.scrollHeight, behavior: "auto" });
  }, [messages, loading]);

  const handleClose = useCallback(() => {
    requestControllerRef.current?.abort();
    requestControllerRef.current = null;
    setLoading(false);
    onCloseRef.current?.();
  }, []);

  useEffect(() => {
    if (!isOpen) {
      requestControllerRef.current?.abort();
      requestControllerRef.current = null;
      setLoading(false);
      return undefined;
    }
    const handleEscape = (event) => {
      if (event.key === "Escape") handleClose();
    };
    window.addEventListener("keydown", handleEscape);
    return () => {
      window.removeEventListener("keydown", handleEscape);
      requestControllerRef.current?.abort();
      requestControllerRef.current = null;
    };
  }, [isOpen, handleClose]);

  const patch = (id, change) => setMessages((list) => list.map((m) => (m.id === id ? { ...m, ...change(m) } : m)));

  const handleSend = async (e, directText) => {
    if (e) e.preventDefault();
    const text = (directText || input).trim();
    if (!text || loading) return;

    const userId = `user-${Date.now()}`;
    const earlier = historyFor(messages);
    setInput('');
    setMessages((list) => [...list, { id: userId, role: 'user', time: getTimeString(), content: text }]);
    setLoading(true);
    const controller = new AbortController();
    requestControllerRef.current = controller;
    const say = (reply) => setMessages((list) => [...list, { role: 'assistant', time: getTimeString(), ...reply }]);

    try {
      // 1. Is it about this office's records? OneNexa answers that itself.
      const found = text.length <= 2000 ? await askRecords(text, controller.signal) : null;
      if (controller.signal.aborted) return;
      if (found?.handled) {
        say(found.reply);
        return;
      }
      // 2. Anything else goes to an AI model through AIWeave: the words typed here, never the records.
      const answer = await askAi(earlier, text, controller.signal);
      if (controller.signal.aborted) return;
      patch(userId, () => ({ ai: true }));
      say({ id: `bot-${Date.now()}`, ai: true, content: answer.content, provider: answer.provider });
    } catch (error) {
      if (controller.signal.aborted || error?.name === 'AbortError' || error?.code === 'ERR_CANCELED') return;
      say({ id: `bot-${Date.now()}`, content: describeFailure(error) });
    } finally {
      if (requestControllerRef.current === controller) {
        requestControllerRef.current = null;
        setLoading(false);
      }
    }
  };

  const decide = async (message, cancel) => {
    const card = (change) => patch(message.id, (m) => ({ proposal: { ...m.proposal, ...change } }));
    card({ state: 'working' });
    try {
      const done = await decideCard(message.proposal.id, cancel);
      card({ state: done.state, result: done.result });
    } catch (error) {
      const detail = error?.response?.data?.detail;
      const status = error?.response?.status;
      if (status === 409 || status === 404) card({ state: 'done', result: detail });
      else card({ state: 'pending' });
      toast.error(typeof detail === 'string' ? detail : 'That could not be done. Please try again.');
    }
  };

  const openPage = (path) => {
    handleClose();
    navigate(path);
  };

  // AnimatePresence keeps the drawer mounted while it slides out (it used to vanish
  // instantly because the component returned null), and the component itself stays
  // mounted so the conversation survives closing.
  return (
    <AnimatePresence>
    {isOpen && (
    <div key="ai-drawer" id="ai-search-drawer" data-ai-drawer="true" className="pointer-events-none fixed inset-0 z-[250] flex justify-end">
      {/* Visual scrim only: underlying module navigation stays clickable.
          No backdrop-blur: blurring the whole page on every animation frame was the main cause of the stutter. */}
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        transition={{ duration: 0.18 }}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-slate-900/25"
      />

      {/* Drawer Container (Strict zero curve) */}
      <motion.div
        initial={{ x: '100%' }}
        animate={{ x: 0 }}
        exit={{ x: '100%' }}
        transition={{ type: 'tween', ease: [0.22, 1, 0.36, 1], duration: 0.28 }}
        style={{ willChange: 'transform' }}
        className={`pointer-events-auto relative h-full flex flex-col border-l shadow-2xl transition-[max-width] duration-300 ease-in-out ${
          isExpanded ? 'w-full max-w-[720px]' : 'w-full max-w-[490px]'
        } ${isDark ? 'bg-slate-900 border-slate-800 text-slate-100' : 'bg-white border-slate-200 text-slate-800'}`}
      >
        {/* Header */}
        <div
          className="p-4 px-5 border-b flex items-center justify-between flex-shrink-0"
          style={{ borderColor: isDark ? '#1e293b' : '#f1f5f9' }}
        >
          <div className="flex items-center gap-3">
            <div className="ai-header-icon w-8 h-8 flex items-center justify-center bg-blue-50 dark:bg-blue-950/60 border border-blue-100 dark:border-blue-900/50 text-blue-600 dark:text-blue-400 shadow-sm">
              <BrainCircuit className="h-5 w-5" strokeWidth={2.2} />
            </div>
            <div>
              <h3 className={`font-bold text-sm tracking-tight ${isDark ? 'text-slate-100' : 'text-slate-900'}`}>
                AI Search
              </h3>
              <p className="text-[11px] font-semibold text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5 mt-0.5">
                <span className="w-2 h-2 bg-emerald-500 inline-block" /> Workspace Active
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setIsExpanded(prev => !prev)}
              className="p-2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
              title={isExpanded ? 'Collapse Drawer' : 'Expand Drawer'}
            >
              {isExpanded ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
            </button>
            <button
              type="button"
              onClick={handleClose}
              className="p-2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
              title="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Message Area */}
        <div ref={messagesContainerRef} className="flex-1 overflow-y-auto p-4 px-5 space-y-5 slim-scroll">
          {messages.map((m) => {
            const isUser = m.role === 'user';

            if (isUser) {
              return (
                <div key={m.id} className="flex flex-col items-end max-w-[85%] ml-auto">
                  <div className="flex items-end gap-2.5">
                    <div
                      className={`ai-user-bubble p-3 px-4 text-xs sm:text-sm font-medium shadow-sm leading-relaxed border ${
                        isDark
                          ? 'bg-blue-950/80 border-blue-900/70 text-blue-100'
                          : 'bg-[#EEF4FF] border-blue-100/90 text-blue-950'
                      }`}
                    >
                      {m.content}
                    </div>
                    <div className="ai-user-avatar w-8 h-8 bg-blue-600 text-white flex items-center justify-center flex-shrink-0 shadow-sm">
                      <User className="h-4 w-4" />
                    </div>
                  </div>
                  <div className="text-[10px] text-slate-400 font-medium flex items-center gap-1 mt-1 pr-10">
                    <span>{m.time}</span>
                    <CheckCheck className="h-3 w-3 text-blue-500" />
                  </div>
                </div>
              );
            }

            return (
              <div key={m.id} className="flex items-start gap-3 max-w-[96%] mr-auto">
                <div className="ai-bot-avatar w-8 h-8 bg-blue-50 dark:bg-blue-900/40 border border-blue-100 dark:border-blue-800 flex items-center justify-center text-blue-600 dark:text-blue-400 flex-shrink-0 mt-0.5 shadow-xs">
                  <Sparkles className="h-4 w-4 fill-blue-500/20" />
                </div>

                <div className="flex-1 min-w-0">
                  <div
                    className={`ai-bot-bubble p-4 text-xs sm:text-sm leading-relaxed border shadow-xs ${
                      isDark ? 'bg-slate-800/80 border-slate-700/60 text-slate-200' : 'bg-[#F8FAFC] border-slate-200/80 text-slate-800'
                    }`}
                  >
                    {m.type === 'greeting' ? (
                      <>
                        <p className="font-semibold text-slate-900 dark:text-white">Hi {firstName} 👋</p>
                        <p className="mt-1 text-slate-700 dark:text-slate-300">
                          I'm AI Search.{' '}
                          <strong className="font-bold text-slate-900 dark:text-white">
                            Ask about tasks, due dates, DSCs, clients, leads and invoices, or tell me to add a task.
                          </strong>{' '}
                          I ask before changing anything.
                        </p>
                      </>
                    ) : (
                      <Markdown text={m.content} />
                    )}
                    {m.proposal && <ConfirmCard card={m.proposal} isDark={isDark} onDecide={(cancel) => decide(m, cancel)} />}
                    {m.link && (
                      <button type="button" onClick={() => openPage(m.link.path)} className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-blue-600 dark:text-blue-400 hover:underline cursor-pointer">
                        {m.link.label}<ArrowUpRight className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>

                  <div className="text-[10px] text-slate-400 dark:text-slate-500 font-medium mt-1 ml-1">
                    {m.time}
                    {m.office && ' · From your records, not sent to any AI'}
                    {m.provider && ` · AI answer from ${pname(m.provider)}`}
                  </div>
                </div>
              </div>
            );
          })}

          {loading && (
            <div className="flex items-center gap-3 text-slate-400 text-xs font-semibold py-2">
              <div className="ai-bot-avatar w-8 h-8 bg-blue-50 dark:bg-blue-900/40 border border-blue-100 dark:border-blue-800 flex items-center justify-center text-blue-600 dark:text-blue-400">
                <Loader2 className="h-4 w-4 animate-spin" />
              </div>
              <span>Looking…</span>
            </div>
          )}

          <div ref={scrollRef} />
        </div>

        {/* Suggestion Tabs (Strict zero curve rectangular buttons) */}
        <div
          className="p-3 px-4 border-t flex flex-wrap items-center gap-1.5"
          style={{ borderColor: isDark ? '#1e293b' : '#f1f5f9' }}
        >
          {QUICK.map(({ label, icon: Icon, ask }) => (
            <button
              key={label}
              type="button"
              onClick={() => handleSend(null, ask)}
              className={`ai-pill-btn px-2.5 py-1.5 text-xs font-semibold border transition-all flex items-center gap-1.5 cursor-pointer whitespace-nowrap shadow-xs ${
                isDark ? 'border-blue-900/80 bg-slate-900 text-blue-400 hover:bg-blue-950/60' : 'border-blue-200 bg-white text-blue-600 hover:bg-blue-50/80'
              }`}
            >
              <Icon className="h-3.5 w-3.5 text-blue-500" />
              {label}
            </button>
          ))}
        </div>

        {/* Bottom Input Area (Strict zero curve rectangular input + send button) */}
        <form
          onSubmit={handleSend}
          className="p-3 px-5 border-t"
          style={{ borderColor: isDark ? '#1e293b' : '#f1f5f9' }}
        >
          <div
            className={`ai-input-pill flex items-center border p-1.5 pl-4 gap-2 transition-all shadow-xs ${
              isDark
                ? 'bg-slate-950 border-slate-700/80 focus-within:ring-2 focus-within:ring-blue-500/20 focus-within:border-blue-500'
                : 'bg-white border-slate-200 focus-within:ring-2 focus-within:ring-blue-500/20 focus-within:border-blue-500'
            }`}
          >
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask about your records, or anything else..."
              className="flex-1 bg-transparent border-none outline-none text-xs sm:text-sm text-slate-800 dark:text-slate-100 placeholder:text-slate-400"
            />
            {loading ? (
              <button
                type="button"
                onClick={() => {
                  requestControllerRef.current?.abort();
                  requestControllerRef.current = null;
                  setLoading(false);
                }}
                className="ai-send-btn w-9 h-9 bg-rose-600 hover:bg-rose-700 text-white flex items-center justify-center shadow-md transition-all cursor-pointer flex-shrink-0"
                title="Stop AI response"
                aria-label="Stop AI response"
              >
                <X className="h-4 w-4" />
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                className="ai-send-btn w-9 h-9 bg-blue-600 hover:bg-blue-700 active:scale-95 disabled:opacity-40 disabled:scale-100 text-white flex items-center justify-center shadow-md transition-all cursor-pointer flex-shrink-0"
                title="Send message"
              >
                <Send className="h-4 w-4" />
              </button>
            )}
          </div>
        </form>
      </motion.div>
    </div>
    )}
    </AnimatePresence>
  );
}
