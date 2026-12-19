# FM1 Desk

A small Linux app for an **M-VAVE FM-1** pocket synth running the
[Felucca](https://github.com/hugelton/Felucca) firmware. Felucca sends the synth's sound to the
computer over USB. FM1 Desk lets you:

- **Passthrough**: hear the synth through your computer's speakers with low delay (10 ms)
- **Record Takes**: save WAV files at the synth's own sample rate in `~/Music/FM1/`
- **Watch the level**: a meter shows the synth's signal whenever it is plugged in

It finds the synth by itself: plug it in and Passthrough starts. The app remembers whether you
left Passthrough on or off.

Not affiliated with M-VAVE or Hügelton Instruments.

## Hear it on the computer only

The app cannot switch off the synth's built-in speaker (the Felucca firmware offers no way to do
that). To hear the synth only through the computer:

1. On the synth, open **Menu → AUDIO → USB LEVEL** and choose **FIXED**. This can also be set in
   the Settings tab of the [Felucca web editor](https://hugelton.github.io/Felucca/webapp/editor/).
   With FIXED, the USB audio stays at full level and the MASTER knob only sets the speaker and
   headphones.
2. Turn the synth's **MASTER** knob all the way down, or put a plug in its headphone jack.

With the default setting (MASTER), turning the knob down also silences the computer.

## Requirements

- Linux with PipeWire, including `pw-record`, `pw-loopback` and `pactl` (`pipewire-pulse`)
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
- Passthrough plays through the system's default output. Change that in your desktop's sound
  settings or `pavucontrol`.

## Development

```sh
uv run --extra test pytest
uv run fm1-desk
```

`CONTEXT.md` defines the words the project uses: Synth, Synth audio, Passthrough, Take and so on.

## License

GPL-3.0-or-later. See `LICENSE`.
