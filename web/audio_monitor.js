// Live listening is a local USB audio stream, not the pedal's MIDI level meters.
// Never monitor an arbitrary microphone or route it back into GP-5 USB playback.
import { GP5_AUDIO, RAW_AUDIO, audioError, gp5Input } from './audio_input.js?v=1.21.28';

const ALIASES = /^(default|communications)$/;
export function computerOutputs(devices) {
  return devices.filter(d => d.kind === 'audiooutput' && d.deviceId && !GP5_AUDIO.test(d.label) && d.deviceId !== 'communications');
}
export function monitorOutput(devices, preferred = '') {
  const available = computerOutputs(devices);
  return available.find(d => d.deviceId === preferred && preferred) ||
    available.find(d => d.deviceId === 'default') ||
    available.find(d => !ALIASES.test(d.deviceId)) || null;
}
const defaultIsPedal = devices => {
  const outputs = devices.filter(d => d.kind === 'audiooutput' && d.label);
  return outputs.some(d => d.deviceId === 'default' && GP5_AUDIO.test(d.label)) ||
    (outputs.length > 0 && outputs.every(d => GP5_AUDIO.test(d.label)));
};
const release = stream => stream?.getTracks().forEach(t => t.stop());

export class AudioMonitor {
  constructor({ media = globalThis.navigator?.mediaDevices, Context = globalThis.AudioContext, changed = () => {} } = {}) {
    Object.assign(this, { media, Context, changed, session: null, preferred: '', volume: 25, devices: [], message: '' });
    this.media?.addEventListener?.('devicechange', () => this.checkDevices());
  }
  get active() { return !!this.session?.playing; }
  get busy() { return !!this.session && (!this.session.playing || this.session.switching); }
  get supported() { return !!(this.media?.getUserMedia && this.media?.enumerateDevices && this.Context); }
  get canSelect() { return typeof this.Context?.prototype?.setSinkId === 'function'; }
  report(message = '') { this.message = message; this.changed(); }
  async start() {
    if (this.session) return;
    if (!this.supported) { this.report('USB monitoring requires Chrome or Edge on a computer.'); return; }
    const s = { playing: false, switching: false, stream: null, ctx: null, source: null, gain: null, output: '' };
    this.session = s; this.report('Opening GP-5 USB audio…');
    const current = () => this.session === s;
    try {
      let devices = await this.media.enumerateDevices();
      if (!current()) return;
      let input = gp5Input(devices);
      // Device names may be hidden before permission. Open a silent, short-lived
      // permission stream only then, release it, and never connect it to speakers.
      if (!input && devices.some(d => d.kind === 'audioinput' && !d.label)) {
        this.report('Allow audio access to identify the GP-5.');
        const probe = await this.media.getUserMedia({ audio: RAW_AUDIO });
        try {
          if (!current()) return;
          s.stream = probe;
          devices = await this.media.enumerateDevices();
        } finally { release(probe); s.stream = null; }
        if (!current()) return;
        input = gp5Input(devices);
      }
      if (!input) throw new Error('GP-5 USB audio input not found. Connect the pedal via USB and check your sound settings.');
      const stream = await this.media.getUserMedia({ audio: { ...RAW_AUDIO, deviceId: { exact: input } } });
      if (!current()) { release(stream); return; }
      s.stream = stream; s.input = input;
      const track = stream.getAudioTracks()[0];
      if (!track || track.readyState === 'ended') throw new Error('The GP-5 audio input is unavailable.');
      // A device may vanish while the browser asks for permission. Never fall
      // back to the default mic even if an implementation ignores deviceId.
      const actual = track.getSettings?.().deviceId;
      if (actual && actual !== input) throw new Error('The selected GP-5 audio input changed. Reconnect and try again.');
      track.addEventListener?.('ended', () => { if (current()) this.stop('GP-5 audio disconnected.'); });
      devices = await this.media.enumerateDevices();
      if (!current()) return;
      this.devices = devices;
      const out = monitorOutput(devices, this.preferred);
      if (!this.canSelect && defaultIsPedal(devices)) throw new Error('Choose your computer speakers or headphones in system Sound settings first.');
      if (this.canSelect && !out && defaultIsPedal(devices)) throw new Error('No computer speakers or headphones found. Select a different system output.');
      // Match the capture sample rate (Chrome rejects mismatched stream rates).
      const rate = track.getSettings?.().sampleRate || 48000;
      const ctx = s.ctx = new this.Context({ latencyHint: 'interactive', sampleRate: rate });
      if (this.canSelect && out && out.deviceId !== 'default') await ctx.setSinkId(out.deviceId);
      if (!current()) return;
      s.output = this.canSelect && out ? out.deviceId : '';
      this.preferred = s.output;
      const gain = s.gain = ctx.createGain();
      gain.gain.value = 0;   // no audible output until the route is ready
      s.source = ctx.createMediaStreamSource(stream);
      s.source.connect(gain); gain.connect(ctx.destination);
      await ctx.resume();
      if (!current()) return;
      if (ctx.state !== 'running') throw new Error('Audio is blocked. Press Monitor Audio again.');
      s.playing = true;
      this.setVolume(this.volume);
      this.report('USB audio on');
    } catch (e) {
      if (current()) this.stop(audioError(e, { again: 'Monitor Audio', where: 'system Sound settings' }));
    }
  }
  setVolume(value) {
    const n = Number(value);
    this.volume = Number.isFinite(n) ? Math.max(0, Math.min(100, n)) : 25;
    const s = this.session;
    if (s?.playing && !s.switching) s.gain.gain.setTargetAtTime(this.volume / 100, s.ctx.currentTime, 0.01);
  }
  async selectOutput(id) {
    const s = this.session;
    if (!s?.playing || s.switching || !this.canSelect || id === s.output) return;
    if (!computerOutputs(this.devices).some(d => d.deviceId === id)) return;
    s.switching = true;
    // Mute while opening an output and never continue on an unverified sink.
    s.gain.gain.cancelScheduledValues(s.ctx.currentTime);
    s.gain.gain.setValueAtTime(0, s.ctx.currentTime);
    this.report('Changing audio output…');
    try {
      await s.ctx.setSinkId(id === 'default' ? '' : id);
      if (this.session !== s) return;
      s.output = this.preferred = id;
      s.switching = false; this.setVolume(this.volume); this.report('USB audio on');
    } catch (e) {
      if (this.session === s) this.stop('Could not open that output. Check your sound settings and restart monitoring.');
    }
  }
  async checkDevices() {
    const s = this.session;
    if (!s?.playing) return;
    try {
      const devices = await this.media.enumerateDevices();
      if (this.session !== s) return;
      // Stops rather than silently changing to a new default device.
      if (!devices.some(d => d.kind === 'audioinput' && d.deviceId === s.input && GP5_AUDIO.test(d.label)) ||
          (s.output && !computerOutputs(devices).some(d => d.deviceId === s.output)) ||
          ((!s.output || s.output === 'default') && defaultIsPedal(devices))) {
        this.stop('Audio device changed. Restart monitoring.'); return;
      }
      this.devices = devices; this.changed();
    } catch { if (this.session === s) this.stop('Audio device changed. Restart monitoring.'); }
  }
  stop(message = '') {
    const s = this.session;
    this.session = null;
    if (s) {
      // Stop synchronously, even while permission, routing or resume is pending.
      try { s.gain?.disconnect(); s.source?.disconnect(); } catch { /* already closed */ }
      release(s.stream);
      if (s.ctx) try { Promise.resolve(s.ctx.close()).catch(() => {}); } catch { /* closed */ }
    }
    this.report(message);
  }
}

