// TradingView bridge for trader-liquidity: one node process, one CDP session per call.
// Reads a JSON request on stdin, writes one JSON line per event to stdout.
//
//   {"action": "status", "layout": "/chart/eM287QmV/", "symbol": "NSE:NIFTY"}
//   {"action": "sync", ..., "state": "/path/state.json", "remove": ["id", ...], "shapes": [...]}
//   {"action": "remove", ..., "state": "/path/state.json", "remove": ["id", ...]}
//   {"action": "snapshot", ..., "out": "/path/day.png", "from": unix, "to": unix}
//
// Every shape is created or removed only after checking that the chart is still the given layout
// and symbol; the state file (the ids this tool owns) is rewritten after every change. Only ids
// listed in "remove" are ever removed: never "remove all". Needs TradingView Desktop with CDP
// (port 9222) and the tradingview-mcp checkout ($TV_MCP_DIR, default ~/tradingview-mcp).

import { readFileSync, writeFileSync, renameSync } from 'fs';
import { join } from 'path';
import { homedir } from 'os';
import { pathToFileURL } from 'url';

const dir = process.env.TV_MCP_DIR || join(homedir(), 'tradingview-mcp');
const C = await import(pathToFileURL(join(dir, 'src', 'connection.js')).href);
const D = await import(pathToFileURL(join(dir, 'src', 'core', 'drawing.js')).href);
const K = await import(pathToFileURL(join(dir, 'src', 'core', 'chart.js')).href);

const req = JSON.parse(readFileSync(0, 'utf8'));
const say = (o) => process.stdout.write(JSON.stringify(o) + '\n');
const API = 'window.TradingViewApi._activeChartWidgetWV.value()';

async function shapeIds() {
  return (await C.evaluate(`${API}.getAllShapes().map(function(s){return s.id;})`)) || [];
}

async function where() {
  return C.evaluate(`(function(){var c=${API}; return {path: location.pathname, symbol: c.symbol(), res: c.resolution()};})()`);
}

async function ok() {
  const w = await where();
  return w && w.path === req.layout && w.symbol === req.symbol ? null : w;
}

function saveState(state) {
  state.updated = new Date().toISOString();
  writeFileSync(req.state + '.tmp', JSON.stringify(state, null, 1));
  renameSync(req.state + '.tmp', req.state);
}

async function removeOwn(state) {
  const have = new Set(((await D.listDrawings()).shapes || []).map((s) => s.id));
  for (const id of req.remove || []) {
    if (have.has(id)) {
      const bad = await ok();
      if (bad) { say({ stop: 'chart changed', where: bad }); return false; }
      await D.removeOne({ entity_id: id });
      say({ removed: id });
    }
    state.ids = state.ids.filter((x) => x !== id);
    saveState(state);
  }
  return true;
}

try {
  const bad = await ok();
  if (req.action === 'status') {
    say({ status: bad ? 'wrong chart' : 'ok', where: bad || (await where()) });
  } else if (bad) {
    say({ stop: 'not the Claude layout on ' + req.symbol, where: bad });
  } else if (req.action === 'sync' || req.action === 'remove') {
    const state = { ids: (req.remove || []).slice(), hash: null };
    if (await removeOwn(state)) {
      if (req.action === 'sync') {
        let done = true;
        for (const s of req.shapes || []) {
          const b = await ok();
          if (b) { say({ stop: 'chart changed', where: b }); done = false; break; }
          const before = new Set(await shapeIds());
          const r = await D.drawShape(s);
          let id = r && r.entity_id;
          // drawShape waits only 200 ms for the new id; a slower chart would leave an untracked shape behind
          // that no later sync removes. Look again before calling it failed.
          for (let i = 0; !id && i < 10; i++) {
            await new Promise((z) => setTimeout(z, 150));
            id = (await shapeIds()).find((x) => !before.has(x)) || null;
          }
          if (id) {
            state.ids.push(id);
            saveState(state);
            // "front": a shape whose label must stay readable is put above the candles (drawings start below them).
            if (s.front) {
              await C.evaluate(`(function(){var c=${API}; if (typeof c.bringToFront === 'function') c.bringToFront([${JSON.stringify(id)}]);})()`);
            }
            say({ created: id, shape: s.shape });
          } else {
            say({ failed: s.shape });
          }
        }
        say({ done, count: state.ids.length });
      } else {
        say({ done: true, count: state.ids.length });
      }
    }
  } else if (req.action === 'snapshot') {
    const chart = await C.getChartApi();
    const before = (await K.getVisibleRange()).visible_range;
    const auto = await C.evaluate(`${chart}.getPanes()[0].getMainSourcePriceScale().isAutoScale()`);
    for (let i = 0; i < 4; i++) {                       // the chart can still be loading history: check, retry
      await K.setVisibleRange({ from: Number(req.from), to: Number(req.to) });
      await new Promise((r) => setTimeout(r, 1500));
      const got = (await K.getVisibleRange()).visible_range;
      if (Math.abs(got.from - Number(req.from)) <= 1800 && Math.abs(got.to - Number(req.to)) <= 1800) break;
    }
    await C.evaluate(`${chart}.getPanes()[0].getMainSourcePriceScale().setAutoScale(true)`);
    await new Promise((r) => setTimeout(r, 1500));
    const url = await C.evaluate(`window.TradingViewApi.takeClientScreenshot().then(function(c){ return c.toDataURL('image/png'); })`,
      { awaitPromise: true });
    writeFileSync(req.out, Buffer.from(url.split(',')[1], 'base64'));
    await K.setVisibleRange({ from: before.from, to: before.to });
    if (!auto) await C.evaluate(`${chart}.getPanes()[0].getMainSourcePriceScale().setAutoScale(false)`);
    say({ snapshot: req.out });
  } else {
    say({ error: 'unknown action ' + req.action });
  }
} catch (e) {
  say({ error: String(e && e.message || e) });
}
await C.disconnect();
