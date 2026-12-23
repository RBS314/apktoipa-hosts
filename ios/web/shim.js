// Stands in for Android's native side. Runs before any page script.
(function () {
  'use strict';
  var env = window.__a2iEnv, cfg = env.config, home = env.home;
  delete window.__a2iEnv;
  if (location.protocol !== 'app:') return;   // a remote page the app navigated to
  var post = window.webkit.messageHandlers.a2i;
  function native(op, args) { return post.postMessage(Object.assign({ op: op }, args)).catch(function (e) { throw (e && e.message) || String(e); }); }
  function quiet(op, args) { native(op, args).catch(function () {}); }
  function text(x) {
    if (x instanceof Error) return x.message + '\n' + (x.stack || '');
    if (typeof x === 'object') { try { return JSON.stringify(x); } catch (e) { return String(x); } }
    return String(x);
  }

  // ---- log to Documents/a2i.log
  ['log', 'info', 'warn', 'error'].forEach(function (level) {
    var old = console[level];
    console[level] = function () {
      old.apply(console, arguments);
      quiet('log', { level: level, text: Array.prototype.map.call(arguments, text).join(' ').slice(0, 4000) });
    };
  });
  window.addEventListener('error', function (e) {
    var t = e.target;
    quiet('log', { level: 'error', text: e.message ? e.message + ' @' + e.filename + ':' + e.lineno : 'failed to load ' + ((t && (t.src || t.href)) || '?') });
  }, true);
  window.addEventListener('unhandledrejection', function (e) { quiet('log', { level: 'error', text: 'unhandled: ' + text(e.reason) }); });

  // ---- Android addresses -> app://localhost
  function localUrl(u) {
    if (typeof u !== 'string') return u;
    var m = /^file:\/\/\/android_asset\/(?:www\/)?(.*)$/.exec(u) || /^https?:\/\/localhost\/(.*)$/.exec(u) ||
            /^https:\/\/appassets\.androidplatform\.net\/assets\/(.*)$/.exec(u);
    if (m) return 'app://localhost/' + m[1];
    if (u.indexOf('file://' + home) === 0) return 'app://localhost/_a2i_file_' + u.slice(7);
    return u;
  }
  var xopen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    var a = Array.prototype.slice.call(arguments);
    a[1] = localUrl(String(url));
    return xopen.apply(this, a);
  };
  var realFetch = window.fetch;
  window.fetch = function (input, init) {
    if (typeof input === 'string' || input instanceof URL) input = localUrl(String(input));
    return realFetch.call(window, input, init);
  };
  [[HTMLImageElement, 'src'], [HTMLMediaElement, 'src'], [HTMLSourceElement, 'src'], [HTMLScriptElement, 'src'], [HTMLIFrameElement, 'src']].forEach(function (p) {
    var d = Object.getOwnPropertyDescriptor(p[0].prototype, p[1]);
    if (d && d.set) Object.defineProperty(p[0].prototype, p[1], { configurable: true, enumerable: true, get: d.get, set: function (v) { d.set.call(this, localUrl(v)); } });
  });

  // ---- downloads made with <a download> go to the share sheet
  document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest && e.target.closest('a[download]');
    if (a) saveLink(a, e);
  }, true);
  var aclick = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {   // links that were never added to the page
    if (this.hasAttribute('download') && !this.isConnected) saveLink(this); else aclick.call(this);
  };
  function saveLink(a, e) {
    if (!/^(blob|data|app):/.test(a.href)) return;
    if (e) { e.preventDefault(); e.stopPropagation(); }
    var name = a.getAttribute('download') || a.pathname.split('/').pop() || 'download';
    realFetch(a.href).then(function (r) { return r.arrayBuffer(); })
      .then(function (b) { return native('share', { data: toB64(b), name: name }); })
      .catch(function (x) { console.error('download failed', x); });
  }

  // ---- helpers
  function toB64(buf) {
    var b = new Uint8Array(buf), s = '';
    for (var i = 0; i < b.length; i += 32768) s += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
    return btoa(s);
  }
  function fromB64(s) { var r = atob(s), b = new Uint8Array(r.length); for (var i = 0; i < r.length; i++) b[i] = r.charCodeAt(i); return b.buffer; }
  function utf8B64(s) { return toB64(new TextEncoder().encode(s).buffer); }
  function b64Utf8(s) { return new TextDecoder().decode(fromB64(s)); }
  function toast(msg, ms, where) {
    var d = document.createElement('div');
    d.textContent = msg;
    d.style.cssText = 'position:fixed;left:50%;transform:translateX(-50%);max-width:80%;padding:10px 18px;border-radius:20px;background:rgba(40,40,40,.92);color:#fff;font:15px -apple-system;z-index:2147483647;pointer-events:none;text-align:center;' +
      (where === 'top' ? 'top:10%' : where === 'center' ? 'top:48%' : 'bottom:10%');
    (document.body || document.documentElement).appendChild(d);
    setTimeout(function () { d.remove(); }, ms);
  }

  // ---- events from native
  var listeners = {}, backWanted = false, last = { type: 'wifi' };
  function on(name, fn) { (listeners[name] = listeners[name] || []).push(fn); return fn; }
  function off(name, fn) { listeners[name] = (listeners[name] || []).filter(function (f) { return f !== fn; }); }
  window.__a2iEvent = function (name, data) {
    if (name === 'network') last = data;
    if (name === 'back' && !backWanted && !(listeners.capBack || []).length) { if (history.length > 1) history.back(); return; }
    if (name === 'back') (listeners.capBack || []).slice().forEach(function (f) { f({ canGoBack: history.length > 1 }); });
    if (name === 'keyboardShow' || name === 'keyboardHide') {
      ['native.' + name.toLowerCase(), name.replace('board', 'boardDid')].forEach(function (n) {
        var e = new Event(n); e.keyboardHeight = data.height; window.dispatchEvent(e);
      });
    }
    (listeners[name] || []).slice().forEach(function (f) { try { f(data); } catch (e) { console.error(e); } });
  };
  native('network').then(function (n) { last = n; }, function () {});

  // ================================================================ Cordova
  // cordova.js calls _cordovaNative; answers go back through cordova.callbackFromNative.
  var CONNECTION = { wifi: 'wifi', cellular: 'cellular', none: 'none' };
  var paths = { docs: home + '/Documents', data: home + '/Library/NoCloud', cache: home + '/Library/Caches', temp: home + '/tmp' };
  native('fsMkdir', { path: paths.data, recursive: true }).catch(function () {});
  var ERR = { NOT_FOUND: 1, SECURITY: 2, ACCESS_DENIED: 2, NOT_READABLE: 4, ENCODING: 5, NO_MODIFICATION_ALLOWED: 6, INVALID_MODIFICATION: 9, TYPE_MISMATCH: 11, PATH_EXISTS: 12 };
  function fileUrl(p) { return 'file://' + p.split('/').map(encodeURIComponent).join('/'); }
  function plain(u) {
    if (u.indexOf('cdvfile://localhost/') === 0) {
      var m = /^cdvfile:\/\/localhost\/([^/]+)\/?(.*)$/.exec(u);
      return (FS[m[1]] || paths.data) + '/' + decodeURIComponent(m[2]);
    }
    return u.indexOf('file://') === 0 ? decodeURIComponent(u.slice(7).split(/[?#]/)[0]) : u;
  }
  var FS = { persistent: paths.docs, files: paths.data, 'files-external': paths.docs, documents: paths.docs, sdcard: paths.docs, cache: paths.cache, 'cache-external': paths.cache, temporary: paths.temp, root: home, assets: '/android_asset' };
  function trim(p) { return p.length > 1 ? p.replace(/\/+$/, '') : p; }
  function join(a, b) {
    var out = [];
    (b.charAt(0) === '/' ? b : a + '/' + b).split('/').forEach(function (s) { if (s === '..') out.pop(); else if (s && s !== '.') out.push(s); });
    return '/' + out.join('/');
  }
  function entry(p, dir) {
    p = trim(p);
    var best = 'root';
    ['persistent', 'files', 'cache', 'temporary', 'assets'].forEach(function (k) { if (p === FS[k] || p.indexOf(FS[k] + '/') === 0) best = k; });
    var rel = p.slice(FS[best].length) || '/';
    return { isFile: !dir, isDirectory: dir, name: rel === '/' ? '' : p.split('/').pop(), fullPath: rel + (dir && rel !== '/' ? '/' : ''),
      filesystem: best === 'temporary' ? 0 : 1, filesystemName: best, nativeURL: fileUrl(p) + (dir ? '/' : '') };
  }
  function fail(name) { return Promise.reject(ERR[name] || 9); }
  function stat(p) { return native('fsStat', { path: p }); }
  function fileOp(p) { return p.catch(function (e) { throw typeof e === 'number' ? e : ERR[e] || 9; }); }
  function getEntry(a, dir) {
    var p = join(plain(a[0]), a[1]), o = a[2] || {};
    // Paths starting with "/" are relative to the file system root, not the device root.
    if (a[1].charAt(0) === '/') p = join(FS[entry(plain(a[0]), true).filesystemName], a[1].slice(1));
    return fileOp(stat(p).then(function (s) {
      if (s.exists) {
        if (o.create && o.exclusive) return fail('PATH_EXISTS');
        return s.dir === dir ? entry(p, dir) : fail('TYPE_MISMATCH');
      }
      if (!o.create) return fail('NOT_FOUND');
      return (dir ? native('fsMkdir', { path: p }) : native('fsWrite', { path: p, data: '' })).then(function () { return entry(p, dir); });
    }));
  }
  function moveEntry(a, copy) {
    var from = plain(a[0]), dirp = plain(a[1]), to = join(dirp, a[2] || trim(from).split('/').pop());
    return fileOp(native('fsMove', { from: trim(from), to: to, copy: copy }).then(function () { return stat(to); }).then(function (s) { return entry(to, s.dir); }));
  }
  var File = {
    requestAllPaths: function () {
      return { applicationDirectory: 'file:///android_asset/', applicationStorageDirectory: fileUrl(home) + '/', dataDirectory: fileUrl(paths.data) + '/',
        cacheDirectory: fileUrl(paths.cache) + '/', externalApplicationStorageDirectory: fileUrl(home) + '/', externalDataDirectory: fileUrl(paths.docs) + '/',
        externalCacheDirectory: fileUrl(paths.cache) + '/', externalRootDirectory: fileUrl(paths.docs) + '/', tempDirectory: fileUrl(paths.temp) + '/',
        syncedDataDirectory: null, documentsDirectory: fileUrl(paths.docs) + '/', sharedDirectory: null };
    },
    requestAllFileSystems: function () { return Object.keys(FS).map(function (k) { return Object.assign(entry(FS[k], true), { filesystemName: k, name: '', fullPath: '/' }); }); },
    requestFileSystem: function (a) { var n = a[0] === 0 ? 'temporary' : 'persistent'; return { name: n, root: entry(FS[n], true) }; },
    resolveLocalFileSystemURI: function (a) {
      var p = plain(a[0]);
      return fileOp(stat(trim(p)).then(function (s) { return s.exists ? entry(p, s.dir) : fail('NOT_FOUND'); }));
    },
    getFile: function (a) { return getEntry(a, false); },
    getDirectory: function (a) { return getEntry(a, true); },
    getParent: function (a) { var p = trim(plain(a[0])); return entry(p.slice(0, p.lastIndexOf('/')) || '/', true); },
    getMetadata: function (a) { return fileOp(stat(trim(plain(a[0]))).then(function (s) { return s.exists ? s.mtime : fail('NOT_FOUND'); })); },
    getFileMetadata: function (a) {
      var p = trim(plain(a[0]));
      return fileOp(stat(p).then(function (s) {
        return s.exists ? { size: s.size, type: mime(p), name: p.split('/').pop(), fullPath: entry(p, false).fullPath, lastModifiedDate: s.mtime } : fail('NOT_FOUND');
      }));
    },
    readEntries: function (a) {
      var p = trim(plain(a[0]));
      return fileOp(native('fsList', { path: p }).then(function (l) { return l.map(function (s) { return entry(p + '/' + s.name, s.dir); }); }));
    },
    readAsText: function (a) { return readFile(a, 2).then(b64Utf8); },
    readAsArrayBuffer: function (a) { return readFile(a, 1).then(fromB64); },
    readAsBinaryString: function (a) { return readFile(a, 1).then(atob); },
    readAsDataURL: function (a) { return readFile(a, 1).then(function (d) { return 'data:' + mime(plain(a[0])) + ';base64,' + d; }); },
    write: function (a) { return fileOp(native('fsWrite', { path: plain(a[0]), data: a[3] ? a[1] : utf8B64(a[1]), offset: a[2] || 0, truncate: a[2] || 0 })); },
    truncate: function (a) { return fileOp(native('fsWrite', { path: plain(a[0]), data: '', truncate: a[1] }).then(function () { return a[1]; })); },
    remove: function (a) { return fileOp(native('fsRemove', { path: trim(plain(a[0])) })); },
    removeRecursively: function (a) { return fileOp(native('fsRemove', { path: trim(plain(a[0])), recursive: true })); },
    copyTo: function (a) { return moveEntry(a, true); },
    moveTo: function (a) { return moveEntry(a, false); },
    getFreeDiskSpace: function () { return 1048576; }
  };
  function readFile(a, i) {
    var o = { path: plain(a[0]) };
    if (a[i] != null) o.start = Math.max(0, a[i]);
    if (a[i + 1] != null && a[i + 1] >= 0) o.end = a[i + 1];
    return fileOp(native('fsRead', o));
  }
  function mime(p) {
    return { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp', svg: 'image/svg+xml', json: 'application/json', txt: 'text/plain', html: 'text/html', js: 'text/javascript', mp3: 'audio/mpeg', m4a: 'audio/mp4', wav: 'audio/wav', mp4: 'video/mp4', pdf: 'application/pdf' }[p.split('.').pop().toLowerCase()] || null;
  }

  function core() {
    return {
      messageChannel: function (a, cb) {
        ['pause', 'resume'].forEach(function (n) { on(n, function () { cb({ action: n }); }); });
        on('back', function () { if (backWanted) cb({ action: 'backbutton' }); });
      },
      show: function () { quiet('uncover'); }, exitApp: function () { quiet('exit'); },
      overrideBackbutton: function (a) { backWanted = !!a[0]; }, overrideButton: function () {},
      loadUrl: function (a) { location.href = localUrl(a[0]); }, clearCache: function () {}, clearHistory: function () {},
      backHistory: function () { history.back(); }, cancelLoadUrl: function () {}
    };
  }
  function bar(o) { return function () { return native('statusBar', o); }; }
  function share(a) { var u = [].concat(a[2] || [], a[3] || []).filter(Boolean); return native('share', { text: a[0] || a[1] || '', urls: u }).then(function (r) { return { completed: r.completed, app: r.app }; }); }
  function cookiePrefs(prefix) {
    function k(x) { return prefix + x; }
    return { get: function (x) { return localStorage.getItem(k(x)); }, set: function (x, v) { localStorage.setItem(k(x), v); }, del: function (x) { localStorage.removeItem(k(x)); },
      keys: function () { return Object.keys(localStorage).filter(function (x) { return x.indexOf(prefix) === 0; }).map(function (x) { return x.slice(prefix.length); }); } };
  }
  var ns = cookiePrefs('_ns_');
  function nsPut(a) { ns.set(a[0], JSON.stringify(a[1])); return a[1]; }
  function nsGet(a) { var v = ns.get(a[0]); return v === null ? Promise.reject(2) : JSON.parse(v); }
  var watches = {};
  function position(p) { var c = p.coords; return { latitude: c.latitude, longitude: c.longitude, accuracy: c.accuracy, altitude: c.altitude, heading: c.heading, velocity: c.speed, speed: c.speed, altitudeAccuracy: c.altitudeAccuracy, timestamp: p.timestamp }; }
  function dialogArgs(a) { return { title: a[1] || '', text: String(a[0]), buttons: [].concat(a[2] || 'OK').map(String) }; }
  function http(method, a) {
    // cordova-plugin-advanced-http: get(url, headers, connectTimeout, readTimeout, ...), post(url, data, serializer, headers, ...)
    var body = /^(post|put|patch)$/.test(method), o = { url: a[0], method: method.toUpperCase(), headers: Object.assign({}, (body ? a[3] : a[1]) || {}) };
    if (body) {
      if (a[2] === 'json') { o.body = JSON.stringify(a[1]); o.headers['Content-Type'] = o.headers['Content-Type'] || 'application/json'; }
      else if (a[2] === 'utf8') o.body = a[1].text !== undefined ? a[1].text : String(a[1]);
      else { o.body = new URLSearchParams(a[1]).toString(); o.headers['Content-Type'] = o.headers['Content-Type'] || 'application/x-www-form-urlencoded'; }
    }
    return native('http', o).then(function (r) {
      var h = {}; Object.keys(r.headers).forEach(function (k) { h[k.toLowerCase()] = r.headers[k]; });
      var res = { status: r.status, url: r.url, headers: h };
      if (r.status >= 200 && r.status < 300) { res.data = r.data; return res; }
      res.error = r.data; throw res;
    }, function (e) { throw { status: -1, error: e, headers: {} }; });
  }

  var services = {
    CoreAndroid: core(), App: core(),
    Device: { getDeviceInfo: function () { return { uuid: env.uuid, version: '13', platform: 'Android', model: env.model, manufacturer: 'Apple', isVirtual: false, serial: 'unknown', sdkVersion: 33 }; } },
    NetworkStatus: { getConnectionInfo: function (a, cb) { native('network').then(function (n) { cb(CONNECTION[n.type]); }); on('network', function (n) { cb(CONNECTION[n.type]); }); } },
    StatusBar: { _ready: function () { return true; }, show: bar({ hidden: false }), hide: bar({ hidden: true }), overlaysWebView: function (a) { return native('statusBar', { overlay: !!a[0] }); },
      styleDefault: bar({ light: false }), styleLightContent: bar({ light: true }), styleBlackTranslucent: bar({ light: true }), styleBlackOpaque: bar({ light: true }),
      backgroundColorByHexString: function (a) { return native('statusBar', { color: a[0] }); } },
    SystemBarPlugin: { setStatusBarVisible: function (a) { return native('statusBar', { hidden: !a[0] }); }, setStatusBarBackgroundColor: function () {} },
    SplashScreen: { show: function () {}, hide: function () { quiet('uncover'); } },
    CordovaSplashScreenPlugin: { hide: function () { quiet('uncover'); } },
    Notification: { alert: function (a) { return native('dialog', dialogArgs(a)).then(function (r) { return r.index + 1; }); },
      confirm: function (a) { return native('dialog', dialogArgs(a)).then(function (r) { return r.index + 1; }); },
      prompt: function (a) { return native('dialog', Object.assign(dialogArgs(a), { input: a[3] || '' })).then(function (r) { return { buttonIndex: r.index + 1, input1: r.text }; }); },
      beep: function () { quiet('vibrate'); }, activityStart: function () {}, activityStop: function () {}, progressStart: function () {}, progressValue: function () {}, progressStop: function () {} },
    Vibration: { vibrate: function () { quiet('vibrate'); }, vibrateWithPattern: function () { quiet('vibrate'); }, cancelVibration: function () {} },
    InAppBrowser: { open: function (a, cb) {
        if (a[1] === '_self' && !/^https?:/.test(a[0])) { location.href = localUrl(a[0]); return; }
        return native('open', { url: a[0] }).then(function () { cb({ type: 'loadstart', url: a[0] }); cb({ type: 'loadstop', url: a[0] }); cb({ type: 'exit' }, true); });
      }, close: function () {}, show: function () {}, hide: function () {}, injectScriptCode: function () { return ['']; }, injectScriptFile: function () { return ['']; }, injectStyleCode: function () {}, injectStyleFile: function () {} },
    File: File,
    Toast: { show: function (a) { var o = a[0] || {}; toast(o.message, o.duration === 'long' ? 3500 : o.duration > 0 ? +o.duration : 2000, o.position); return { event: 'shown' }; }, hide: function () {} },
    SocialSharing: { share: share, shareWithOptions: function (a) { var o = a[0] || {}; return share([o.message, o.subject, o.files, o.url]); }, available: function () { return true; }, canShareVia: function () { return Promise.reject('not available'); } },
    NativeStorage: { putString: nsPut, putInt: nsPut, putDouble: nsPut, putFloat: nsPut, putBoolean: nsPut, getString: nsGet, getInt: nsGet, getDouble: nsGet, getFloat: nsGet, getBoolean: nsGet, getObject: nsGet, putObject: nsPut,
      setItem: function (a) { ns.set(a[0], a[1]); return a[1]; }, getItem: function (a) { var v = ns.get(a[0]); return v === null ? Promise.reject(2) : v; },
      remove: function (a) { ns.del(a[0]); }, clear: function () { ns.keys().forEach(ns.del); }, keys: function () { return ns.keys(); } },
    Insomnia: { keepAwake: function () { quiet('awake', { on: true }); }, allowSleepAgain: function () { quiet('awake', { on: false }); } },
    CDVOrientation: { screenOrientation: function (a) { return native('orientation', { to: a[1] || 'any' }); } },
    Battery: { start: function (a, cb) { function f(b) { cb({ level: Math.round(b.level * 100), isPlugged: b.charging }); } native('battery').then(f); on('battery', f); }, stop: function () {} },
    Clipboard: { copy: function (a) { return native('clipSet', { text: String(a[0]) }).then(function () { return a[0]; }); }, paste: function () { return native('clipGet'); }, clear: function () { return native('clipSet', { text: '' }); } },
    AppVersion: { getAppName: function () { return cfg.label; }, getPackageName: function () { return cfg.package; }, getVersionNumber: function () { return cfg.version; }, getVersionCode: function () { return cfg.build; } },
    AndroidFullScreen: { isSupported: function () { return true; }, isImmersiveModeSupported: function () { return true; }, immersiveMode: bar({ hidden: true, overlay: true }), leanMode: bar({ hidden: true, overlay: true }), showSystemUI: bar({ hidden: false, overlay: false }), showUnderStatusBar: bar({ overlay: true }), showUnderSystemUI: bar({ overlay: true }), immersiveWidth: function () { return screen.width; }, immersiveHeight: function () { return screen.height; } },
    Geolocation: { getPermission: function () { return 'OK'; },
      getLocation: function (a) { return new Promise(function (ok, no) { navigator.geolocation.getCurrentPosition(function (p) { ok(position(p)); }, function (e) { no({ code: e.code, message: e.message }); }, { enableHighAccuracy: a[0], maximumAge: a[1] }); }); },
      addWatch: function (a, cb) { watches[a[0]] = navigator.geolocation.watchPosition(function (p) { cb(position(p)); }); }, clearWatch: function (a) { navigator.geolocation.clearWatch(watches[a[0]]); } },
    CordovaHttpPlugin: {}, Keyboard: { hide: function () { quiet('hideKeyboard'); }, close: function () { quiet('hideKeyboard'); }, show: function () {}, init: function (a, cb) { on('keyboardShow', function (d) { cb({ action: 'show', keyboardHeight: d.height }); }); on('keyboardHide', function () { cb({ action: 'hide' }); }); } },
    IonicWebView: { getServerBasePath: function () { return ''; }, setServerBasePath: function () {}, persistServerBasePath: function () {} },
    SQLitePlugin: {
      open: function (a) { return native('sqlOpen', { name: a[0].name, prepopulated: !!a[0].createFromLocation || !!a[0].assetFilename }); },
      close: function (a) { return native('sqlClose', { name: a[0].path }); },
      'delete': function (a) { return native('sqlClose', { name: a[0].path, 'delete': true }); },
      echoStringValue: function (a) { return a[0].value; },
      backgroundExecuteSqlBatch: function (a) { return native('sqlRun', { name: a[0].dbargs.dbname, batch: a[0].executes }); }
    }
  };
  services.Echo = { echo: function (a) { return a[0]; }, echoAsync: function (a) { return a[0]; } };
  services.exitApp = { exitApp: function () { quiet('exit'); } };
  services.CordovaClipboard = services.Clipboard;
  services.CordovaKeyboard = services.IonicKeyboard = services.CDVIonicKeyboard = services.Keyboard;
  services.ScreenOrientation = services.screenOrientation = services.CDVOrientation;
  ['get', 'head', 'delete', 'options', 'post', 'put', 'patch'].forEach(function (m) { services.CordovaHttpPlugin[m] = function (a) { return http(m, a); }; });

  function answer(id, ok, value, keep) {
    var c = window.cordova;
    if (!c || !c.callbackFromNative) return;
    // Android status codes: 1 = OK, 2 = class not found, 9 = error
    c.callbackFromNative(id, ok === true, ok === true ? 1 : ok === 'missing' ? 2 : 9, value === undefined || value === null ? [] : [value], !!keep);
  }
  function exec() {
    var a = Array.prototype.slice.call(arguments);
    if (a.length === 5) a.shift();      // bridge secret (Cordova 3.6 and newer)
    var service = a[0], action = a[1], id = a[2], args = JSON.parse(a[3] || '[]');
    var svc = services[service], fn = svc && svc[action];
    // Always answer later: Android never calls back inside exec().
    Promise.resolve().then(function () {
      if (!fn) {
        console.warn('Android plugin not available: ' + service + '.' + action);
        return answer(id, 'missing', svc ? 'Invalid action' : 'Class not found');
      }
      var streaming = fn.length > 1;
      return Promise.resolve(fn(args, function (v, end) { answer(id, true, v, !end); })).then(function (v) { if (!streaming) answer(id, true, v); });
    }).catch(function (e) { answer(id, false, e instanceof Error ? e.message : e); });
    return '';
  }
  window._cordovaNative = { exec: exec, retrieveJsMessages: function () { return ''; }, setNativeToJsBridgeMode: function () {} };
  var realPrompt = window.prompt;
  window.prompt = function (msg, def) {
    if (typeof def === 'string') {
      if (def.indexOf('gap_init:') === 0) return '1';
      if (def.indexOf('gap:') === 0) { var p = JSON.parse(def.slice(4)); return exec.apply(null, p.concat([msg])); }
      if (/^gap_(bridge_mode|poll)/.test(def)) return '';
    }
    return realPrompt.apply(window, arguments);
  };
  if (cfg.kind !== 'capacitor') return;

  // ================================================================ Capacitor
  // The APK's own native-bridge.js runs after this and talks to window.androidBridge.
  var prefs = cookiePrefs('CapacitorStorage.');
  var DIRS = { DOCUMENTS: paths.docs, DATA: paths.data, LIBRARY: paths.data, CACHE: paths.cache, EXTERNAL: paths.docs, EXTERNAL_STORAGE: paths.docs, EXTERNAL_CACHE: paths.cache, TEMPORARY: paths.temp };
  function cp(o, k, d) { var p = o[k || 'path'] || '', dir = o[d || 'directory']; return dir ? join(DIRS[dir] || paths.docs, p.replace(/^\/+/, '')) : plain(p); }
  function msg(m) { return function (e) { throw { message: m[e] || String(e) }; }; }
  var fsErr = msg({ NOT_FOUND: 'File does not exist', PATH_EXISTS: 'Directory exists', INVALID_MODIFICATION: 'The operation is not allowed (is the directory empty?)' });
  function info(p, s) { return { name: p.split('/').pop(), type: s.dir ? 'directory' : 'file', size: s.size, ctime: s.ctime, mtime: s.mtime, uri: fileUrl(p) }; }
  function write(o, append) {
    var p = cp(o);
    return native('fsWrite', { path: p, data: o.encoding ? utf8B64(o.data) : String(o.data).replace(/^data:[^,]*,/, ''), append: append, truncate: append ? undefined : 0, mkdir: !!o.recursive })
      .then(function () { return { uri: fileUrl(p) }; }, fsErr);
  }
  function move(o, copy) {
    var to = cp({ path: o.to, directory: o.toDirectory || o.directory });
    return native('fsMove', { from: cp({ path: o.from, directory: o.directory }), to: to, copy: copy }).then(function () { return { uri: fileUrl(to) }; }, fsErr);
  }
  function net(n) { return { connected: n.type !== 'none', connectionType: n.type }; }
  function granted(k) { return function () { var r = {}; r[k] = 'granted'; return r; }; }
  function capHttp(o) {
    var u = new URL(o.url), h = Object.assign({}, o.headers), body = o.data, b64 = false;
    Object.keys(o.params || {}).forEach(function (k) { [].concat(o.params[k]).forEach(function (v) { u.searchParams.append(k, v); }); });
    var type = Object.keys(h).filter(function (k) { return k.toLowerCase() === 'content-type'; }).map(function (k) { return h[k]; })[0] || '';
    if (o.dataType === 'file') b64 = true;
    else if (body != null && typeof body !== 'string') {
      if (type.indexOf('x-www-form-urlencoded') >= 0) body = new URLSearchParams(body).toString();
      else { body = JSON.stringify(body); if (!type) h['Content-Type'] = 'application/json'; }
    }
    var binary = o.responseType === 'blob' || o.responseType === 'arraybuffer';
    return native('http', { url: u.href, method: (o.method || 'GET').toUpperCase(), headers: h, body: body, base64: b64, binary: binary, timeout: o.readTimeout ? o.readTimeout / 1000 : undefined }).then(function (r) {
      var d = r.data;
      if (!binary && (o.responseType === 'json' || /json/.test(r.headers['Content-Type'] || ''))) { try { d = JSON.parse(d); } catch (e) {} }
      return { status: r.status, headers: r.headers, url: r.url, data: d };
    }, msg({}));
  }
  var events = {   // plugin -> event -> [native event, data mapper]
    App: { appStateChange: [['pause', function () { return { isActive: false }; }], ['resume', function () { return { isActive: true }; }]], pause: [['pause', Object]], resume: [['resume', Object]], backButton: [['capBack', Object]] },
    Network: { networkStatusChange: [['network', net]] },
    Keyboard: { keyboardWillShow: [['keyboardShow', kb]], keyboardDidShow: [['keyboardShow', kb]], keyboardWillHide: [['keyboardHide', Object]], keyboardDidHide: [['keyboardHide', Object]] }
  };
  function kb(d) { return { keyboardHeight: d.height }; }
  var plugins = {
    App: { exitApp: function () { quiet('exit'); }, minimizeApp: function () { quiet('exit'); }, getInfo: function () { return { name: cfg.label, id: cfg.package, build: String(cfg.build), version: cfg.version }; },
      getState: function () { return { isActive: !document.hidden }; }, getLaunchUrl: function () { return {}; }, toggleBackButtonHandler: function () {} },
    Browser: { open: function (o) { return native('open', { url: o.url }); }, close: function () {} },
    Clipboard: { write: function (o) { return native('clipSet', { text: o.string || o.url || '' }); }, read: function () { return native('clipGet').then(function (t) { return { value: t, type: 'text/plain' }; }); } },
    Device: { getId: function () { return { identifier: env.uuid, uuid: env.uuid }; }, getInfo: function () { return { name: env.deviceName, model: env.model, platform: 'android', operatingSystem: 'android', osVersion: '13', androidSDKVersion: 33, manufacturer: 'Apple', isVirtual: false, webViewVersion: '120.0.0.0' }; },
      getBatteryInfo: function () { return native('battery').then(function (b) { return { batteryLevel: b.level, isCharging: b.charging }; }); }, getLanguageCode: function () { return { value: navigator.language.split('-')[0] }; }, getLanguageTag: function () { return { value: navigator.language }; } },
    Dialog: { alert: function (o) { return native('dialog', { title: o.title || '', text: o.message, buttons: [o.buttonTitle || 'OK'] }).then(function () {}); },
      confirm: function (o) { return native('dialog', { title: o.title || '', text: o.message, buttons: [o.cancelButtonTitle || 'Cancel', o.okButtonTitle || 'OK'] }).then(function (r) { return { value: r.index === 1 }; }); },
      prompt: function (o) { return native('dialog', { title: o.title || '', text: o.message, input: o.inputText || '', buttons: [o.cancelButtonTitle || 'Cancel', o.okButtonTitle || 'OK'] }).then(function (r) { return { value: r.index === 1 ? r.text : '', cancelled: r.index !== 1 }; }); } },
    Filesystem: { checkPermissions: granted('publicStorage'), requestPermissions: granted('publicStorage'),
      readFile: function (o) { return native('fsRead', { path: cp(o) }).then(function (d) { return { data: o.encoding ? b64Utf8(d) : d }; }, fsErr); },
      writeFile: function (o) { return write(o, false); }, appendFile: function (o) { return write(o, true); },
      deleteFile: function (o) { return native('fsRemove', { path: cp(o) }).then(function () {}, fsErr); },
      mkdir: function (o) { return stat(cp(o)).then(function (s) { if (s.exists) throw 'PATH_EXISTS'; return native('fsMkdir', { path: cp(o), recursive: !!o.recursive }); }).then(function () {}, fsErr); },
      rmdir: function (o) { return native('fsRemove', { path: cp(o), recursive: !!o.recursive }).then(function () {}, fsErr); },
      readdir: function (o) { var p = cp(o); return native('fsList', { path: p }).then(function (l) { return { files: l.map(function (s) { return info(p + '/' + s.name, s); }) }; }, fsErr); },
      getUri: function (o) { return { uri: fileUrl(cp(o)) }; },
      stat: function (o) { var p = cp(o); return stat(p).then(function (s) { if (!s.exists) throw 'NOT_FOUND'; return info(p, s); }).catch(fsErr); },
      rename: function (o) { return move(o, false).then(function () {}); }, copy: function (o) { return move(o, true); } },
    Haptics: { impact: function (o) { return native('haptic', { style: o.style || 'HEAVY' }); }, notification: function (o) { return native('haptic', { style: o.type || 'SUCCESS' }); }, vibrate: function () { return native('vibrate'); }, selectionStart: function () {}, selectionEnd: function () {}, selectionChanged: function () { return native('haptic', { style: 'selection' }); } },
    Keyboard: { hide: function () { return native('hideKeyboard'); }, show: function () {}, setAccessoryBarVisible: function () {}, setScroll: function () {}, setStyle: function () {}, setResizeMode: function () {}, getResizeMode: function () { return { mode: 'native' }; } },
    Network: { getStatus: function () { return native('network').then(net); } },
    Preferences: { configure: function (o) { prefs = cookiePrefs((o.group || 'CapacitorStorage') + '.'); }, get: function (o) { return { value: prefs.get(o.key) }; }, set: function (o) { prefs.set(o.key, o.value); }, remove: function (o) { prefs.del(o.key); }, clear: function () { prefs.keys().forEach(prefs.del); }, keys: function () { return { keys: prefs.keys() }; }, migrate: function () { return { migrated: [], existing: [] }; }, removeOld: function () {} },
    ScreenOrientation: { orientation: function () { return { type: innerWidth > innerHeight ? 'landscape-primary' : 'portrait-primary' }; }, lock: function (o) { return native('orientation', { to: o.orientation }); }, unlock: function () { return native('orientation', { to: 'any' }); } },
    Share: { canShare: function () { return { value: true }; }, share: function (o) { return native('share', { text: o.text || o.title || '', urls: [].concat(o.url || [], o.files || []) }).then(function (r) { if (!r.completed) throw { message: 'Share canceled' }; return { activityType: r.app }; }); } },
    SplashScreen: { show: function () {}, hide: function () { quiet('uncover'); } },
    StatusBar: { setStyle: function (o) { return native('statusBar', { light: o.style === 'DARK' }); }, setBackgroundColor: function (o) { return native('statusBar', { color: o.color }); }, show: bar({ hidden: false }), hide: bar({ hidden: true }), setOverlaysWebView: function (o) { return native('statusBar', { overlay: !!o.overlay }); }, getInfo: function () { return native('statusBar').then(function (s) { return { visible: !s.hidden, style: 'DEFAULT', overlays: s.overlay }; }); } },
    Toast: { show: function (o) { toast(o.text, o.duration === 'long' ? 3500 : 2000, o.position); } },
    CapacitorHttp: { request: capHttp }, CapacitorCookies: { getCookies: function () { return {}; }, setCookie: function (o) { document.cookie = o.key + '=' + encodeURIComponent(o.value) + '; path=' + (o.path || '/'); }, deleteCookie: function (o) { document.cookie = o.key + '=; max-age=0; path=/'; }, clearCookies: function () {}, clearAllCookies: function () {} },
    WebView: { getServerBasePath: function () { return { path: 'public' }; }, setServerBasePath: function () {}, setServerAssetPath: function () {}, persistServerBasePath: function () {} },
    Console: { log: function () {} }
  };
  plugins.Storage = plugins.Preferences;
  ['get', 'post', 'put', 'patch', 'delete'].forEach(function (m) { plugins.CapacitorHttp[m] = function (o) { return capHttp(Object.assign({}, o, { method: m })); }; });

  var active = {};
  window.androidBridge = {
    postMessage: function (raw) {
      var c = JSON.parse(raw), p = plugins[c.pluginId], o = c.options || {};
      function send(ok, v, save) {
        var r = { callbackId: c.callbackId, pluginId: c.pluginId, methodName: c.methodName, save: !!save, success: ok };
        if (ok) r.data = v === undefined || v === null ? {} : v; else r.error = typeof v === 'object' && v ? { message: v.message || String(v), code: v.code } : { message: String(v) };
        window.Capacitor.fromNative(r);
      }
      if (c.type === 'cordova') return;
      if (c.methodName === 'addListener') {
        var ev = (events[c.pluginId] || {})[o.eventName] || [];
        active[c.callbackId] = ev.map(function (e) { var f = on(e[0], function (d) { send(true, e[1](d || {}), true); }); return function () { off(e[0], f); }; });
        active[c.callbackId].plugin = c.pluginId;
        return;
      }
      if (c.methodName === 'removeListener') { (active[o.callbackId] || []).forEach(function (f) { f(); }); delete active[o.callbackId]; return; }
      if (c.methodName === 'removeAllListeners') {
        Object.keys(active).forEach(function (k) { if (active[k].plugin === c.pluginId) { active[k].forEach(function (f) { f(); }); delete active[k]; } });
        return Promise.resolve().then(function () { send(true); });
      }
      var fn = p && p[c.methodName];
      Promise.resolve().then(function () {
        if (!fn) throw { message: '"' + c.pluginId + '" plugin is not implemented on this device', code: 'UNIMPLEMENTED' };
        return fn(o);
      }).then(function (v) { send(true, v); }, function (e) { send(false, e); });
    }
  };
  var C = window.Capacitor = { DEBUG: false, isLoggingEnabled: false, Plugins: {} };
  window.CapacitorNativeConfig = { cookiesEnabled: false, httpEnabled: false };
  // Naming the platform lets plugins without a native part here use their web version.
  window.CapacitorCustomPlatform = { name: 'android', plugins: {} };
  window.WEBVIEW_SERVER_URL = 'app://localhost';
  window.__a2iCapacitorReady = function () {
    delete window.__a2iCapacitorReady;
    C = window.Capacitor;
    C.convertFileSrc = function (p) { return p ? localUrl(p.charAt(0) === '/' ? 'file://' + p : p) : p; };
    if (cfg.config && cfg.config.plugins && cfg.config.plugins.CapacitorHttp && cfg.config.plugins.CapacitorHttp.enabled) C.isPluginAvailable = C.isPluginAvailable || function (n) { return !!plugins[n]; };
    C.PluginHeaders = Object.keys(plugins).map(function (name) {
      var P = C.Plugins[name] = C.Plugins[name] || {};
      P.addListener = function (ev, cb) { return C.addListener(name, ev, cb); };
      P.removeAllListeners = function () { return C.nativePromise(name, 'removeAllListeners', {}); };
      var methods = Object.keys(plugins[name]).map(function (m) {
        P[m] = function (o) { return C.nativePromise(name, m, o); };
        return { name: m, rtype: 'promise' };
      });
      return { name: name, methods: methods.concat([{ name: 'addListener' }, { name: 'removeListener' }, { name: 'removeAllListeners', rtype: 'promise' }]) };
    });
  };
})();
