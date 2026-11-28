// Module worker (Pyodide 314+ refuses classic workers). Runs engine.py under Pyodide (CPython compiled to WebAssembly) off the main thread.
// main -> worker: {type: 'run', params, input: Uint8Array | null}
// worker -> main: status | ready | progress | done | error
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs';

let py;
const ready = (async () => {
  postMessage({ type: 'status', text: 'loading python…' });
  py = await loadPyodide();
  const src = await (await fetch('engine.py', { cache: 'no-cache' })).text();
  py.FS.writeFile('/home/pyodide/engine.py', src);
  py.runPython(`
import engine
from pyodide.ffi import to_js

def _run(params, js_input, js_progress):
    p = params.to_py()
    inp = js_input.to_bytes() if js_input is not None else None
    def cb(phase, frac, img):
        js_progress(phase, frac, to_js(img) if img is not None else None)
    return to_js(engine.generate(input_levels=inp, progress=cb, **p))

_orderings = [[k, v[0]] for k, v in engine.ORDERINGS.items()]
`);
  postMessage({ type: 'ready', orderings: py.globals.get('_orderings').toJs() });
})().catch((err) => postMessage({ type: 'error', message: 'failed to load python: ' + err }));

onmessage = async (e) => {
  if (e.data.type !== 'run') return;
  await ready;
  const t0 = performance.now();
  const onProgress = (phase, frac, img) => {
    const msg = { type: 'progress', phase, frac, image: img || null };
    postMessage(msg); // structured clone copies; never transfer a possible view of wasm memory
  };
  try {
    const run = py.globals.get('_run');
    const out = run(e.data.params, e.data.input, onProgress);
    run.destroy();
    postMessage({ type: 'done', image: out, seconds: (performance.now() - t0) / 1000 });
  } catch (err) {
    // Python tracebacks are long; the last line is the useful part
    const lines = String(err.message || err).trim().split('\n');
    postMessage({ type: 'error', message: lines[lines.length - 1] });
  }
};
