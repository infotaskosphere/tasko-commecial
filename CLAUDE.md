# OneNexa (Taskosphere) — notes for anyone changing this code

## Where pushes go
Push straight to `feature/master-console` (Railway deploys it to onenexa.in). Do not create other branches.

## Direction: the web app becomes desktop software
The next phase moves the whole web application into computer software (the Windows app in `dsc-agent/` grows into
it). Every change from now on should make that move easier, not harder:

- **Data that belongs to one office lives on that office's computer.** WhatsApp photos and files are already kept by
  the office computer (`Documents\OneNexa WhatsApp Media`); WhatsApp chat history older than 7 days is kept there too
  (`backend/desktop_wa_archive.py` with `dsc-agent/modules/waArchive.js`); the Documents Depot file list is next. Shared records (tasks, DSC Register, Document Register, clients, accounting) stay in MongoDB for now.
- **Logic the computer can do, the computer does.** The desktop app is the source of truth for what happens on that
  computer (DSCs plugged in, the shared folder, when it was turned on); the server records it and sends alerts.
- **Keep features self-contained.** One module per feature on each side (e.g. `backend/desktop_power_alerts.py` with
  `dsc-agent/modules/powerEvents.js`), plain JSON over `/api/desktop/...`, settings as one document per firm, no
  browser-only tricks. Such a module can later run inside the desktop software unchanged.
- **Mind the database size.** The Atlas free plan holds 512 MB in all. Never store large or ever-growing data
  (files, file lists, logs) in MongoDB without a cap; prefer the office computer.
- **No new desktop windows for setup.** First-run setup happens in OneNexa's own pop-up (`DesktopAppGate.jsx`).

## Release flow (commercial)
Make every update in the online version (this repository) first. Before it is released, check that it also works in
the desktop software (`onenexa_Offline-Software`, which loads this website): the screen at laptop size, downloads,
printing, sign-in, pop-ups and anything that uses the office computer, and run `npm test` there. Say what was and
was not checked on a real Windows or Mac computer.

## A desktop agent change is a software release
People update one thing: the OneNexa software. So every change in `dsc-agent/` is released as a new version of the
software too: bump `dsc-agent/package.json`, run `scripts/sync-agent.sh` in `onenexa_Offline-Software`, bump that
repository's version and publish its release together with the web deploy (`LATEST_AGENT` asks people to update as
soon as it is deployed). Update notices say "OneNexa software", never "agent".

**A published release is required.** Once a release's `latest.yml` is downloadable, older software on Windows cannot
punch in until it is updated (`backend/desktop_software_version.py`); publish only a release that is ready for
everyone. When `LATEST_AGENT` changes, set `AGENT_SHIPPED_IN` there to the software version that carries it.

## Checks before pushing
- Backend: `ENV_MODE=development python3 -m pytest -q -p no:cacheprovider -W ignore`
- Desktop app: `cd dsc-agent && node --test tests/*.test.js` (Windows-only tests run in the installer workflow)
- A change to the desktop app bumps `dsc-agent/package.json` (and both version lines in `package-lock.json`) so the
  installer is rebuilt and published as `agent-v<version>`.
