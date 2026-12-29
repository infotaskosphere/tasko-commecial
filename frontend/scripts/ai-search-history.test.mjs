// Run with: node --test frontend/scripts/ai-search-history.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { historyFor } from "../src/lib/aiSearchHistory.js";

test("answers from the office's records, and the questions that asked for them, are never sent to a model", () => {
  const sent = historyFor([
    { role: "assistant", type: "greeting" },
    { role: "user", content: "phone number of Sample Traders" },
    { role: "assistant", office: true, content: "Sample Traders: 98000 00000" },
    { role: "user", content: "what is input tax credit?", ai: true },
    { role: "assistant", content: "Credit for tax paid on purchases.", ai: true },
  ]);
  assert.deepEqual(sent.map((m) => m.role), ["user", "assistant"]);
  assert.ok(!JSON.stringify(sent).includes("Sample Traders"));
});