export function mountAudioMonitor(root, { available, blocked = () => false, toast = () => {} }) {
  const button = root.querySelector('[data-monitor-toggle]'), label = root.querySelector('[data-monitor-label]');
  const controls = root.querySelector('[data-monitor-controls]'), volume = root.querySelector('[data-monitor-volume]');
  const output = root.querySelector('[data-monitor-output]'), status = root.querySelector('[data-monitor-status]');
  const monitor = new AudioMonitor({ changed: render });
  function render() {
    root.hidden = !available();
    const on = monitor.active, busy = monitor.busy;
    button.textContent = on || busy ? 'Stop monitoring' : 'Monitor Audio';
    button.setAttribute('aria-pressed', String(on || busy));
    controls.hidden = !on;
    volume.value = String(monitor.volume);
    label.textContent = monitor.volume + '%';
    const options = computerOutputs(monitor.devices);
    output.hidden = !monitor.canSelect || !options.length;
    output.disabled = busy;
    output.replaceChildren(...options.map(d => new Option(d.label || 'Computer audio output', d.deviceId)));
    output.value = monitor.session?.output || '';
    output.title = options.find(d => d.deviceId === output.value)?.label || 'Monitor output';
    status.textContent = monitor.message;
    status.hidden = !monitor.message;
  }
  button.onclick = () => {
    if (monitor.session) monitor.stop();
    else if (!available()) return;
    else if (blocked()) toast('Finish the current operation and stop Looper audio before monitoring.', 'bad');
    else monitor.start();
  };
  volume.oninput = () => { monitor.setVolume(volume.value); label.textContent = monitor.volume + '%'; };
  output.onchange = () => monitor.selectOutput(output.value);
  return { get active() { return !!monitor.session; }, update: render, stop: () => monitor.stop() };
}
