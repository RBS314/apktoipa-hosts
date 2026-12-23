import { Capacitor, registerPlugin } from '@capacitor/core';
import { App } from '@capacitor/app';
import { Preferences } from '@capacitor/preferences';
import { Filesystem, Directory, Encoding } from '@capacitor/filesystem';
import { Device } from '@capacitor/device';
import { Network } from '@capacitor/network';
import { StatusBar, Style } from '@capacitor/status-bar';
import { CapacitorHttp } from '@capacitor/core';
window.ASSET = 'https://localhost/';
const Fallback = registerPlugin('OnlyWeb', { web: () => ({ hi: async () => ({ v: 'web' }) }) });
const Missing = registerPlugin('Nowhere');
runChecks('capacitor', Object.assign({
  platform: async () => Capacitor.getPlatform() + ' native=' + Capacitor.isNativePlatform(),
  preferences: async () => { await Preferences.set({ key: 'k', value: 'v' }); return (await Preferences.get({ key: 'k' })).value === 'v'; },
  prefMissing: async () => (await Preferences.get({ key: 'zz' })).value === null,
  filesystem: async () => { await Filesystem.writeFile({ path: 'd/a.txt', data: 'héllo ✓', directory: Directory.Data, encoding: Encoding.UTF8, recursive: true });
    return (await Filesystem.readFile({ path: 'd/a.txt', directory: Directory.Data, encoding: Encoding.UTF8 })).data === 'héllo ✓'; },
  fsMissing: async () => { try { await Filesystem.readFile({ path: 'no', directory: Directory.Data }); return false; } catch (e) { return e.message; } },
  fsAsImage: async () => { const b = await (await fetch('data/pic.png')).arrayBuffer(); let s = ''; new Uint8Array(b).forEach((x) => (s += String.fromCharCode(x)));
    const { uri } = await Filesystem.writeFile({ path: 'p.png', data: btoa(s), directory: Directory.Data });
    return new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i.width); i.onerror = () => no(new Error('image')); i.src = Capacitor.convertFileSrc(uri); }); },
  device: async () => (await Device.getInfo()).model,
  network: async () => (await Network.getStatus()).connectionType,
  statusBar: async () => { await StatusBar.setStyle({ style: Style.Dark }); return true; },
  listener: async () => { const h = await App.addListener('backButton', () => {}); await h.remove(); return true; },
  http: async () => (await CapacitorHttp.get({ url: 'https://example.com/' })).status === 200,
  webFallback: async () => (await Fallback.hi()).v === 'web',
  missingPluginRejects: async () => { try { await Missing.go(); return false; } catch (e) { return true; } },
}, webChecks));
