# FM1 Desk

Record your **M-VAVE FM-1** over USB on Linux. Hear the Synth through your computer, edit its
sounds, and save performances as WAV and MIDI. If you play something worth keeping before you
press Record, **Keep** can recover it from the last 15 minutes.

[Install](#install) · [Record](#record-a-take) · [Rewind](#recover-a-performance-with-keep) ·
[Loop two bars](#loop-two-bars) · [Share](#share-a-take-or-section) · [Panel](#edit-the-synth-with-the-panel) ·
[Shortcuts](#keyboard-shortcuts) · [Troubleshooting](#troubleshooting)

![FM1 Desk showing the four Track mixer, Analog controls, saved Takes and a highlighted two-bar loop in Night Drive](docs/media/fm1-desk.png)

*The screenshots and GIFs show the Linux app with a simulated Synth and generated example Takes.
The Panel shows the current Synth settings. The timeline below it belongs to the selected recording.*

## Install

FM1 Desk runs on **Linux** with **Python 3.10 or newer**. For live audio, connect an FM-1
running [Felucca](https://github.com/hugelton/Felucca) or [SLOOP](https://github.com/isod89/sloop-fm1)
with a USB data cable. You can browse, play, edit and export saved Takes with the Synth unplugged.

| What you want to do | What you need |
| --- | --- |
| Hear and record the Synth | PipeWire with `pw-record`, `pw-loopback` and `pactl` working through `pipewire-pulse` |
| Capture MIDI and use the Panel | The ALSA sequencer. FM1 Desk installs `python-rtmidi` with its other Python dependencies |
| Use **PC only** from the app | Felucca 1.0.4 or newer. [SLOOP has a manual setting](#listen-through-the-computer) |
| Export MP3 | FFmpeg with the `libmp3lame` encoder. WAV recording and extraction work without it |

With [uv](https://docs.astral.sh/uv/) and Git installed, run the following in a terminal.

```sh
uv tool install git+https://github.com/Venosta-web/fm1-desk
fm1-desk
```

<details>
<summary>Install from a local checkout or add a desktop launcher</summary>

From the repository root, install the local copy with `uv tool install .` or `pipx install .`.
If you already installed the app using the Git URL, you can skip that step.

To add **FM1 Desk** to your application menu, run the following from the repository root.
The launcher calls `fm1-desk`, so the executable must be on your desktop session's `PATH`.

```sh
install -Dm644 fm1-desk.desktop ~/.local/share/applications/fm1-desk.desktop
```

</details>

## Record a Take

A **Take** is a saved performance. Its WAV contains the stereo mix from the Synth. If the Synth
sends notes or controller movements, FM1 Desk saves a matching `.mid` file beside the WAV and
marks the Take **MIDI** in the list. The Synth's MIDI clock sets the file's tempo when available.

1. Plug in the Synth and launch FM1 Desk. Look for **FM-1 connected** and the sample rate in
   the header. Play a note and check that the **L** and **R** meters move.
2. Leave **Passthrough** on to listen through the computer. You can turn it off and still record.
3. Press **R** or click **●**. The clock and incoming waveform turn red.
4. Press **R** again or click **■**. The new Take opens in the timeline.
5. Press **Space** to listen. Select the Take in the list and press **F2** to give it a name.

![A recording in progress with the Panel hidden, a red waveform, a 37-second recording clock and live stereo meters](docs/media/recording.png)

*Click **Panel** to make more room for the waveform. The meters show incoming Synth audio,
including when a saved Take is playing.*

Click **Takes folder** to open the files. Recordings use 16-bit PCM at the Synth's sample rate.
Names start with the recording time, such as `fm1-2026-12-20_16-15-45.wav`. If a name is taken,
FM1 Desk adds a number. Closing the window saves an active recording. If the Synth disconnects,
the app saves the audio received so far and reports that the Take was cut short.

## Recover a performance with Keep

Press **K** or click **Keep** as soon as you hear a phrase you want to save. The time on the
button tells you how much history is available. For example, **Keep 1:20** saves the previous
minute and 20 seconds as a new Take. You can then [mark the phrase](#loop-two-bars).

- **Rewind** is on by default. It collects the Synth's audio and MIDI while the app is open
  and connected, including during a recording. Each Keep saves the available window, so
  consecutive Takes can overlap.
- Use **▾** next to Keep to choose **5, 15, 30 or 60 minutes**. The default is 15 minutes,
  about 170 MB for 48 kHz stereo.
- The window follows elapsed time. Silence, disconnections and time with the app closed all
  count. Recent material can survive a restart, with gaps rendered as silence.

**Turning Rewind off deletes its history.** Shortening the window also discards older material.
Use Keep first if you want to save it. Previously saved Takes stay in the Takes folder.

## Loop two bars

Click a Take to load it, or double-click to play it. The upper ruler reads **bar.beat** in
4/4 from the start of the Take. For example, **3.2** means bar 3, beat 2. The lower scale
shows elapsed time.

In the example below, *Night Drive* starts on a downbeat at **120 BPM**. Each bar lasts two
seconds. To loop bars 3 and 4, end the selection on the **first beat of bar 5**.

1. Set **BPM** to **120** and enable **Snap** to place markers and seeks on beats.
2. Drag across the waveform from **3.1** to **5.1**. Check **In 0:04.000**, **Out 0:08.000**
   and **Length 0:04.000** below the waveform.
3. Click **Loop** or press **L**. Press **Home** to go to In, then **Space** to play.
   At Out, playback returns to In and repeats.

![Snap turns on, a selection is dragged from 3.1 to 5.1, and the yellow playhead loops from eight seconds back to four](docs/media/mark-and-loop.gif)

### Refine the section

| To do this | Use this control |
| --- | --- |
| Place markers by ear | Click to seek, then press **I** for In or **O** for Out. The other marker defaults to the corresponding end of the Take. |
| Move a boundary while listening | Drag the In or Out edge. Turn off Snap for positions between beats. |
| Replace an existing section | Drag across the upper ruler. Dragging inside the highlighted waveform starts a WAV drag. |
| Zoom in on a transient | Scroll over the waveform or use **+** and **−**. Pan with the scrollbar and click **Fit** to see the whole Take. |
| Hear one pass | Leave Loop off and press **Space**. Turn Loop off during playback to finish the current pass. |
| Pause or start again | **Space** pauses or resumes. **Stop** returns to In and keeps Loop enabled. |
| Return to the whole Take | **Clear** or **Esc** removes the markers and turns off Loop. |

**Each Take remembers its own BPM, Snap, In, Out and Loop** on this computer, including after
renaming or restarting. Clearing a section keeps BPM and Snap. Until you edit BPM, the ruler uses
the Take's MIDI tempo or 120 BPM if unavailable. Changing the grid leaves playback speed and the
marker times unchanged.

## Share a Take or section

The **Takes list** works on whole recordings. The controls **below the waveform** work on the
marked section. The following actions leave the original WAV and MIDI intact.

| What you need | What to do | Result |
| --- | --- | --- |
| Full recording in another app | Drag a row from **Takes** into a DAW, audio editor or folder | Original WAV offered for copying |
| Only the marked audio | Drag the highlight or the **Drag WAV** handle directly into the other app | A WAV of just the section, with no new Take in the list |
| A section to keep with its MIDI | Click **Extract Take** | A new Take with the selected audio and matching MIDI when available |
| Full recording as MP3 | Select one Take and click **Export MP3…** above the list, or right-click it | An MP3 of the whole Take, even with markers set |
| Marked section as MP3 | Click **MP3…** beside Extract Take | An MP3 of just the section |

### Drag into a DAW

Use **Ctrl-click** for individual Takes or **Shift-click** for a range, then drag the selected
rows together. For a short section, grab **Drag WAV** below the timeline and hold the mouse
button while FM1 Desk prepares the file. No extraction step is needed.

**Copy dragged sections into your DAW project** if it normally links to files. Section drags
use a cache. FM1 Desk removes cached WAVs older than seven days on a subsequent section drag.
For a permanent file in the Takes folder, use Extract Take.

### Extract a new Take

The four-second selection above becomes `Night Drive-section.wav`. FM1 Desk opens the new Take
with a fresh timeline. Click *Night Drive* again to return to its saved markers and loop.

![Extract Take opens a four-second Night Drive-section with MIDI, then selecting the original restores its two-bar loop](docs/media/extract-take.gif)

When extracting MIDI, FM1 Desk carries notes held at In into the new Take, ends held notes at
Out and uses the ruler BPM for the new MIDI file. To bring MIDI into a DAW separately, open
**Takes folder** and import the matching `.mid` file.

### Export MP3

Choose a destination and filename. FM1 Desk adds `.mp3` if needed and asks before replacing
an existing file. You can keep recording while FFmpeg encodes. **Cancel export** discards the
unfinished MP3. The destination is updated only after encoding succeeds.

## Edit the Synth with the Panel

Click **Panel** to show the Synth's four Tracks and the sound controls for the selected Track.
The app remembers whether the Panel was visible. Felucca 1.0.4 or newer and SLOOP support the Panel.

![The Panel switches from Analog to ENV, increases the release on Track 1 and mutes Track 3](docs/media/panel.gif)

*In this example, dragging **REL** upward lengthens the release on T1. Clicking **M** under T3
mutes that Track while T1 stays selected.*

- **T1–T4** select the Track on both the desk and the Synth. Each strip has **LEVEL**, **PAN**
  and **M** for mute.
- **Engine and preset** pick the sound. Changing engine loads its first preset. Use **◀** and
  **▶** to step through factory presets and your saved sounds for that engine.
- **TEMPO** changes the Synth's tempo. The **BPM** field over the waveform changes the selected
  Take's grid. The opening screenshot shows the Synth at 112 BPM and the Take at 120 BPM.
- **Sound tabs** group the engine controls, ENV, LFO, VOICE, FX and, on Felucca, MOD. SLOOP
  groups chord, strum and insert settings under VOICE and FX. Labels and ranges come from the firmware.

Drag a knob up or down, hold **Shift** for smaller steps, scroll over it or double-click to type
a value. Changes on the Synth appear on the Panel. The Panel follows parameter values independently
of which page is open on the Synth. **Use SAVE on the Synth to keep sound edits.**

## Listen through the computer

**Passthrough** sends live audio to the computer's default output and requests 10 ms of latency
from PipeWire. It starts enabled and remembers your choice. Select a different output in your
desktop sound settings or `pavucontrol`.

To silence the Synth speaker while keeping the computer's input at full level, use the setting
for your firmware, then turn the Synth's **MASTER** knob down.

| Firmware | How to set the USB level |
| --- | --- |
| [Felucca](https://github.com/hugelton/Felucca) 1.0.4 or newer | Click **PC only** to set **USB LEVEL** to **FIXED**. Click again to return to **MASTER**. The setting is also available under **Menu → AUDIO → USB LEVEL** and in the [Felucca web editor](https://hugelton.github.io/Felucca/webapp/editor/). |
| [SLOOP](https://github.com/isod89/sloop-fm1) | On the Synth, choose **Menu → USB AUDIO → FULL**. The app's PC only button is unavailable on this firmware. |

The Synth stores the USB level setting. In **MASTER** mode the knob controls both the speaker
and the USB signal. In **FIXED** or **FULL** mode the knob controls the speaker independently.

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| **R** | Start or finish a recording |
| **K** | Save the available Rewind as a Take |
| **Space** | Play, pause or resume the loaded Take |
| **Home** | Return to In, or to the start if there are no markers |
| **I** / **O** | Set In / Out at the playhead |
| **L** | Toggle Loop for the marked section |
| **Esc** | Clear both markers and turn off Loop |
| **Enter** | Play the selected Take from the Takes list |
| **F2** / **Delete** | Rename / move the selected Take to the trash with the list focused |

## Files and storage

| Location | Contents |
| --- | --- |
| `~/Music/FM1/` | Saved Takes. FM1 Desk uses the **FM1** subfolder of your configured music directory. **Takes folder** opens the actual location. |
| `~/.cache/fm1-desk/rewind/` | Rolling audio and MIDI history for Keep |
| `~/.cache/fm1-desk/sections/` | Temporary WAVs prepared for section drags |
| `~/.config/fm1-desk/fm1-desk.conf` | Local app preferences and per-Take timeline settings |

These are the usual Linux paths. Custom XDG directories can change them. Use **Rename** and
**Delete** in the Takes list to keep a Take's WAV and MIDI together. Copy both files when moving
a performance to another computer. The local timeline settings stay on this computer.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| **Synth not connected** | Check the USB data cable and the input list below. The app looks for an ALSA audio input whose name contains `Felucca` or `Hortator`. SLOOP uses the Felucca USB name. Hortator compatibility is unverified. |
| The meters move but the computer is quiet | Enable Passthrough and check the desktop's default audio output. |
| Turning down MASTER also quiets the recording | Set [the USB level](#listen-through-the-computer) to FIXED or FULL. |
| Audio works but the Panel is unavailable | Check that the Synth has an ALSA MIDI port and that the firmware supports the Panel. Audio and MIDI use separate connections. |
| A Take has no MIDI label | A MIDI file needs musical events. MIDI clock alone provides tempo information and creates no file. |
| The timeline plays only part of a Take | Press **Esc** to forget its saved section, or turn off Loop for a single pass. |
| MP3 export fails | Check that `ffmpeg` is on your `PATH` and that the encoder list includes `libmp3lame`. |

<details>
<summary>Terminal checks for audio, MIDI and MP3 support</summary>

Run these from the same Linux session as FM1 Desk. The MIDI listing uses the optional
`aconnect` utility.

```sh
command -v pw-record pw-loopback pactl
pactl -f json list sources short
aconnect -l
ffmpeg -hide_banner -encoders | grep libmp3lame
```

</details>

## Development

From a local checkout, use the test extra to run the suite. Tests use generated recordings
and a [simulated Synth](tests/fake_synth.py). Install FFmpeg and `ffprobe` to include the
MP3 integration tests.

```sh
uv run --extra test pytest
uv run fm1-desk
```

See the [project vocabulary](CONTEXT.md) and the design notes on
[sharing the ALSA MIDI port](docs/adr/0001-synth-midi-through-the-alsa-sequencer.md) and
[how the Panel follows the Synth](docs/adr/0002-panel-redraws-values-not-the-screen.md).

## License

[GPL-3.0-or-later](LICENSE). FM1 Desk is independent of M-VAVE and Hügelton Instruments.
