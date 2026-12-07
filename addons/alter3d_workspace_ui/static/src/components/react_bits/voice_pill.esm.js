/* License LGPL-3.0 or later; VoicePill active audio waveform capsule (Dark / Light / Mix). */

import {Component, onWillUnmount, useState} from "@odoo/owl";

const BAR_COUNT = 12;

function formatElapsed(ms) {
    const totalSec = Math.max(0, Math.floor(ms / 1000));
    const min = String(Math.floor(totalSec / 60)).padStart(2, "0");
    const sec = String(totalSec % 60).padStart(2, "0");
    return `${min}:${sec}`;
}

export class VoicePill extends Component {
    setup() {
        this.state = useState({
            active: false,
            elapsedMs: 0,
            levels: new Array(BAR_COUNT).fill(0.24),
            hasLiveMic: false,
            transcript: "",
        });

        this._raf = 0;
        this._timer = 0;
        this._startedAt = 0;
        this._stream = null;
        this._audioCtx = null;
        this._analyser = null;
        this._freqData = null;
        this._mediaRecorder = null;
        this._chunks = [];
        this._recognition = null;
        this._stopping = false;

        onWillUnmount(() => {
            this._teardownMedia();
        });
    }

    get isActive() {
        return Boolean(this.state.active || this.props.recording);
    }

    get isReducedMotion() {
        const media =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
                : false;
        return (
            media ||
            Boolean(this.props.disableAnimations) ||
            (typeof document !== "undefined" && document.documentElement?.dataset?.alterMotion === "none")
        );
    }

