// Module worker (Pyodide 314+ refuses classic workers). Runs engine.py + geo.py under Pyodide.
// main -> worker: {type: 'run', id, params}
// worker -> main: status | ready | setup {id, data} | frame {id, i, img} | sensordone {id, seconds} | notransit {id, message} | error
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs';

let py, current = 0;

const ready = (async () => {
  postMessage({ type: 'status', text: 'loading python…' });
  py = await loadPyodide();
  for (const f of ['geo.py', 'engine.py']) {
    const src = await (await fetch(f, { cache: 'no-cache' })).text();
    py.FS.writeFile('/home/pyodide/' + f, src);
  }
  py.runPython(`
import json, math
import engine
from pyodide.ffi import to_js

_sensor = None

def _setup(p):
    global _sensor
    p = p.to_py()
    try:
        a = engine.make_args(p['sma'], p['ecc'], math.radians(p['ape']), math.radians(p['inc']),
                             p['solar_rad'], p['planet_rad'], p['noise'], int(p['pixels']), int(p['seed']),
                             star_mass=p['star_mass'], telescope=p['telescope'])
        s = engine.setup(a)
    except engine.NoTransit as e:
        _sensor = None
        return json.dumps({'error': str(e)})
    _sensor = engine.Sensor(a, s['frames'])
    return json.dumps(s)

def _frame(i):
    return to_js(bytes(_sensor.frame(i)))
`);
  postMessage({ type: 'ready', frames: py.globals.get('engine').FRAMES });
})().catch((err) => postMessage({ type: 'error', message: 'failed to load python: ' + err }));

// Yield to the event loop quickly (setTimeout clamps to 4ms+), so a newer 'run' can cancel this one
const tick = () => new Promise((r) => { const c = new MessageChannel(); c.port1.onmessage = r; c.port2.postMessage(0); });

onmessage = async (e) => {
  if (e.data.type !== 'run') return;
  const id = e.data.id;
  current = id;
  await ready;
  if (id !== current) return;
  try {
    const data = JSON.parse(py.globals.get('_setup')(e.data.params));
    if (data.error) { postMessage({ type: 'notransit', id, message: data.error }); return; }
    postMessage({ type: 'setup', id, data });
    const frame = py.globals.get('_frame'), t0 = performance.now();
    let lastYield = performance.now();
    for (let i = 0; i < data.frames.length; i++) {
      if (performance.now() - lastYield > 30) {
        await tick();
        lastYield = performance.now();
        if (id !== current) return; // superseded by newer settings
      }
      postMessage({ type: 'frame', id, i, img: frame(i) });
    }
    postMessage({ type: 'sensordone', id, seconds: (performance.now() - t0) / 1000 });
  } catch (err) {
    const lines = String(err.message || err).trim().split('\n');
    postMessage({ type: 'error', id, message: lines[lines.length - 1] });
  }
};
