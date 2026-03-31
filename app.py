#!/usr/bin/env python3
"""
Safakura — Speech Enhancement App
Powered by LavaSR · Built for Apple Silicon
"""

import sys
import os

# ── Frozen bundle boot ─────────────────────────────────────────────────────────
# When launched via Finder there is no terminal, so errors are invisible.
# Redirect stdout/stderr to ~/Library/Logs/Qualitalk/qualitalk.log so crashes
# can be diagnosed.
if getattr(sys, "frozen", False):
    _log_dir = os.path.expanduser("~/Library/Logs/Safakura")
    os.makedirs(_log_dir, exist_ok=True)
    _log_path = os.path.join(_log_dir, "safakura.log")
    try:
        _fh = open(_log_path, "a", buffering=1)
        sys.stdout = _fh
        sys.stderr = _fh
        print(f"[boot] Safakura starting, pid={os.getpid()}, "
              f"executable={sys.executable}", flush=True)
    except Exception:
        pass  # Never crash before the UI starts

    # ── Suppress Tk's interactive console window ──────────────────────────────
    # Tk 8.6 creates a console window (with a menu bar) when launched as a
    # macOS .app. On macOS 26 Tahoe, building that menu bar triggers a new
    # NSMenuItem assertion and kills the process with SIGABRT.
    # Monkey-patching the Tcl "console" command to a no-op after Tk initialises
    # is too late (crash is in __init__), so we neutralise it at the Tcl level
    # by injecting an empty ConsoleInit proc via the TK_LIBRARY override.
    # As a belt-and-suspenders measure we also override at the Python level:
    import tkinter as _tk_pre
    _real_Tk_init = _tk_pre.Tk.__init__

    def _safe_Tk_init(self, *args, **kwargs):
        _real_Tk_init(self, *args, **kwargs)
        # After Tk is up, silence any remaining console command
        try:
            self.tk.eval("proc ::tk::ConsoleInit {} {}")
            self.tk.eval("proc console args {}")
        except Exception:
            pass

    _tk_pre.Tk.__init__ = _safe_Tk_init

import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, messagebox
import threading
import os
import time
import math
import tempfile
import subprocess
from pathlib import Path
import soundfile as sf
import numpy as np

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")

# ─── Palette ──────────────────────────────────────────────────────────────────
LAVA_RED     = "#E8452C"
LAVA_ORANGE  = "#F47B3A"
LAVA_AMBER   = "#F5A623"
BG_DEEP      = "#0D0D0F"
BG_CARD      = "#18181C"
BG_RAISED    = "#222228"
BG_BORDER    = "#2E2E38"
TEXT_PRIMARY = "#F2F0EC"
TEXT_DIM     = "#7A7A8C"
TEXT_MUTED   = "#45454F"
SUCCESS      = "#3FD991"
PLAY_GREEN   = "#2ECC71"

FONT_TITLE   = ("SF Pro Display", 26, "bold")
FONT_HEADING = ("SF Pro Display", 14, "bold")
FONT_BODY    = ("SF Pro Text", 13)
FONT_SMALL   = ("SF Pro Text", 11)
FONT_MONO    = ("SF Mono", 11)
FONT_LABEL   = ("SF Pro Text", 10, "bold")


# ─── Audio Playback ───────────────────────────────────────────────────────────

