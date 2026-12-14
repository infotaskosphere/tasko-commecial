// Smart tidy-up for dictation (free, rule-based): removes fillers, applies spoken commands, fixes spacing/capitals.
const FILLERS = /\b(?:um+|uh+|er+|erm|hmm+|you know|i mean)\b[,]?\s*/gi;
const CMDS = [[/\b(?:new paragraph)\b/gi, '\n\n'], [/\b(?:new line|next line)\b/gi, '\n'], [/\b(?:full stop|period)\b/gi, '.'], [/\bcomma\b/gi, ','],
  [/\b(?:question mark)\b/gi, '?'], [/\b(?:exclamation (?:mark|point))\b/gi, '!']];

export function smartClean(raw, replacements = []) {
  let t = String(raw || '');
  t = t.replace(FILLERS, '');
  // "scratch that" / "delete that" removes the sentence just before it
  for (let i = 0; i < 5 && /\b(?:delete that|scratch that)\b/i.test(t); i++) {
    t = /[.!?]\s*(?:actually,?\s+)?\b(?:delete that|scratch that)\b/i.test(t)
      ? t.replace(/[^.!?\n]*[.!?]\s*(?:actually,?\s+)?\b(?:delete that|scratch that)\b[.,]?\s*/i, ' ')
      : t.replace(/\b(?:delete that|scratch that)\b[.,]?\s*/i, '');
  }
  CMDS.forEach(([re, to]) => { t = t.replace(re, to); });
  t = t.replace(/\s+([,.!?])/g, '$1').replace(/[ \t]{2,}/g, ' ').replace(/ *\n */g, '\n').trim();
  t = t.replace(/(^|[.!?]\s+|\n)([a-z])/g, (_, a, b) => a + b.toUpperCase());
  replacements.forEach(({ heard_as: h, term }) => { if (h && term) t = t.replace(new RegExp(`(?<!\\w)${h.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?!\\w)`, 'gi'), term); });
  return t;
}
