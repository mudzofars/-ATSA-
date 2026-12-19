// Uji logika UI dengan DOM tiruan; tidak membuktikan tata letak di browser asli.
// Jalankan dari root: node tests/check_feature_ui.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('web/index.html', 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
new vm.Script(script);
const slice = (start, end) => {
  const first = script.indexOf(start), last = script.indexOf(end, first);
  assert(first >= 0 && last > first);
  return script.slice(first, last);
};
const elements = new Map();
const element = () => ({hidden: true, disabled: false, checked: false, innerHTML: '', textContent: '', children: [],
  classList: {on: true, contains() { return this.on; }}, appendChild(child) { this.children.push(child); }});
const get = selector => {
  if (!elements.has(selector)) elements.set(selector, element());
  return elements.get(selector);
};
let calls = [], statuses = [], repaint = 0;
const listeners = {};
const context = vm.createContext({
  document: {querySelector: get, createElement: element},
  setStatus: message => statuses.push(message), repaintAll: () => repaint++,
  api: async (url, body) => { calls.push({url, body}); return {}; },
  es: {addEventListener: (event, handler) => { listeners[event] = handler; }},
});
vm.runInContext(slice('const $ =', 'const fmt =') + '\nlet currentDir="uji", spkNames={};', context);
vm.runInContext(slice('let speakerSuggestions =', 'function renderContext'), context);
vm.runInContext(slice('$("#exportTraining").onclick', 'async function loadHistory'), context);
vm.runInContext(slice('es.addEventListener("speaker_suggestions"', 'es.addEventListener("import_progress"'), context);
const run = source => vm.runInContext(source, context);
const click = (action, label) => get('#speakerSuggestions').onclick({target: {closest: () => ({dataset: {action, label}})}});
const first = {speaker_label: 'Pembicara 1', name: 'Ani', evidence: 'Saya Ani.', confidence: 'high'};
const second = {speaker_label: 'Pembicara 2', name: 'Budi', evidence: 'Saya Budi.', confidence: 'high'};

(async () => {
  run('renderSuggestions()');
  assert(get('#speakerSuggestions').hidden);
  listeners.speaker_suggestions({data: JSON.stringify({dir: 'rekaman-lain', suggestions: [first]})});
  assert.equal(run('speakerSuggestions.length'), 0);
  listeners.speaker_suggestions({data: JSON.stringify({dir: 'uji', suggestions: [first, second]})});
  assert(!get('#speakerSuggestions').hidden);
  assert(get('#speakerSuggestions').innerHTML.includes('Pakai semua'));
  get('#tabT').classList.on = false;
  run('renderSuggestions()');
  assert(get('#speakerSuggestions').hidden);
  get('#tabT').classList.on = true;
  let pending = [first, second], names = {};
  context.api = async (url, body) => {
    calls.push({url, body});
    assert(url.endsWith('/uji'));
    assert.equal(body.action, 'accept');
    const index = pending.findIndex(s => s.speaker_label === body.speaker_label);
    const [item] = pending.splice(index, 1);
    names[item.speaker_label === first.speaker_label ? '0' : '1'] = item.name;
    return {names: {...names}, suggestions: [...pending]};
  };
  await click('all');
  assert.equal(calls.length, 2);
  assert.equal(repaint, 2);
  assert.deepEqual(JSON.parse(run('JSON.stringify(spkNames)')), {'0': 'Ani', '1': 'Budi'});
  assert(get('#speakerSuggestions').hidden);
  assert.equal(run('suggestionBusy'), false);
  context.api = async (url, body) => {
    calls.push({url, body});
    return {names, suggestions: []};
  };
  listeners.speaker_suggestions({data: JSON.stringify({dir: 'uji', suggestions: [second]})});
  await click('dismiss', second.speaker_label);
  assert.equal(calls.at(-1).body.action, 'dismiss');
  assert.equal(calls.at(-1).body.speaker_label, second.speaker_label);
  assert(statuses.at(-1).includes('diabaikan'));
  listeners.speaker_suggestions({data: JSON.stringify({dir: 'uji', suggestions: [{...second, name: '<img>', evidence: '<script>'}]})});
  assert(get('#speakerSuggestions').innerHTML.includes('&lt;img&gt;'));
  assert(!get('#speakerSuggestions').innerHTML.includes('<script>'));

  let resolve;
  context.api = () => new Promise(r => { resolve = r; });
  const loading = run('loadSuggestions("uji")');
  run('currentDir="lain"; speakerSuggestions=[]');
  resolve({suggestions: [first]});
  await loading;
  assert.equal(run('speakerSuggestions.length'), 0);

  calls = [];
  get('#includeTrusted').checked = true;
  context.api = async (url, body) => {
    calls.push({url, body});
    if (url.endsWith('/export')) return {segments: 3, recordings: 1, total_hours: 0.002,
      corrected_segments: 2, trusted_segments: 1, skipped_segments: 4, errors: [],
      export_id: 'hasil-uji', folder: 'D:\\Tools\\AudioScribe\\finetune_data\\hasil-uji'};
    return {ok: true};
  };
  await get('#exportTraining').onclick();
  assert.equal(calls[0].url, '/api/finetune/export');
  assert.equal(calls[0].body.include_trusted, true);
  assert.equal(calls[1].url, '/api/finetune/open-folder/hasil-uji');
  assert(get('#trainingResult').textContent.includes('3 klip'));
  assert.equal(get('#trainingResult').children[0].textContent, 'Buka folder');
  assert.equal(get('#exportTraining').disabled, false);
  context.api = async () => ({error: 'Masih ada proses'});
  await get('#exportTraining').onclick();
  assert(get('#trainingResult').textContent.includes('Masih ada proses'));
  assert.equal(get('#exportTraining').disabled, false);
  console.log('PASS: sintaks JavaScript, usulan per rekaman, Pakai semua/Abaikan, escaping, pergantian rekaman, ekspor dan penanganan gagal.');
})().catch(error => { console.error(error); process.exitCode = 1; });