class AudioPlayer:
    """
    sounddevice-based player.
    Audio lives as a numpy array; seeking = atomically moving an int read pointer.
    Supports instant scrubbing with zero restarts.
    """

    def __init__(self):
        self._stream   = None
        self._samples: np.ndarray | None = None   # (N,) float32 mono
        self._sr:  int = 44100
        self._pos: int = 0          # current read head in samples
        self._playing  = False
        self._on_done  = None
        self._lock     = threading.Lock()

    # ── load ──

    def load(self, samples: np.ndarray, sr: int):
        self.stop()
        s = samples.astype(np.float32)
        if s.ndim > 1:
            s = s.mean(axis=1)
        with self._lock:
            self._samples = s
            self._sr      = sr
            self._pos     = 0

    # ── play ──

    def play(self, on_done=None):
        if self._samples is None:
            return
        self.stop()
        self._on_done = on_done
        self._playing = True

        try:
            import sounddevice as sd
        except ImportError:
            self._play_fallback(on_done)
            return

        def _callback(outdata, frames, time_info, status):
            with self._lock:
                if self._samples is None or self._pos >= len(self._samples):
                    outdata[:] = 0
                    raise sd.CallbackStop()
                chunk = self._samples[self._pos : self._pos + frames]
                if len(chunk) < frames:
                    outdata[:len(chunk), 0] = chunk
                    outdata[len(chunk):, 0] = 0
                    self._pos += len(chunk)
                    raise sd.CallbackStop()
                outdata[:, 0] = chunk
                self._pos += frames

        def _finished():
            self._playing = False
            if self._on_done:
                self._on_done()

        self._stream = sd.OutputStream(
            samplerate=self._sr,
            channels=1,
            dtype="float32",
            callback=_callback,
            finished_callback=_finished)
        self._stream.start()

    def _play_fallback(self, on_done):
        import tempfile
        tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        sf.write(tmp.name, self._samples, self._sr)
        def _run():
            try:
                subprocess.run(["afplay", tmp.name],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            finally:
                self._playing = False
                if on_done:
                    on_done()
                try: os.unlink(tmp.name)
                except Exception: pass
        threading.Thread(target=_run, daemon=True).start()

    # ── seek ──

    def seek(self, seconds: float):
        """Move read pointer — works live during playback, no restart needed."""
        if self._samples is None:
            return
        with self._lock:
            self._pos = max(0, min(int(seconds * self._sr),
                                   len(self._samples) - 1))

    # ── stop ──

    def stop(self):
        # Grab and detach the stream immediately so the main thread never waits.
        stream = self._stream
        self._stream   = None
        self._playing  = False          # flag first — callback exits on next tick
        if stream is not None:
            def _close_stream():
                try:
                    stream.abort()      # abort() is faster than stop() — discards buffer
                    stream.close()
                except Exception:
                    pass
            threading.Thread(target=_close_stream, daemon=True).start()

    # ── properties ──

    @property
    def elapsed(self) -> float:
        if self._samples is None or self._sr == 0:
            return 0.0
        with self._lock:
            return self._pos / self._sr

    @property
    def is_playing(self) -> bool:
        return self._playing


# ─── Waveform Widget ──────────────────────────────────────────────────────────

def _hex_to_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def _lerp_color(c1: str, c2: str, t: float) -> str:
    r1,g1,b1 = _hex_to_rgb(c1)
    r2,g2,b2 = _hex_to_rgb(c2)
    r = int(r1 + (r2-r1)*t)
    g = int(g1 + (g2-g1)*t)
    b = int(b1 + (b2-b1)*t)
    return f"#{r:02x}{g:02x}{b:02x}"


class WaveformWidget(ctk.CTkFrame):
    """
    DAW-style bar waveform with live animated playhead.
    Bars show RMS amplitude per pixel column; playhead moves in real time.
    """

    BAR_GAP  = 1   # px gap between bars
    BAR_W    = 2   # px bar width
    PLAYHEAD_TICK = 30  # ms between playhead redraws

    def __init__(self, master, label: str, color: str, player: AudioPlayer, **kw):
        super().__init__(master, fg_color=BG_CARD, corner_radius=12,
                         border_color=BG_BORDER, border_width=1, **kw)
        self._color      = color
        self._color_dim  = _lerp_color(color, BG_CARD, 0.55)  # played-past tint
        self._player     = player
        self._path: str | None = None
        self._bars: list[float] = []   # pre-computed RMS amplitudes [0..1]
        self._duration: float  = 0.0
        self._is_playing = False

        self._idle_id  = None
        self._head_id  = None
        self._phase    = 0.0

        # ── Header ──
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=12, pady=(10, 0))
        ctk.CTkLabel(hdr, text=label.upper(), font=FONT_LABEL,
                     text_color=TEXT_MUTED).pack(side="left")
        self._time_lbl = ctk.CTkLabel(hdr, text="", font=FONT_MONO,
                                      text_color=TEXT_DIM)
        self._time_lbl.pack(side="right")

        # ── Canvas ──
        self._canvas = tk.Canvas(self, bg=BG_CARD, highlightthickness=0, height=90)
        self._canvas.pack(fill="x", padx=10, pady=(4, 6))
        self._canvas.bind("<Configure>", self._on_resize)
        self._canvas.bind("<Button-1>",        self._on_scrub_start)
        self._canvas.bind("<B1-Motion>",       self._on_scrub_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_scrub_release)

        # ── Buttons ──
        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=12, pady=(0, 12))

        self._play_btn = ctk.CTkButton(
            btn_row, text="▶  Play", height=32,
            fg_color=BG_RAISED, hover_color=BG_BORDER,
            text_color=TEXT_PRIMARY, font=FONT_SMALL,
            corner_radius=8, state="disabled",
            command=self._toggle_play)
        self._play_btn.pack(side="left")

        self._open_btn = ctk.CTkButton(
            btn_row, text="Show in Finder", height=32,
            fg_color="transparent", hover_color=BG_BORDER,
            text_color=TEXT_DIM, font=FONT_SMALL,
            corner_radius=8, state="disabled",
            border_width=1, border_color=BG_BORDER,
            command=self._open_finder)
        self._open_btn.pack(side="right")

        self._idle_anim()

    # ══ Public API ════════════════════════════════════════════════════════════

    def load(self, samples: np.ndarray, path: str | None = None,
             sr: int = 16000, duration: float | None = None):
        self._path     = path
        self._sr_loaded = sr
        self._duration = duration if duration else len(samples) / sr
        self._stop_idle()
        self._bars = []
        self._raw_samples = samples.astype(np.float32)
        peak = np.abs(self._raw_samples).max() or 1.0
        self._raw_samples /= peak
        # Load FULL audio into player from the saved WAV file.
        # The `samples` passed in are a downsampled visual preview (≤80 000 pts),
        # so playing them at the original sample rate produces white noise.
        if path:
            try:
                full_data, full_sr = sf.read(path, dtype="float32", always_2d=False)
                if full_data.ndim > 1:
                    full_data = full_data.mean(axis=1)
                self._player.load(full_data, full_sr)
            except Exception:
                self._player.load(self._raw_samples, sr)
        else:
            self._player.load(self._raw_samples, sr)
        self._rebuild_bars()
        self._draw_waveform()
        self._play_btn.configure(state="normal")
        if path:
            self._open_btn.configure(state="normal")
        self._update_time_label(0.0)

    def clear(self):
        self._path = None
        self._bars = []
        self._duration = 0.0
        self._is_playing = False
        self._stop_idle()
        self._stop_playhead()
        self._canvas.delete("all")
        self._play_btn.configure(state="disabled", text="▶  Play",
                                 fg_color=BG_RAISED)
        self._open_btn.configure(state="disabled")
        self._time_lbl.configure(text="")
        self._idle_anim()

    # ══ Bar computation ═══════════════════════════════════════════════════════

    def _rebuild_bars(self):
        """Compute one RMS value per bar column based on current canvas width."""
        w = self._canvas.winfo_width()
        if w < 4 or not hasattr(self, "_raw_samples"):
            return
        stride = self.BAR_W + self.BAR_GAP
        n_bars = max(1, w // stride)
        s = self._raw_samples
        n = len(s)
        self._bars = []
        for i in range(n_bars):
            lo = int(i / n_bars * n)
            hi = int((i+1) / n_bars * n)
            chunk = s[lo:hi] if hi > lo else s[lo:lo+1]
            rms = float(np.sqrt(np.mean(chunk ** 2)))
            self._bars.append(rms)
        # Normalize so loudest bar = 1.0
        peak = max(self._bars) or 1.0
        self._bars = [v / peak for v in self._bars]

    def _on_resize(self, event=None):
        self._rebuild_bars()
        if self._bars:
            self._draw_waveform()
        elif not self._bars and not hasattr(self, "_raw_samples"):
            pass  # idle

    # ══ Drawing ═══════════════════════════════════════════════════════════════

    def _draw_waveform(self, playhead_frac: float = -1.0):
        """Render the bar waveform and optionally a playhead."""
        c = self._canvas
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 4 or h < 4 or not self._bars:
            return

        cy      = h / 2
        stride  = self.BAR_W + self.BAR_GAP
        margin  = (w - len(self._bars) * stride) / 2  # center
        ph_x    = playhead_frac * w if playhead_frac >= 0 else -1

        # ── Draw centre line ──
        c.create_line(0, cy, w, cy, fill=BG_BORDER, width=1)

        for i, amp in enumerate(self._bars):
            x  = margin + i * stride
            bh = max(2.0, amp * (cy - 4))

            # Decide color: played = bright, ahead = dim
            if ph_x >= 0 and x < ph_x:
                bar_color = self._color
            elif ph_x >= 0:
                bar_color = self._color_dim
            else:
                bar_color = self._color

            # Top half bar
            c.create_rectangle(x, cy - bh, x + self.BAR_W, cy,
                                fill=bar_color, outline="", width=0)
            # Bottom half bar (mirror, slightly shorter for elegance)
            c.create_rectangle(x, cy, x + self.BAR_W, cy + bh * 0.85,
                                fill=bar_color, outline="", width=0)

        # ── Playhead ──
        if ph_x >= 0:
            # Ghost shadow for the line
            c.create_line(ph_x + 1, 0, ph_x + 1, h,
                          fill=BG_DEEP, width=2)
            # Bright white head
            c.create_line(ph_x, 0, ph_x, h,
                          fill="#FFFFFF", width=2)
            # Triangle top nib
            c.create_polygon(ph_x - 5, 0, ph_x + 5, 0, ph_x, 8,
                              fill="#FFFFFF", outline="")
            # Triangle bottom nib
            c.create_polygon(ph_x - 5, h, ph_x + 5, h, ph_x, h - 8,
                              fill="#FFFFFF", outline="")

    # ══ Playhead animation ════════════════════════════════════════════════════

    def _tick_playhead(self):
        if not self._is_playing or self._duration <= 0:
            return
        elapsed = self._player.elapsed
        frac    = min(elapsed / self._duration, 1.0)
        self._draw_waveform(playhead_frac=frac)
        self._update_time_label(elapsed)
        if frac < 1.0:
            self._head_id = self.after(self.PLAYHEAD_TICK, self._tick_playhead)
        else:
            self._stop_playhead()

    def _stop_playhead(self):
        if self._head_id:
            self.after_cancel(self._head_id)
            self._head_id = None

    def _update_time_label(self, elapsed: float):
        if self._duration <= 0:
            return
        e_m, e_s = divmod(int(elapsed), 60)
        d_m, d_s = divmod(int(self._duration), 60)
        self._time_lbl.configure(
            text=f"{e_m}:{e_s:02d} / {d_m}:{d_s:02d}")

    # ══ Playback controls ═════════════════════════════════════════════════════

    def _toggle_play(self):
        if self._is_playing:
            # Update UI first — instant response, no waiting for stream to close.
            self._set_stopped()
            self._player.stop()          # now non-blocking; closes stream in bg thread
        else:
            if not hasattr(self, "_raw_samples"):
                return
            self._start_playback()

    def _start_playback(self):
        self._is_playing = True
        self._play_btn.configure(text="■  Stop",
                                 fg_color=LAVA_RED,
                                 hover_color=LAVA_ORANGE)
        self._player.play(on_done=self._on_play_done)
        self._stop_playhead()
        self._head_id = self.after(self.PLAYHEAD_TICK, self._tick_playhead)

    def _on_play_done(self):
        self.after(0, self._set_stopped)

    def _set_stopped(self):
        self._is_playing = False
        self._stop_playhead()
        self._play_btn.configure(text="▶  Play",
                                 fg_color=BG_RAISED,
                                 hover_color=BG_BORDER)
        # Redraw without playhead
        self._draw_waveform()
        self._update_time_label(0.0)

    def _frac_from_event(self, event) -> float:
        w = self._canvas.winfo_width()
        return max(0.0, min(1.0, event.x / w))

    def _on_scrub_start(self, event):
        """Mouse down — seek and start playback if not already playing."""
        if self._duration <= 0 or not hasattr(self, "_raw_samples"):
            return
        frac = self._frac_from_event(event)
        self._player.seek(frac * self._duration)
        # Draw playhead immediately even before tick fires
        self._draw_waveform(playhead_frac=frac)
        self._update_time_label(frac * self._duration)
        if not self._is_playing:
            self._start_playback()
        # If already playing, seek already repositioned the read head — no restart needed

    def _on_scrub_drag(self, event):
        """Mouse drag — seek smoothly, no restart."""
        if self._duration <= 0 or not hasattr(self, "_raw_samples"):
            return
        frac = self._frac_from_event(event)
        self._player.seek(frac * self._duration)
        # Update visual immediately for responsive feel
        self._draw_waveform(playhead_frac=frac)
        self._update_time_label(frac * self._duration)

    def _on_scrub_release(self, event):
        """Mouse release — nothing extra needed, playback continues from new pos."""
        pass

    def _open_finder(self):
        if self._path:
            subprocess.run(["open", "-R", self._path])

    # ══ Idle animation ════════════════════════════════════════════════════════

    def _idle_anim(self):
        self._idle_id = self.after(55, self._idle_step)

    def _idle_step(self):
        if self._bars:
            return
        c = self._canvas
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 4 or h < 4:
            self._idle_id = self.after(55, self._idle_step)
            return
        cy = h / 2
        stride = self.BAR_W + self.BAR_GAP
        n = w // stride
        for i in range(n):
            x   = i * stride
            amp = (6 * math.sin(2*math.pi * i/n * 3 + self._phase)
                 + 2 * math.sin(2*math.pi * i/n * 7 + self._phase * 1.6))
            amp = abs(amp) + 1
            c.create_rectangle(x, cy - amp, x + self.BAR_W, cy + amp,
                                fill=BG_BORDER, outline="")
        self._phase += 0.09
        self._idle_id = self.after(55, self._idle_step)

    def _stop_idle(self):
        if self._idle_id:
            self.after_cancel(self._idle_id)
            self._idle_id = None


# ─── Log Console ──────────────────────────────────────────────────────────────

class LogConsole(ctk.CTkTextbox):
    def __init__(self, master, **kw):
        super().__init__(master, font=FONT_MONO, text_color=TEXT_DIM,
                         fg_color=BG_DEEP, corner_radius=8,
                         border_color=BG_BORDER, border_width=1, **kw)
        self.configure(state="disabled")

    def append(self, msg: str):
        self.configure(state="normal")
        self.insert("end", msg + "\n")
        self.configure(state="disabled")
        self.see("end")


# ─── Main App ─────────────────────────────────────────────────────────────────

class SafakuraApp(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title("Safakura")
        self.geometry("980x740")
        self.minsize(840, 620)
        self.configure(fg_color=BG_DEEP)

        self._input_path:  str | None = None
        self._output_path: str | None = None
        self._out_file:    str | None = None  # last saved enhanced file
        self._input_sr:    int = 16000

        self._model = None
        self._processing = False

        self._player_orig = AudioPlayer()
        self._player_enh  = AudioPlayer()

        # temp dir for playing before-save preview
        self._tmpdir = tempfile.mkdtemp(prefix="safakura_")

        self._build_ui()
        self._log("🌸 Safakura ready — drop an audio file to begin.")
        self._log("   Supports WAV · FLAC · MP3 · AIFF · OGG (8–48 kHz)")

    # ═══════════════════════════════════════════════════════════════════════
    # UI BUILD
    # ═══════════════════════════════════════════════════════════════════════

    def _build_ui(self):
        # ── Header ──
        hdr = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=0, height=62)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)

        ctk.CTkLabel(hdr, text="🌸", font=("Apple Color Emoji", 24)).pack(
            side="left", padx=(18, 6), pady=14)
        ctk.CTkLabel(hdr, text="Safakura", font=FONT_TITLE,
                     text_color=TEXT_PRIMARY).pack(side="left", pady=14)
        ctk.CTkLabel(hdr, text="Speech Enhancement", font=FONT_BODY,
                     text_color=TEXT_DIM).pack(side="left", padx=12, pady=14)

        self._model_badge = ctk.CTkLabel(
            hdr, text="● Model not loaded", font=FONT_SMALL,
            text_color=TEXT_MUTED, fg_color=BG_RAISED,
            corner_radius=20, padx=12, pady=4)
        self._model_badge.pack(side="right", padx=18, pady=14)

        ctk.CTkFrame(self, fg_color=BG_BORDER, height=1).pack(fill="x")

        # ── Body ──
        body = ctk.CTkFrame(self, fg_color=BG_DEEP)
        body.pack(fill="both", expand=True, padx=18, pady=14)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        self._build_left(body)
        self._build_right(body)

    # ── LEFT ────────────────────────────────────────────────────────────────

    def _build_left(self, parent):
        left = ctk.CTkFrame(parent, fg_color=BG_DEEP)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(3, weight=1)  # log expands

        # Drop zone
        dz = ctk.CTkFrame(left, fg_color=BG_CARD, corner_radius=14,
                           border_color=BG_BORDER, border_width=2, height=130)
        dz.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        dz.pack_propagate(False)
        self._drop_zone = dz

        inner = ctk.CTkFrame(dz, fg_color="transparent")
        inner.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(inner, text="⬆", font=("SF Pro Display", 30),
                     text_color=LAVA_ORANGE).pack()
        ctk.CTkLabel(inner, text="Drop audio file here",
                     font=FONT_HEADING, text_color=TEXT_PRIMARY).pack()
        ctk.CTkLabel(inner, text="WAV · FLAC · MP3 · AIFF · OGG",
                     font=FONT_SMALL, text_color=TEXT_DIM).pack(pady=(2, 6))
        ctk.CTkButton(inner, text="Browse…", width=110, height=30,
                      fg_color=BG_RAISED, hover_color=BG_BORDER,
                      text_color=TEXT_PRIMARY, corner_radius=7,
                      font=FONT_SMALL, command=self._browse_input).pack()

        for w in (dz, inner):
            w.bind("<Enter>", self._dz_enter)
            w.bind("<Leave>", self._dz_leave)
            w.bind("<Button-1>", lambda e: self._browse_input())

        # File bar
        fbar = ctk.CTkFrame(left, fg_color=BG_CARD, corner_radius=8, height=38)
        fbar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        fbar.pack_propagate(False)
        self._file_lbl = ctk.CTkLabel(fbar, text="No file selected",
                                       font=FONT_SMALL, text_color=TEXT_MUTED,
                                       anchor="w")
        self._file_lbl.pack(side="left", padx=12, fill="x", expand=True)

        # Dual waveforms
        wave_outer = ctk.CTkFrame(left, fg_color=BG_DEEP)
        wave_outer.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        wave_outer.columnconfigure(0, weight=1)
        wave_outer.columnconfigure(1, weight=1)

        self._wave_orig = WaveformWidget(
            wave_outer, label="Original",
            color="#4C6EF5", player=self._player_orig)
        self._wave_orig.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self._wave_enh = WaveformWidget(
            wave_outer, label="Enhanced",
            color=LAVA_ORANGE, player=self._player_enh)
        self._wave_enh.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        # Log
        log_card = ctk.CTkFrame(left, fg_color=BG_CARD, corner_radius=10)
        log_card.grid(row=3, column=0, sticky="nsew")
        ctk.CTkLabel(log_card, text="Console", font=FONT_SMALL,
                     text_color=TEXT_DIM, anchor="w").pack(
                         anchor="w", padx=12, pady=(8, 2))
        self._log_box = LogConsole(log_card, height=100)
        self._log_box.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    # ── RIGHT ───────────────────────────────────────────────────────────────

    def _build_right(self, parent):
        right = ctk.CTkScrollableFrame(parent, fg_color=BG_DEEP, corner_radius=0)
        right.grid(row=0, column=1, sticky="nsew")

        # Model
        self._section(right, "Model")
        mc = self._card(right)
        ctk.CTkLabel(mc, text="Model downloads from HuggingFace on first use (~50 MB).",
                     font=FONT_SMALL, text_color=TEXT_DIM, wraplength=230,
                     justify="left", anchor="w").pack(anchor="w", padx=12, pady=(10, 6))
        self._model_btn = ctk.CTkButton(
            mc, text="Load Model", height=36,
            fg_color=BG_RAISED, hover_color=BG_BORDER,
            text_color=TEXT_PRIMARY, corner_radius=8,
            command=self._load_model_thread)
        self._model_btn.pack(fill="x", padx=12, pady=(0, 12))

        # Device
        self._device_var = ctk.StringVar(value="mps")
        self._section(right, "Device")
        dc = self._card(right)
        for label, val in [("MPS  (Apple Neural Engine)", "mps"),
                            ("CPU  (fallback)", "cpu")]:
            ctk.CTkRadioButton(dc, text=label, variable=self._device_var,
                               value=val, font=FONT_BODY, text_color=TEXT_PRIMARY,
                               fg_color=LAVA_ORANGE, hover_color=LAVA_RED
                               ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkFrame(dc, fg_color="transparent", height=6).pack()

        # Enhancement
        self._section(right, "Enhancement")
        ec = self._card(right)

        self._denoise_var = ctk.BooleanVar(value=False)
        self._row_toggle(ec, "Noise Reduction",
                         "Filter background noise", self._denoise_var)

        self._batch_var = ctk.BooleanVar(value=False)
        self._row_toggle(ec, "Batch Mode",
                         "Recommended for audio > 2 min", self._batch_var)

        ctk.CTkFrame(ec, fg_color=BG_BORDER, height=1).pack(fill="x", padx=12, pady=4)

        sr_row = ctk.CTkFrame(ec, fg_color="transparent")
        sr_row.pack(fill="x", padx=12, pady=(8, 12))
        ctk.CTkLabel(sr_row, text="Input Sample Rate", font=FONT_BODY,
                     text_color=TEXT_PRIMARY).pack(side="left")
        self._sr_var = ctk.StringVar(value="16000")
        ctk.CTkOptionMenu(
            sr_row,
            values=["8000","16000","22050","24000","44100","48000"],
            variable=self._sr_var, font=FONT_SMALL,
            fg_color=BG_RAISED, button_color=BG_BORDER,
            button_hover_color=BG_BORDER, text_color=TEXT_PRIMARY,
            dropdown_fg_color=BG_RAISED, dropdown_text_color=TEXT_PRIMARY,
            width=120).pack(side="right")

        # Output
        self._section(right, "Output")
        oc = self._card(right)
        out_row = ctk.CTkFrame(oc, fg_color="transparent")
        out_row.pack(fill="x", padx=12, pady=(10, 4))
        ctk.CTkLabel(out_row, text="Save To", font=FONT_BODY,
                     text_color=TEXT_PRIMARY).pack(side="left")
        ctk.CTkButton(out_row, text="Choose…", width=88, height=26,
                      fg_color=BG_RAISED, hover_color=BG_BORDER,
                      text_color=TEXT_PRIMARY, corner_radius=6,
                      font=FONT_SMALL, command=self._browse_output).pack(side="right")
        self._out_lbl = ctk.CTkLabel(oc, text="Same folder as input",
                                     font=FONT_SMALL, text_color=TEXT_DIM,
                                     anchor="w", wraplength=220)
        self._out_lbl.pack(anchor="w", padx=12, pady=(0, 12))

        # Run
        ctk.CTkFrame(right, fg_color="transparent", height=6).pack()
        self._run_btn = ctk.CTkButton(
            right, text="✦  Enhance Audio", height=50,
            fg_color=LAVA_RED, hover_color=LAVA_ORANGE,
            text_color="white", font=("SF Pro Display", 14, "bold"),
            corner_radius=14, command=self._run_enhancement)
        self._run_btn.pack(fill="x", pady=(0, 10))

        self._progress = ctk.CTkProgressBar(
            right, height=5, progress_color=LAVA_ORANGE,
            fg_color=BG_BORDER, corner_radius=4)
        self._progress.pack(fill="x", pady=(0, 4))
        self._progress.set(0)

        self._status_lbl = ctk.CTkLabel(right, text="Ready",
                                        font=FONT_SMALL, text_color=TEXT_MUTED)
        self._status_lbl.pack(anchor="w", pady=(0, 20))

    # ─── Helpers ─────────────────────────────────────────────────────────────

    def _section(self, p, t):
        ctk.CTkLabel(p, text=t.upper(),
                     font=("SF Pro Text", 10, "bold"),
                     text_color=TEXT_MUTED).pack(anchor="w", pady=(14, 3))

    def _card(self, p):
        f = ctk.CTkFrame(p, fg_color=BG_CARD, corner_radius=12,
                         border_color=BG_BORDER, border_width=1)
        f.pack(fill="x", pady=(0, 2))
        return f

    def _row_toggle(self, p, label, sub, var):
        row = ctk.CTkFrame(p, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=7)
        texts = ctk.CTkFrame(row, fg_color="transparent")
        texts.pack(side="left")
        ctk.CTkLabel(texts, text=label, font=FONT_BODY,
                     text_color=TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(texts, text=sub, font=FONT_SMALL,
                     text_color=TEXT_DIM, anchor="w").pack(anchor="w")
        ctk.CTkSwitch(row, variable=var, text="",
                      progress_color=LAVA_ORANGE,
                      button_color=TEXT_PRIMARY, width=42).pack(side="right")

    def _dz_enter(self, e):
        self._drop_zone.configure(border_color=LAVA_ORANGE)

    def _dz_leave(self, e):
        self._drop_zone.configure(border_color=BG_BORDER)

    def _log(self, msg):
        ts = time.strftime("%H:%M:%S")
        self._log_box.append(f"[{ts}] {msg}")

    def _set_progress(self, v):
        self._progress.set(v)

    def _status(self, msg, color=TEXT_DIM):
        self._status_lbl.configure(text=msg, text_color=color)

    # ─── File I/O ─────────────────────────────────────────────────────────────

    def _browse_input(self):
        p = filedialog.askopenfilename(
            title="Select Audio File",
            filetypes=[("Audio", "*.wav *.flac *.mp3 *.aiff *.aif *.ogg *.m4a"),
                       ("All", "*.*")])
        if p:
            self._set_input(p)

    def _browse_output(self):
        p = filedialog.askdirectory(title="Choose Output Folder")
        if p:
            self._output_path = p
            self._out_lbl.configure(text=p)

    def _set_input(self, path: str):
        self._input_path = path
        name = os.path.basename(path)
        self._file_lbl.configure(text=f"  {name}", text_color=TEXT_PRIMARY)
        self._drop_zone.configure(border_color=LAVA_ORANGE)
        self._wave_enh.clear()
        self._out_file = None
        self._log(f"📂 {name}")

        # Copy to a playable temp wav so afplay works on any format
        try:
            data, sr = sf.read(path, dtype="float32", always_2d=False)
            self._input_sr = sr
            if data.ndim > 1:
                data = data.mean(axis=1)

            # Save playable copy in temp
            tmp_path = os.path.join(self._tmpdir, "original_preview.wav")
            sf.write(tmp_path, data, sr)

            # Preview samples
            target = min(len(data), 80_000)
            if len(data) > target:
                idx = np.linspace(0, len(data)-1, target).astype(int)
                preview = data[idx]
            else:
                preview = data

            dur = len(data) / sr
            self._wave_orig.load(preview, path=tmp_path, sr=sr, duration=dur)
            m, s = divmod(int(dur), 60)
            self._log(f"   {m}:{s:02d} · {sr} Hz · {len(data)} samples")
        except Exception as ex:
            self._log(f"   ⚠ Preview error: {ex}")

    # ─── Model ────────────────────────────────────────────────────────────────

    def _load_model_thread(self):
        if self._model is not None:
            self._log("✓ Model already loaded.")
            return
        threading.Thread(target=self._load_model, daemon=True).start()

    def _load_model(self):
        self._model_btn.configure(state="disabled", text="Loading…")
        self._log("⏳ Loading model from HuggingFace…")
        self._status("Loading model…", LAVA_AMBER)
        try:
            # Try newer LavaEnhance2 first, fall back to LavaEnhance
            try:
                from LavaSR.model import LavaEnhance2 as _Cls
                self._log("   Using LavaEnhance2 (v2)")
            except ImportError:
                from LavaSR.model import LavaEnhance as _Cls
                self._log("   Using LavaEnhance (v1)")

            device = self._device_var.get()
            self._log(f"   Device: {device.upper()}")
            self._model = _Cls("YatharthS/LavaSR", device)
            self._log("✅ Model loaded successfully!")
            self._model_badge.configure(
                text=f"● Ready ({device.upper()})", text_color=SUCCESS)
            self._status("Model ready", SUCCESS)
        except Exception as ex:
            self._log(f"❌ Load failed: {ex}")
            self._status("Model load failed", LAVA_RED)
            self._model = None
        finally:
            self._model_btn.configure(state="normal", text="Load Model")

    # ─── Enhancement ──────────────────────────────────────────────────────────

    def _run_enhancement(self):
        if self._processing:
            return
        if not self._input_path:
            messagebox.showwarning("No File", "Please select an audio file first.")
            return
        if self._model is None:
            def _load_then_run():
                self._load_model()
                if self._model is not None:
                    self._do_enhance()
            threading.Thread(target=_load_then_run, daemon=True).start()
        else:
            threading.Thread(target=self._do_enhance, daemon=True).start()

    def _do_enhance(self):
        self._processing = True
        self._player_orig.stop()
        self._player_enh.stop()
        self._run_btn.configure(state="disabled", text="Processing…")
        self._set_progress(0.08)
        self._status("Loading audio…", LAVA_ORANGE)

        try:
            sr_val   = int(self._sr_var.get())
            denoise  = self._denoise_var.get()
            batch    = self._batch_var.get()
            inp      = self._input_path

            self._log(f"🔧 Enhancing: {os.path.basename(inp)}")
            self._log(f"   SR={sr_val}Hz · Denoise={denoise} · Batch={batch}")

            audio, in_sr = self._model.load_audio(inp, input_sr=sr_val)
            self._set_progress(0.35)
            self._status("Enhancing…", LAVA_ORANGE)

            t0 = time.time()
            # ── Fixed: only pass supported kwargs ──
            enhanced = self._model.enhance(audio, denoise=denoise, batch=batch)
            elapsed  = time.time() - t0
            self._log(f"   ✓ Done in {elapsed:.2f}s")
            self._set_progress(0.75)

            out_arr = enhanced.cpu().numpy().squeeze()

            # output is always 48kHz from LavaEnhance2
            out_sr = 48000

            # Determine output path
            in_path  = Path(inp)
            out_dir  = Path(self._output_path) if self._output_path else in_path.parent
            out_name = in_path.stem + "_enhanced.wav"
            out_path = str(out_dir / out_name)

            # ── Ask before overwriting an existing file ──
            if os.path.exists(out_path):
                confirmed = tk.BooleanVar(value=False)
                def _ask():
                    result = messagebox.askyesno(
                        "File Already Exists",
                        f'"{out_name}" already exists in that folder.\n\nReplace it?',
                        icon="warning",
                        default="no",
                    )
                    confirmed.set(result)
                self.after(0, _ask)
                # Wait for the dialog to be answered on the main thread
                import time as _time
                deadline = _time.time() + 30
                while _time.time() < deadline:
                    _time.sleep(0.05)
                    try:
                        if confirmed.get() is not None:
                            break
                    except Exception:
                        break
                if not confirmed.get():
                    self._log("⚠ Save cancelled — file not overwritten.")
                    self._status("Cancelled", TEXT_MUTED)
                    return

            sf.write(out_path, out_arr, out_sr)
            self._out_file = out_path
            self._set_progress(1.0)
            self._log(f"💾 Saved → {out_path}")
            self._status(f"Done! {out_name}", SUCCESS)

            # Load enhanced waveform
            target = min(len(out_arr), 80_000)
            if len(out_arr) > target:
                idx = np.linspace(0, len(out_arr)-1, target).astype(int)
                preview = out_arr[idx]
            else:
                preview = out_arr
            dur = len(out_arr) / out_sr
            self.after(0, lambda: self._wave_enh.load(
                preview, path=out_path, sr=out_sr, duration=dur))

        except Exception as ex:
            self._log(f"❌ Error: {ex}")
            self._status("Enhancement failed", LAVA_RED)
        finally:
            self._processing = False
            self._run_btn.configure(state="normal", text="✦  Enhance Audio")
            self.after(3000, lambda: (self._set_progress(0),
                                     self._status("Ready", TEXT_MUTED)))


# ─── Entry ───────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = SafakuraApp()
    app.mainloop()
