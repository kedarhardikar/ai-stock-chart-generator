# 13. The React UI

**Milestone:** M7   **Date:** 2026-11-27   **Status:** Done

## Goal
A real chat screen in the browser: ask a question, watch the team work step by step, read the answer as
it is written, see charts drawn inside the chat, and switch between saved chats. Light and dark mode,
works at phone width.

## What was built
Everything lives in `web/` (Vite + React 19 + TypeScript 7 + Tailwind CSS 4).

| File | What it does |
|---|---|
| `web/src/api.ts` | **every** call to the backend, in one place |
| `web/src/sse.ts` | reads the Server-Sent Events stream of a POST request (`SseParser`, `readEvents`) |
| `web/src/chatState.ts` | the chat's state + one pure function (`chatReducer`) that applies each event |
| `web/src/useChat.ts` | the one hook that connects the screen to the backend (send, new chat, open, summarise) |
| `web/src/App.tsx` | the layout: sidebar + chat |
| `components/ThreadSidebar.tsx` | New chat + saved chats (titled by their first question) |
| `components/ChatWindow.tsx` | header (model name, **Summarize now**), example questions, messages, question box |
| `components/MessageView.tsx` | one message: Markdown answer (tables!), steps, charts, errors |
| `components/StepList.tsx` | the team's steps as coloured badges: live while answering, then folded into "N steps" |
| `components/ChartCard.tsx` | fetches the chart's Plotly JSON and draws it; "Open full chart ↗" link |
| `web/install-deps.mjs` | installs the npm packages **outside OneDrive** and links them in (see below) |
| `web/vite.config.ts` | dev server on port 5173, forwards API paths to port 8000, test settings |

Backend change: the API now removes the "Chart (open in a browser): D:\..." lines from answers
(`strip_chart_links` in `team.py`). The UI draws charts itself, and a browser can't open `D:\` paths.
The terminal chat still shows them.

Tests: 29 Vitest tests in 5 files (`sse`, `chatState`, `api`, `components`, `App`); Python 157 unit tests.

```
 user types ─▶ useChat.send ─▶ api.chat (POST, fetch) ─▶ readEvents (sse.ts) ─┐
                                                                              │ one event at a time
 screen ◀── React re-renders ◀── chatReducer(state, event) (chatState.ts) ◀───┘
```

## How to run / verify
Once, to install the frontend packages (about 30 seconds):
```powershell
cd web
node install-deps.mjs
```
Then, every time, use **two terminals**:
```powershell
uv run python -m dalalbot.api
```
```powershell
cd web
npm run dev
```
Open **http://localhost:5173**. Try an example question, open an old chat from the sidebar
(e.g. "How did IRCTC do..." shows the chart inline), or click **Summarize now**.

Tests and checks:
```powershell
cd web
npm test            # 29 tests, ~7 s
npm run typecheck   # TypeScript
npm run build       # production build into web/dist (optional)
```

**Checked in the browser:** a new question streamed its steps live, then the answer; the sidebar
picked up the new chat; the saved IRCTC chat reloaded with its summary banner and an interactive chart;
light mode, dark mode and phone width all looked right; no console errors.

## Key concepts
- **A reducer:** all the ways the chat can change live in ONE pure function `(state, action) → new state`.
  Easy to test (no browser, no network): feed it a list of events, check the result.
- **Why not `EventSource`?** The browser's built-in SSE client only does GET. Our chat is a POST (the
  question is in the body), so `sse.ts` reads `fetch()`'s body stream itself. Network chunks can stop
  mid-line, so the parser keeps the unfinished part in a buffer.
- **`token` then `answer`:** tokens are appended as they arrive (the answer "types itself"), then the
  final `answer` event replaces the text with the cleaned-up version.
- **Dev proxy:** the browser only talks to `localhost:5173`; Vite forwards `/threads`, `/charts`, `/health`
  to the API on 8000. One address means no CORS trouble, and chart URLs like `/charts/files/x.json` just work.
- **Lazy loading:** Plotly is ~4.6 MB, so it is loaded with `import()` the first time a chart appears.
  The rest of the app is ~124 KB gzipped.
- **Mocks in tests:** `vi.mock("./api")` swaps the backend for a fake; `vi.mock("plotly.js-dist-min")`
  swaps Plotly for a spy (it can't draw in a test DOM).

## Decisions and why
| Decision | Why | Alternatives considered |
|---|---|---|
| Own small `ChartCard` around `plotly.js-dist-min` | ~30 lines, no wrapper library to keep compatible with React 19 | `react-plotly.js` |
| `react-markdown` + `remark-gfm` | Answers contain Markdown tables | Showing raw text |
| No state library, no router | One `useReducer` + the chat id in the address (`#chat-...`) is enough for one user | Redux/Zustand, React Router |
| Package versions pinned exactly, each at least 2 weeks old | Safer against freshly published bad releases; same versions for everyone | `^` ranges, latest of everything |
| `happy-dom` as the test DOM | npm 10 crashes resolving `jsdom` 31's peer packages | `jsdom` |
| npm runs outside OneDrive (`install-deps.mjs`) | OneDrive locks/syncs the ~200 packages, and npm deletes a linked `node_modules` | A real `node_modules` in OneDrive |
| Notices stay until the next successful answer | Otherwise "API isn't running" vanished a moment after it appeared | Clearing on every action |

## Problems hit and fixes
1. **npm deleted the `node_modules` junction** ("Removing non-directory"). npm doesn't accept a linked
   `node_modules`. **Fix:** `install-deps.mjs` runs npm in `C:\Users\<you>\.dalalbot\web-deps` and links
   `web\node_modules` to it afterwards. `npm run dev` and `npm test` only read through the link, so they work.
   **So never run `npm install` inside `web\`**; edit `package.json` and run the script again.
2. **npm crashed: "Cannot read properties of null (reading 'edgesOut')".** The npm 10 bundled with
   Node 22 fails on vitest 5's long list of optional peer packages. **Fix:** the script runs npm 11.21.2
   through `npx` (your global npm is unchanged). Result: 0 vulnerabilities.
3. **"API isn't running" disappeared instantly.** The health check set the notice, then "new chat"
   cleared it. Also, a down API at page load left no chat id, so nothing could be sent even after starting
   the API. **Fix:** notices clear only after a successful answer; a new chat falls back to an id made in
   the browser; network failures become one clear message with the start command.
4. **White chart gridlines in dark mode** (Plotly's template). **Fix:** subtle grey gridlines that work in
   both modes.

## Not in M7
- On a phone the saved-chats list is hidden (only "New chat" shows). Fine for a single desktop user.
- **Save to Superset** comes with M8; the approve/reject card for human-in-the-loop with M9.

## Next
M8: Superset in Docker + the Superset MCP server. A **Save** button on each chart creates a real
Superset chart and returns a link you can open.
