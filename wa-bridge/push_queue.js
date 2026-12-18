/**
 * A small first-in-first-out queue that runs at most `concurrency` jobs at once, with a short pause after each.
 *
 * The bridge uses it for the big pushes to the backend (chat history, groups, contact names). When a number is first
 * linked WhatsApp sends its whole history in a dozen or more pieces at once; sending every piece to the backend at
 * the same moment swamped it, and every page of the app slowed down or failed. Through this queue the backend
 * receives one big push at a time, and the pause between them leaves room for what people are doing on screen.
 */
function createQueue({ concurrency = 1, gapMs = 0, maxQueued = Infinity } = {}) {
  let active = 0;
  const waiting = [];
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function pump() {
    while (active < concurrency && waiting.length > 0) {
      const job = waiting.shift();
      active++;
      Promise.resolve()
        .then(job.fn)
        .then(job.resolve, job.reject)
        .then(async () => {
          if (gapMs > 0) await sleep(gapMs);
        })
        .then(() => {
          active--;
          pump();
        });
    }
  }

  /** Run `fn` when its turn comes. Resolves or rejects with what `fn` does. Rejects with code QUEUE_FULL if too many wait. */
  function run(fn) {
    return new Promise((resolve, reject) => {
      if (waiting.length >= maxQueued) {
        const err = new Error(`push queue is full (${maxQueued} waiting)`);
        err.code = "QUEUE_FULL";
        reject(err);
        return;
      }
      waiting.push({ fn, resolve, reject });
      pump();
    });
  }

  return { run, size: () => waiting.length, running: () => active };
}

module.exports = { createQueue };
