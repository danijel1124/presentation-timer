# Presentation timer

A small timer for rehearsing and giving talks, usable with a screen reader. It beeps on the audio
output you choose, so the signals can go to an earphone instead of the room speakers.

## Requirements

Windows and Python 3 (`python` on the PATH). After cloning, run `setup.ps1` once in
PowerShell (see Setup below).

## Start

Run `timer.cmd` (no console window), or `.venv\Scripts\python.exe timer.py`.

Connect the earphone first, then start the timer: the list of audio outputs is read once at
start. If the saved output is missing, a message box says which output is used instead.

Tab order: total duration, target time (minutes, seconds), warning before the end, audio output,
elapsed time (read-only), then the buttons Start/Pause (Alt+S), Reset (Alt+R) and Test tone
(Alt+T). Settings are saved in `settings.json` and restored on the next start. The status bar
shows the last signal.

## Signals

- every full minute: one short beep
- target time: two beeps
- warning before the end: three quick beeps (replaces the minute beep at that time)
- end: one long tone, the timer stops

All tones stay between 660 and 990 Hz; they differ by count and length.

## Setup

`setup.ps1` creates `.venv` and installs the packages from `requirements.txt` (wxPython,
sounddevice, numpy).

## Checks without the GUI

- `timer.py --schedule 10 8:30 1` prints when each signal will sound
- `timer.py --list-devices` lists the offered audio outputs (one host API, so each device
  appears once)
- `timer.py --test-sounds [DEVICE]` plays all four signals on a device (name or part of it)
- `timer.py --gui-check` opens the window, prints the focusable controls and closes it
