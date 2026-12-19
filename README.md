# FM1 Desk

A small Linux app for an **M-VAVE FM-1** pocket synth running the
[Felucca](https://github.com/hugelton/Felucca) firmware. Felucca sends the synth's sound to the
computer over USB. FM1 Desk lets you:

- **Passthrough**: hear the synth through your computer's speakers with low delay (10 ms)
- **Record Takes**: save WAV files at the synth's own sample rate in `~/Music/FM1/`
- **PC only**: hear the synth on the computer while its own speaker stays quiet
- **Watch the level**: a meter shows the synth's signal whenever it is plugged in
- **Panel**: see and change the synth's sound and mixer from the desk, and follow what you turn on
  the synth as you turn it

It finds the synth by itself: plug it in and Passthrough starts. The app remembers whether you
left Passthrough on or off.

Not affiliated with M-VAVE or Hügelton Instruments.

## The Panel

The Panel shows the selected Track's sound and the mixer of all four Tracks, and changes them as
turning a knob on the synth would:

- **T1–T4** select a Track, on the synth too. Each Track has its own LEVEL, PAN and **M**ute.
- The engine and preset pickers load a sound onto the selected Track, the same as on the synth:
  factory presets first, then your user presets for that engine. **◀ ▶** step through them.
- **TEMPO** sets the synth's tempo.
- The tabs hold the sound's controls: the engine's own page, ENV, LFO, VOICE, FX and MOD. Names,
  units and value lists come from the synth, so they read as they do on its screen.

On a knob, drag up or down (hold Shift for fine steps), scroll, or double-click to type a value.
Whatever you change on the synth shows up on the Panel straight away. While you hold a Panel control,
it ignores the synth until you let go.

The Panel draws the synth's values, not its screen: the firmware cannot send its display, so the Panel
does not follow which page the synth shows. Changes made on the Panel are not saved on the synth until
you save there (SAVE), as with its own knobs. **Panel** in the header shows or hides it, and the app
remembers which.

The Panel needs Felucca 1.0.4 or newer. Hortator may work but has not been tried.

## Hear it on the computer only

Press **PC only**. The app sets the synth's **USB LEVEL** to **FIXED** over USB MIDI: the
computer gets the synth at full level and the **MASTER** knob only sets the synth's own speaker.
Turn the knob down and the synth plays on the computer only. Press **PC only** again to go back
(USB LEVEL **MASTER**: the knob sets both).

The app cannot switch off the synth's speaker itself: the firmware takes the speaker's level only
from the knob (or a plug in the headphone jack). The setting is stored on the synth and can also be
changed under **Menu → AUDIO → USB LEVEL** or in the
[Felucca web editor](https://hugelton.github.io/Felucca/webapp/editor/).

PC only needs Felucca 1.0.4 or newer.

FM1 Desk talks to the synth through the ALSA sequencer, which shares the MIDI port: the Felucca web
editor and installer keep working while the app runs.

## Requirements

- Linux with PipeWire, including `pw-record`, `pw-loopback` and `pactl` (`pipewire-pulse`)
- The ALSA sequencer (the `snd-seq` kernel module, loaded on every common desktop) for the Panel and PC only
- Python 3.10 or newer
- The FM-1 running Felucca, or its fork Hortator, connected by USB

## Install

```sh
uv tool install git+https://github.com/Venosta-web/fm1-desk
```

or from a clone:

```sh
uv tool install .   # or: pipx install .
```

Add it to your app menu:

```sh
install -Dm644 fm1-desk.desktop ~/.local/share/applications/fm1-desk.desktop
```

Then start **FM1 Desk** from the menu, or run `fm1-desk`.

## Notes

- Takes are named by start time, for example `fm1-2026-12-19_19-30-05.wav`, and never overwrite
  each other.
- If the synth is unplugged during a Take, everything recorded so far is saved and the app marks
  the Take as cut short.
- Closing the window stops and saves a running Take.
- In the Takes list: click loads a Take, double-click plays it, right-click (or F2 / Delete) renames it
  or moves it to the trash.
- Passthrough plays through the system's default output. Change that in your desktop's sound
  settings or `pavucontrol`.

## Development

```sh
uv run --extra test pytest
uv run fm1-desk
```

`CONTEXT.md` defines the words the project uses: Synth, Synth audio, Passthrough, Take, Panel and so on.
`docs/adr/` records the decisions that shape the app.

## License

GPL-3.0-or-later. See `LICENSE`.