    get rootClass() {
        return [
            "alter-voice-pill",
            this.isActive ? "is-active" : "is-idle",
            this.props.disabled ? "is-disabled" : "",
            this.props.className || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    get elapsedLabel() {
        return formatElapsed(this.state.elapsedMs);
    }

    get idleLabel() {
        return this.props.label || "Voice memo";
    }

    get stopAriaLabel() {
        return this.props.stopLabel || "Stop";
    }

    get cancelAriaLabel() {
        return this.props.cancelLabel || "Cancel";
    }

    barStyle(lvl) {
        const pct = Math.round(Math.min(1, Math.max(0.16, lvl)) * 100);
        return `height:${pct}%;`;
    }

    _teardownMedia() {
        if (this._raf) {
            cancelAnimationFrame(this._raf);
            this._raf = 0;
        }
        if (this._timer) {
            window.clearInterval(this._timer);
            this._timer = 0;
        }
        if (this._recognition) {
            try {
                this._recognition.onresult = null;
                this._recognition.onerror = null;
                this._recognition.stop();
            } catch {
                // Ignore
            }
            this._recognition = null;
        }
        if (this._mediaRecorder && this._mediaRecorder.state !== "inactive") {
            try {
                this._mediaRecorder.stop();
            } catch {
                // Ignore
            }
        }
        this._mediaRecorder = null;
        if (this._stream) {
            try {
                for (const track of this._stream.getTracks()) {
                    track.stop();
                }
            } catch {
                // Ignore
            }
            this._stream = null;
        }
        if (this._audioCtx) {
            try {
                this._audioCtx.close();
            } catch {
                // Ignore
            }
            this._audioCtx = null;
        }
        this._analyser = null;
        this._freqData = null;
    }

    _startWaveformLoop() {
        const tick = (now) => {
            if (!this.state.active) {
                return;
            }
            const t = (now - this._startedAt) * 0.004;
            const next = new Array(BAR_COUNT);
            if (this._analyser && this._freqData) {
                this._analyser.getByteFrequencyData(this._freqData);
                const step = Math.max(1, Math.floor(this._freqData.length / BAR_COUNT));
                for (let i = 0; i < BAR_COUNT; i++) {
                    const v = this._freqData[Math.min(this._freqData.length - 1, i * step)] / 255;
                    next[i] = Math.max(0.18, Math.min(1, v * 1.25));
                }
            } else if (this.isReducedMotion) {
                for (let i = 0; i < BAR_COUNT; i++) {
                    next[i] = i % 2 === 0 ? 0.55 : 0.35;
                }
            } else {
                for (let i = 0; i < BAR_COUNT; i++) {
                    const wave =
                        0.45 +
                        0.34 * Math.sin(t * 1.4 + i * 0.65) +
                        0.16 * Math.cos(t * 2.3 - i * 0.9);
                    next[i] = Math.max(0.18, Math.min(1, wave));
                }
            }
            this.state.levels = next;
            this._raf = requestAnimationFrame(tick);
        };
        this._raf = requestAnimationFrame(tick);
    }

    async onStartClick() {
        if (this.props.disabled || this.state.active) {
            return;
        }
        this._stopping = false;
        this._chunks = [];
        this.state.active = true;
        this.state.elapsedMs = 0;
        this.state.transcript = "";
        this.state.hasLiveMic = false;
        this._startedAt = performance.now();
        this.props.onRecordStart?.();

        this._timer = window.setInterval(() => {
            if (this.state.active) {
                this.state.elapsedMs = performance.now() - this._startedAt;
            }
        }, 200);

        // Optional SpeechRecognition if supported & enabled
        if (this.props.autoTranscribe !== false && typeof window !== "undefined") {
            const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
            if (SpeechRec) {
                try {
                    const rec = new SpeechRec();
                    rec.continuous = true;
                    rec.interimResults = true;
                    rec.onresult = (ev) => {
                        let full = "";
                        let isFinal = false;
                        for (let i = 0; i < ev.results.length; i++) {
                            full += ev.results[i][0]?.transcript || "";
                            if (ev.results[i].isFinal) {
                                isFinal = true;
                            }
                        }
                        const trimmed = full.trim();
                        this.state.transcript = trimmed;
                        if (trimmed) {
                            this.props.onTranscript?.(trimmed, isFinal);
                        }
                    };
                    rec.onerror = () => {};
                    rec.start();
                    this._recognition = rec;
                } catch {
                    this._recognition = null;
                }
            }
        }

        // Try live microphone AnalyserNode + MediaRecorder, fallback cleanly if unavailable
        if (typeof navigator !== "undefined" && navigator.mediaDevices?.getUserMedia) {
            try {
                const stream = await navigator.mediaDevices.getUserMedia({audio: true});
                if (!this.state.active) {
                    for (const tr of stream.getTracks()) {
                        tr.stop();
                    }
                    return;
                }
                this._stream = stream;
                this.state.hasLiveMic = true;
                const AudioCtx = window.AudioContext || window.webkitAudioContext;
                if (AudioCtx) {
                    const ctx = new AudioCtx();
                    const src = ctx.createMediaStreamSource(stream);
                    const analyser = ctx.createAnalyser();
                    analyser.fftSize = 64;
                    src.connect(analyser);
                    this._audioCtx = ctx;
                    this._analyser = analyser;
                    this._freqData = new Uint8Array(analyser.frequencyBinCount);
                }
                if (typeof MediaRecorder !== "undefined") {
                    const recorder = new MediaRecorder(stream);
                    recorder.ondataavailable = (ev) => {
                        if (ev.data && ev.data.size > 0) {
                            this._chunks.push(ev.data);
                        }
                    };
                    recorder.start();
                    this._mediaRecorder = recorder;
                }
            } catch {
                // Organic waveform fallback continues seamlessly
                this.state.hasLiveMic = false;
            }
        }

        if (this.state.active) {
            this._startWaveformLoop();
        }
    }

    async onStopClick() {
        if (!this.state.active || this._stopping) {
            return;
        }
        this._stopping = true;
        const durationMs = Math.max(0, Math.round(performance.now() - this._startedAt));
        const levels = [...this.state.levels];
        const transcript = this.state.transcript;

        let audioBlob = null;
        if (this._mediaRecorder && this._mediaRecorder.state !== "inactive") {
            audioBlob = await new Promise((resolve) => {
                const rec = this._mediaRecorder;
                rec.onstop = () => {
                    resolve(this._chunks.length ? new Blob(this._chunks, {type: rec.mimeType || "audio/webm"}) : null);
                };
                try {
                    rec.stop();
                } catch {
                    resolve(null);
                }
            });
        }

        this.state.active = false;
        this._teardownMedia();
        this.state.levels = new Array(BAR_COUNT).fill(0.24);
        this.props.onRecordStop?.({durationMs, audioBlob, levels, transcript});
        if (transcript) {
            this.props.onTranscript?.(transcript, true);
        }
    }

    onCancelClick() {
        if (!this.state.active) {
            return;
        }
        this.state.active = false;
        this._teardownMedia();
        this.state.elapsedMs = 0;
        this.state.transcript = "";
        this.state.levels = new Array(BAR_COUNT).fill(0.24);
        this.props.onRecordCancel?.();
    }
}

VoicePill.template = "alter3d_workspace_ui.VoicePill";
VoicePill.props = {
    label: {type: String, optional: true},
    stopLabel: {type: String, optional: true},
    cancelLabel: {type: String, optional: true},
    recording: {type: Boolean, optional: true},
    autoTranscribe: {type: Boolean, optional: true},
    onRecordStart: {type: Function, optional: true},
    onRecordStop: {type: Function, optional: true},
    onRecordCancel: {type: Function, optional: true},
    onTranscript: {type: Function, optional: true},
    disabled: {type: Boolean, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    className: {type: String, optional: true},
};
