"""Presentation timer with audible signals, built for use with a screen reader.

Signals (pitches stay in a mid range so they are easy to hear; they differ by count and length):
  - every full minute: one short beep
  - target time: two beeps
  - warning before the end: three quick beeps
  - end: one long tone; the timer stops

GUI: python timer.py
Checks without GUI:
  python timer.py --list-devices            list the output devices offered in the GUI
  python timer.py --schedule T TARGET WARN  print the signal schedule (T and WARN in minutes,
                                            TARGET as m:ss)
  python timer.py --test-sounds [DEVICE]    play all four signals on DEVICE (name or part of it)
  python timer.py --gui-check               open the window, print its focusable controls, close
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

SETTINGS_FILE = Path(__file__).with_name("settings.json")
DEFAULTS = {"total_min": 10, "target_min": 8, "target_sec": 30, "warn_min": 1, "device": ""}

VOLUME = 0.5
# (frequency Hz, duration s, pause after s) per tone.
SIGNALS = {
    "minute": [(880, 0.15, 0.0)],
    "target": [(660, 0.2, 0.15), (660, 0.2, 0.0)],
    "warning": [(990, 0.12, 0.1), (990, 0.12, 0.1), (990, 0.12, 0.0)],
    "end": [(660, 1.5, 0.0)],
}
SIGNAL_NAMES = {
    "minute": "minute",
    "target": "target time",
    "warning": "warning",
    "end": "end",
}


# ---------- schedule ----------

def build_schedule(total_s, target_s, warn_s):
    """Return a sorted list of (second, kind) for one run.

    Minute beeps fall on every full minute before the end. Where a minute coincides with the
    target, warning or end, only the special signal is played. A target or warning at or after
    the end, or at or before the start, is dropped.
    """
    events = {}
    for s in range(60, total_s, 60):
        events[s] = "minute"
    if 0 < target_s < total_s:
        events[target_s] = "target"
    warn_at = total_s - warn_s
    if warn_s > 0 and 0 < warn_at < total_s:
        events[warn_at] = "warning"
    events[total_s] = "end"
    return sorted(events.items())


def format_time(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


# ---------- audio ----------

def output_devices():
    """Output devices of one host API, so each device appears once.

    Prefers Windows WASAPI (full device names), falls back to MME, then to the default API.
    Returns a list of (index, name, samplerate, channels).
    """
    apis = sd.query_hostapis()
    order = ["Windows WASAPI", "MME"]
    chosen = None
    for wanted in order:
        for i, api in enumerate(apis):
            if api["name"] == wanted:
                chosen = i
                break
        if chosen is not None:
            break
    if chosen is None:
        chosen = sd.default.hostapi
    result = []
    for idx, dev in enumerate(sd.query_devices()):
        if dev["hostapi"] == chosen and dev["max_output_channels"] > 0:
            result.append((idx, dev["name"], int(dev["default_samplerate"]),
                           min(2, dev["max_output_channels"])))
    return result


def find_device(name):
    """The device whose name equals name, else the first containing it, else the system default."""
    devices = output_devices()
    if name:
        for dev in devices:
            if dev[1] == name:
                return dev
        for dev in devices:
            if name.lower() in dev[1].lower():
                return dev
    default_out = sd.default.device[1]
    for dev in devices:
        if sd.query_devices(dev[0])["name"] == sd.query_devices(default_out)["name"]:
            return dev
    return devices[0] if devices else None


def render_signal(kind, samplerate, channels):
    parts = []
    for freq, dur, pause in SIGNALS[kind]:
        t = np.arange(int(dur * samplerate)) / samplerate
        tone = np.sin(2 * np.pi * freq * t)
        fade = min(len(t) // 2, int(0.01 * samplerate))
        if fade:
            ramp = np.linspace(0.0, 1.0, fade)
            tone[:fade] *= ramp
            tone[-fade:] *= ramp[::-1]
        parts.append(tone)
        parts.append(np.zeros(int(pause * samplerate)))
    mono = (np.concatenate(parts) * VOLUME).astype(np.float32)
    return np.repeat(mono[:, None], channels, axis=1)


def play_signal(kind, device, blocking=False):
    """Play a signal on device (a tuple from output_devices). Returns an error text or None."""
    if device is None:
        return "no output device found"
    idx, _name, rate, channels = device
    try:
        sd.play(render_signal(kind, rate, channels), samplerate=rate, device=idx,
                blocking=blocking)
    except Exception as exc:  # PortAudio errors are reported in the GUI instead of crashing it
        return str(exc)
    return None


# ---------- settings ----------

def load_settings():
    settings = dict(DEFAULTS)
    try:
        settings.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings):
    try:
        SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except OSError:
        pass


# ---------- GUI ----------

def run_gui(check_only=False):
    """Show the timer window. With check_only, print the focusable controls and close."""
    import wx

    class TimerFrame(wx.Frame):
        def __init__(self):
            super().__init__(None, title="Presentation timer")
            self.settings = load_settings()
            self.devices = output_devices()
            self.running = False
            self.elapsed_before = 0.0
            self.started_at = None
            self.schedule = []
            self.next_event = 0

            panel = wx.Panel(self)
            grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)

            def add_row(label, make_control):
                # The label must be created before its control: Windows names a control after
                # the static text that precedes it, and that is what the screen reader reads.
                text = wx.StaticText(panel, label=label)
                control = make_control()
                control.SetName(label.rstrip(":"))
                grid.Add(text, 0, wx.ALIGN_CENTER_VERTICAL)
                grid.Add(control, 0, wx.EXPAND)
                return control

            s = self.settings
            self.total = add_row("Total duration in minutes:", lambda: wx.SpinCtrl(
                panel, min=1, max=180, initial=int(s["total_min"])))
            self.target_min = add_row("Target time, minutes:", lambda: wx.SpinCtrl(
                panel, min=0, max=180, initial=int(s["target_min"])))
            self.target_sec = add_row("Target time, seconds:", lambda: wx.SpinCtrl(
                panel, min=0, max=59, initial=int(s["target_sec"])))
            self.warn = add_row("Warning, minutes before the end:", lambda: wx.SpinCtrl(
                panel, min=0, max=60, initial=int(s["warn_min"])))

            self.device_choice = add_row("Audio output:", lambda: wx.Choice(
                panel, choices=[d[1] for d in self.devices]))
            selected = find_device(s.get("device", ""))
            if selected is not None:
                self.device_choice.SetSelection([d[0] for d in self.devices].index(selected[0]))
            self.saved_device_name = s.get("device", "")

            self.elapsed = add_row("Elapsed time:", lambda: wx.TextCtrl(
                panel, value="0:00", style=wx.TE_READONLY))

            buttons = wx.BoxSizer(wx.HORIZONTAL)
            self.start_btn = wx.Button(panel, label="&Start")
            reset_btn = wx.Button(panel, label="&Reset")
            test_btn = wx.Button(panel, label="&Test tone")
            for b in (self.start_btn, reset_btn, test_btn):
                buttons.Add(b, 0, wx.RIGHT, 6)

            outer = wx.BoxSizer(wx.VERTICAL)
            outer.Add(grid, 0, wx.ALL | wx.EXPAND, 10)
            outer.Add(buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
            panel.SetSizer(outer)
            outer.Fit(self)

            self.status = self.CreateStatusBar()
            self.status.SetStatusText("Ready")

            self.start_btn.Bind(wx.EVT_BUTTON, self.on_start_pause)
            reset_btn.Bind(wx.EVT_BUTTON, self.on_reset)
            test_btn.Bind(wx.EVT_BUTTON, self.on_test)
            self.Bind(wx.EVT_CLOSE, self.on_close)
            self.ticker = wx.Timer(self)
            self.Bind(wx.EVT_TIMER, self.on_tick, self.ticker)

            self.total.SetFocus()
            if not check_only:
                wx.CallAfter(self.check_device)

        # settings and device

        def check_device(self):
            """Warn when the saved output is missing, so the signals never go silently elsewhere."""
            names = [d[1] for d in self.devices]
            if not names:
                wx.MessageBox("No audio output was found. The timer cannot play any signal.",
                              "Presentation timer", wx.OK | wx.ICON_ERROR, self)
            elif self.saved_device_name and self.saved_device_name not in names:
                used = self.device_choice.GetStringSelection()
                wx.MessageBox(
                    f"The saved audio output \"{self.saved_device_name}\" was not found. "
                    f"Signals will play on \"{used}\" instead. Devices connected after the "
                    "timer was started do not appear: connect the earphone, then restart "
                    "the timer.",
                    "Presentation timer", wx.OK | wx.ICON_WARNING, self)

        def current_device(self):
            i = self.device_choice.GetSelection()
            return self.devices[i] if i != wx.NOT_FOUND else None

        def collect_settings(self):
            dev = self.current_device()
            return {
                "total_min": self.total.GetValue(),
                "target_min": self.target_min.GetValue(),
                "target_sec": self.target_sec.GetValue(),
                "warn_min": self.warn.GetValue(),
                "device": dev[1] if dev else "",
            }

        def play(self, kind):
            error = play_signal(kind, self.current_device())
            if error:
                self.status.SetStatusText(f"Sound error: {error}")

        # time keeping

        def elapsed_seconds(self):
            if self.running:
                return self.elapsed_before + time.monotonic() - self.started_at
            return self.elapsed_before

        def set_inputs_enabled(self, enabled):
            for c in (self.total, self.target_min, self.target_sec, self.warn):
                c.Enable(enabled)

        def on_start_pause(self, _event):
            if self.running:
                self.elapsed_before = self.elapsed_seconds()
                self.running = False
                self.ticker.Stop()
                self.start_btn.SetLabel("&Start")
                self.status.SetStatusText(f"Paused at {format_time(self.elapsed_before)}")
                return
            if self.schedule and self.next_event >= len(self.schedule):
                self.on_reset(None)  # finished run: Start begins a new one
            if self.elapsed_before == 0:
                s = self.collect_settings()
                save_settings(s)
                total_s = s["total_min"] * 60
                target_s = s["target_min"] * 60 + s["target_sec"]
                self.schedule = build_schedule(total_s, target_s, s["warn_min"] * 60)
                self.next_event = 0
            self.set_inputs_enabled(False)
            self.started_at = time.monotonic()
            self.running = True
            self.ticker.Start(200)
            self.start_btn.SetLabel("&Pause")
            self.status.SetStatusText("Running")

        def on_reset(self, _event):
            self.running = False
            self.ticker.Stop()
            self.elapsed_before = 0.0
            self.next_event = 0
            self.elapsed.SetValue("0:00")
            self.set_inputs_enabled(True)
            self.start_btn.SetLabel("&Start")
            self.status.SetStatusText("Ready")

        def on_test(self, _event):
            save_settings(self.collect_settings())
            error = play_signal("minute", self.current_device())
            if error:
                wx.MessageBox(f"The test tone could not be played: {error}",
                              "Presentation timer", wx.OK | wx.ICON_ERROR, self)

        def on_tick(self, _event):
            now = self.elapsed_seconds()
            text = format_time(now)
            if self.elapsed.GetValue() != text:
                self.elapsed.SetValue(text)
            # Several events can be due after a stall; play only the latest one.
            due = None
            while self.next_event < len(self.schedule) and self.schedule[self.next_event][0] <= now:
                due = self.schedule[self.next_event][1]
                self.next_event += 1
            if due:
                self.play(due)
                self.status.SetStatusText(f"{SIGNAL_NAMES[due].capitalize()} at {text}")
                if due == "end":
                    self.elapsed_before = now
                    self.running = False
                    self.ticker.Stop()
                    self.start_btn.SetLabel("&Start")

        def on_close(self, event):
            save_settings(self.collect_settings())
            self.ticker.Stop()
            event.Skip()

    app = wx.App()
    frame = TimerFrame()
    frame.Show()
    if check_only:
        def report_and_close():
            for child in frame.GetChildren()[0].GetChildren():
                if child.AcceptsFocus():
                    print(f"{type(child).__name__}: {child.GetName()!r} "
                          f"label={child.GetLabel()!r}")
            print(f"device selected: {frame.device_choice.GetStringSelection()!r}")
            frame.Close()
        wx.CallLater(500, report_and_close)
    app.MainLoop()


# ---------- command line ----------

def parse_mss(text):
    m, _, s = text.partition(":")
    return int(m) * 60 + int(s or 0)


def main(argv):
    if not argv:
        run_gui()
        return 0
    if argv[0] == "--gui-check":
        run_gui(check_only=True)
        return 0
    if argv[0] == "--list-devices":
        for idx, name, rate, ch in output_devices():
            print(f"{idx}: {name} ({rate} Hz, {ch} ch)")
        default = find_device("")
        print(f"default: {default[1] if default else 'none'}")
        return 0
    if argv[0] == "--schedule" and len(argv) == 4:
        total_s = int(argv[1]) * 60
        for sec, kind in build_schedule(total_s, parse_mss(argv[2]), int(argv[3]) * 60):
            print(f"{format_time(sec)} {SIGNAL_NAMES[kind]}")
        return 0
    if argv[0] == "--test-sounds":
        device = find_device(argv[1] if len(argv) > 1 else "")
        print(f"device: {device[1] if device else 'none'}")
        for kind in ("minute", "target", "warning", "end"):
            print(f"playing {SIGNAL_NAMES[kind]}")
            error = play_signal(kind, device, blocking=True)
            if error:
                print(f"error: {error}")
                return 1
            time.sleep(0.8)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
