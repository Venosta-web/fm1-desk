# FM1 Desk

A small Linux desktop app for listening to and recording an M-VAVE FM-1 synth running the Felucca firmware over USB.

## Language

**Synth**:
The M-VAVE FM-1 running Felucca firmware, or SLOOP (a separate firmware built on Felucca), connected over USB. Either appears to the computer as the "Felucca" audio input and MIDI port.
_Avoid_: device, Felucca (as a noun for the hardware)

**Synth audio**:
The stereo stream the Synth sends to the computer over USB; it carries the Synth's master output.

**Passthrough**:
Playing the Synth audio live through the computer's default output. On by default; the last on/off choice is remembered.
_Avoid_: loopback, monitoring

**Take**:
One saved recording of the Synth audio, with the Synth MIDI from the same span when there was any. Record and Keep name Takes by start time. Extract Take names a new Take after its source.
_Avoid_: recording session, clip

**Section**:
The part of a saved Take between its In and Out markers. Extract Take saves the Section as a separate Take and leaves the original intact.

**Synth MIDI**:
The MIDI the Synth sends to the computer: what its keys, knobs and sequencer play. MIDI clock and active sensing are timing filler, not Synth MIDI a Take keeps.

**Rewind**:
The last 15 minutes (a setting) of Synth audio and Synth MIDI, captured all the time while the app is open and the Synth plugged in, whether or not Record is on. It counts clock time, so silence, unplugging and the app being closed use up the window too; it survives quitting the app. On by default; the last on/off choice is remembered. Turning it off deletes what it held.
_Avoid_: buffer, backup, auto-record

**Keep**:
Saving the whole Rewind as a new Take. Gaps in the Rewind come out as silence, so the Take keeps clock time. Every Keep saves the whole window, even if it overlaps an earlier Keep.

**Takes folder**:
Where Takes are saved: `~/Music/FM1/`.

**USB level**:
The Synth's own setting for whether the Synth audio follows its MASTER knob (MASTER) or stays at full level (FIXED). FIXED lets the user silence the Synth's speaker with the knob while the computer still hears it.

**PC only**:
The mode where the Synth audio stays at full level while the MASTER knob only sets the Synth speaker, so the Synth is heard on the computer only once the knob is down. It is the USB level FIXED, which the app can switch on Felucca; SLOOP calls it USB AUDIO FULL and only the Synth's menu switches it.
_Avoid_: mute mode, USB-only

**Synth speaker**:
The Synth's built-in loudspeaker. Only the MASTER knob or a plug in the headphone jack silences it; the app cannot.

**Track**:
One of the Synth's four sound parts, each with its own engine, preset, sound settings and steps.

**Selected track**:
The Track the Synth's keys play and its screen edits. There is one Selected track: choosing a Track on the Panel selects it on the Synth too, and the other way round.

**Panel**:
The part of FM1 Desk that shows the Synth's current sound and mixer values and changes them, like turning the Synth's own knobs. It follows changes made on the Synth as they happen, but it draws its own view: it is not a copy of the Synth's screen and does not know which page the Synth shows. A change made on the Panel is not saved on the Synth until the user saves there.
_Avoid_: screen, display, mirror, remote

## Relationships

- **Passthrough** and **Takes** both read the **Synth audio** and run independently of each other.
- A **Take** is saved in the **Takes folder**.
- The **Panel** and the Synth's own controls change the same values; each sees the other's changes.
- A **Take**'s audio and **Synth MIDI** are renamed and trashed together.
- **Keep** turns the **Rewind** into a **Take**; the **Rewind** goes on capturing.
- **Rewind** runs independently of Record: a **Take** being recorded also shows up in the **Rewind**.

## Example dialogue

> **Dev:** "If **Passthrough** is off, can I still record a **Take**?"
> **User:** "Yes. **Passthrough** only decides whether I hear the **Synth audio** on the computer."

## Flagged ambiguities

- "Mimic what's on the display" meant showing the Synth's values, not its pixels: the firmware cannot send its screen. This is resolved by the **Panel**.
- "Turn the synth volume down" meant silencing the **Synth speaker** while keeping the **Synth audio**. This is resolved by **PC only**: the app sets the **USB level** to FIXED, and the user turns the knob down.
