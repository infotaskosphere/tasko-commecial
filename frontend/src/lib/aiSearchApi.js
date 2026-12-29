// AI Search: questions about this office's records are answered by OneNexa; other questions go to AIWeave's router.
import api from "@/lib/api";
import { executeOmni } from "@/lib/aiweaveApi";

const ABOUT = "You are AI Search inside OneNexa, the software of an Indian professional-services office. "
  + "You cannot see the office's records: never invent figures, statuses, dates or names from them. "
  + "If asked about their data, say which OneNexa page to open. Answer briefly and in plain words.";

export const askRecords = async (message, signal) =>
  (await api.post("/v2/copilot/office/ask", { message }, { signal, timeout: 90000, _silent: true })).data;

export const decideCard = async (cardId, cancel) =>
  (await api.post("/v2/copilot/office/confirm", { card_id: cardId, cancel })).data;

export const askAi = (history, text, signal) =>
  executeOmni(
    { messages: [{ role: "system", content: ABOUT }, ...history, { role: "user", content: text }], task_type: "chat", stream: false },
    { signal, timeout: 90000, _silent: true },
  );
