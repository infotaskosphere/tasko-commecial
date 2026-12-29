/** The last few turns answered by AI. Turns answered from the office's records are left out, question and answer. */
export const historyFor = (messages) =>
  messages.filter((m) => m.ai).slice(-8).map((m) => ({ role: m.role, content: String(m.content).slice(0, 4000) }));
