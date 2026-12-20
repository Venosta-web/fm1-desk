# FM1 Desk

A small Linux app for an **M-VAVE FM-1** pocket synth running the
[Felucca](https://github.com/hugelton/Felucca) firmware. Felucca sends the synth's sound to the
computer over USB. FM1 Desk lets you:

- **Passthrough**: hear the synth through your computer's speakers with low delay (10 ms)
- **Record Takes**: save WAV files at the synth's own sample rate in `~/Music/FM1/`, with what
  the synth played over MIDI beside them as a `.mid`
- Drag Takes into other apps or **Export MP3** to share a smaller audio file
- Mark a section on the waveform and save it as a new Take or an MP3
- **Keep**: the app always holds the last 15 minutes of the synth's audio and MIDI (the
  **Rewind**), even when Record is off. Press **Keep** (or **K**) to save them as a Take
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

The Panel needs Felucca 1.0.4 or newer, or [SLOOP](https://github.com/isod89/sloop-fm1). SLOOP shares
Felucca's editor protocol but numbers some sound parameters its own way, so the Panel lays it out
separately (its chord, strum and insert settings sit under VOICE and FX; it has no MOD matrix). Hortator
may work but has not been tried.

## Hear it on the computer only

Press **PC only**. The app sets the synth's **USB LEVEL** to **FIXED** over USB MIDI: the
computer gets the synth at full level and the **MASTER** knob only sets the synth's own speaker.
Turn the knob down and the synth plays on the computer only. Press **PC only** again to go back
(USB LEVEL **MASTER**: the knob sets both).

The app cannot switch off the synth's speaker itself: the firmware takes the speaker's level only
from the knob (or a plug in the headphone jack). The setting is stored on the synth and can also be
changed under **Menu → AUDIO → USB LEVEL** or in the
[Felucca web editor](https://hugelton.github.io/Felucca/webapp/editor/).

PC only needs Felucca 1.0.4 or newer. **SLOOP** has the same setting, **Menu → USB AUDIO → FULL**,
but no command the app can send to change it, so on SLOOP set it on the synth: the **PC only**
button stays off and the app says so. The app reaches the synth's MIDI through the ALSA sequencer,
which other programs can share, so the Felucca web editor should keep working while the app runs (not
tried yet).

## Keep: the last minutes, without pressing Record

While the app is open and the synth plugged in, it keeps the last 15 minutes of the synth's audio
and MIDI on disk, in `~/.cache/fm1-desk/rewind/`. This is the **Rewind**. Press **Keep** (or **K**)
to save all of it as a new Take; the button shows how much it holds. The Rewind counts clock
time: silence, unplugging and the app being closed use up the 15 minutes too, and gaps come out as
silence in the kept Take. What the Rewind holds survives closing the app.

The **▾** beside Keep turns the Rewind off (which deletes what it held) and sets how much it keeps:
5, 15, 30 or 60 minutes. Fifteen minutes of 48 kHz stereo takes about 170 MB.

## Use Takes in other apps

Drag a saved Take from the **Takes** list into an audio editor, a DAW or a folder to copy its WAV.
Use **Ctrl-click** to select several Takes or **Shift-click** to select a range, then drag them together.

For just the marked section, drag the highlighted waveform between **In** and **Out** into the
other app. You can also drag the **Drag WAV** handle below the waveform, even for a very short
selection. This shares only the marked audio and keeps your markers in place. No new Take is added.
Click inside the highlight to seek, drag an edge to adjust it or drag on the ruler to mark a new section.

FM1 Desk keeps these WAVs in `~/.cache/fm1-desk/sections/` and removes copies older than seven days
on the next section drag. If your DAW links to files, use its option to copy the audio into your
project so it stays available.

To make an MP3, select one Take and click **Export MP3…** above the list, or right-click the Take
and choose **Export MP3…**. Choose where to save it. The desk keeps recording while it exports.
**Cancel export** discards the unfinished MP3. The original WAV and any MIDI file stay in place.

## Extract a section of a Take

1. Select a saved Take. Drag across its waveform or ruler to mark the section, then drag either
   **In** or **Out** marker to fine-tune it. You can also click to seek and press **I** or **O**
   to put a marker at the playhead.
2. Press **Home** to return to In and **Space** to preview up to Out. Turn on **Loop** (**L**)
   before or during playback to repeat the marked section. You can move the markers while
   listening. **Space** pauses or resumes, and **Stop** returns to In with Loop still enabled.
   Turn Loop off to finish the current pass.
3. **Extract Take** saves and opens a new WAV in the Takes folder, with the matching MIDI when
   present. The name ends in `-section` and gets a number if needed. The original stays intact.
   The **MP3…** button beside Extract Take exports just the section. **Export MP3…** above the
   Takes list still exports the whole Take.

FM1 Desk automatically remembers **BPM**, **Snap**, **In**, **Out** and **Loop** for each Take
on this computer, even after a rename or restart. Selecting a Take restores them without
starting playback. **Clear** or **Esc** removes the markers and turns off Loop, keeping your
BPM and Snap settings. New Takes start with Snap and Loop off and no markers.

The upper ruler counts bars and beats in 4/4 from the start of the Take. For example, **3.2**
means bar 3, beat 2. The lower scale shows elapsed time. Until you edit **BPM**, the ruler uses
the Take's MIDI tempo or 120 BPM if unavailable. Editing BPM adjusts the grid without changing
playback speed or the Synth. Enable **Snap** to place markers and the playhead on beats.
Scroll over the waveform to zoom, use the scrollbar to move along the Take and click **Fit**
to see it all again.

## Requirements

- Linux with PipeWire, including `pw-record`, `pw-loopback` and `pactl` (`pipewire-pulse`)
- For MP3 export only, `ffmpeg` with the `libmp3lame` encoder
- ALSA MIDI (the sequencer) for the Panel, PC only and the synth's MIDI; `python-rtmidi` is installed
  with the app
- Python 3.10 or newer
- The FM-1 running Felucca, or SLOOP or Hortator (both built on it), connected by USB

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
- A Take's MIDI file has the same name as its WAV and holds the notes and knob moves the synth
  sent; its tempo comes from the synth's MIDI clock when it sends one. Takes with MIDI are marked
  MIDI in the list; rename and delete move both files.
- In the Takes list: click loads a Take, double-click plays it, right-click (or F2 / Delete) renames it
  or moves it to the trash.
- Passthrough plays through the system's default output. Change that in your desktop's sound
  settings or `pavucontrol`.

## Development

```sh
uv run --extra test pytest
uv run fm1-desk
```

`CONTEXT.md` defines the words the project uses: Synth, Synth audio, Passthrough, Take, Rewind,
Panel and so on. `docs/adr/` records decisions that are hard to undo.

## License

GPL-3.0-or-later. See `LICENSE`.
