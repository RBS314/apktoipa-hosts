// Runs named async checks and logs "A2I-TEST ..." lines that CI looks for.
window.runChecks = async function (kind, checks) {
  var pass = 0, fail = 0, out = document.getElementById('out');
  for (var name in checks) {
    var line;
    try {
      var r = await Promise.race([checks[name](), new Promise(function (_, no) { setTimeout(function () { no(new Error('timeout')); }, 8000); })]);
      if (r === false) throw new Error('returned false');
      pass++; line = 'PASS ' + name + (r && r !== true ? ' = ' + (typeof r === 'object' ? JSON.stringify(r) : r) : '');
    } catch (e) { fail++; line = 'FAIL ' + name + ': ' + ((e && (e.message || e.code)) || JSON.stringify(e)); }
    console.log('A2I-TEST ' + kind + ' ' + line);
    var d = document.createElement('div'); d.textContent = line; d.style.color = line[0] === 'P' ? '#0a0' : '#c00'; out.appendChild(d);
  }
  console.log('A2I-DONE ' + kind + ' pass=' + pass + ' fail=' + fail);
};
window.webChecks = {
  json: async function () { return (await (await fetch('data/info.json')).json()).ok === true; },
  xhrAndroidAsset: function () { return new Promise(function (ok, no) { var x = new XMLHttpRequest(); x.open('GET', window.ASSET + 'data/info.json'); x.onload = function () { ok(JSON.parse(x.responseText).ok); }; x.onerror = function () { no(new Error('xhr error')); }; x.send(); }); },
  imageAndroidAsset: function () { return new Promise(function (ok, no) { var i = new Image(); i.onload = function () { ok(i.width); }; i.onerror = function () { no(new Error('image')); }; i.src = window.ASSET + 'data/pic.png'; }); },
  missingFile404: async function () { return (await fetch('data/nope.json')).status === 404; },
  range: async function () { var r = await fetch('data/info.json', { headers: { Range: 'bytes=0-3' } }); return r.status === 206 && (await r.text()).length === 4; },
  localStorage: async function () { localStorage.setItem('a', '1'); return localStorage.getItem('a') === '1'; },
  indexedDB: function () { return new Promise(function (ok, no) { var q = indexedDB.open('t', 1); q.onupgradeneeded = function () { q.result.createObjectStore('s'); }; q.onsuccess = function () { ok(true); }; q.onerror = function () { no(q.error); }; }); },
  wasm: async function () { await WebAssembly.instantiate(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])); return true; },
  webgl: async function () { return !!document.createElement('canvas').getContext('webgl'); },
  // example.com sends no CORS headers, so this only works with Android-like access.
  crossOriginFetch: async function () { return (await (await fetch('https://example.com/')).text()).indexOf('Example') >= 0; }
};
