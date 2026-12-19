# FM1 Desk

A small Linux desktop app for listening to and recording an M-VAVE FM-1 synth running the Felucca firmware over USB.

## Language

**Synth**:
The M-VAVE FM-1 running Felucca firmware, connected over USB. It appears to the computer as the "Felucca" audio input and MIDI port.
_Avoid_: device, Felucca (as a noun for the hardware)

**Synth audio**:
The stereo stream the Synth sends to the computer over USB; it carries the Synth's master output.

**Passthrough**:
Playing the Synth audio live through the computer's default output. On by default; the last on/off choice is remembered.
_Avoid_: loopback, monitoring

**Take**:
One recording of the Synth audio, from Record to Stop, saved as one file named by its start time.
_Avoid_: recording session, clip

**Takes folder**:
Where Takes are saved: `~/Music/FM1/`.

**USB level**:
The Synth's own setting for whether the Synth audio follows its MASTER knob (MASTER) or stays at full level (FIXED). FIXED lets the user silence the Synth's speaker with the knob while the computer still hears it.

**Synth speaker**:
The Synth's built-in loudspeaker. Only the MASTER knob or a plug in the headphone jack silences it; the app cannot.

## Relationships

- **Passthrough** and **Takes** both read the **Synth audio** and run independently of each other.
- A **Take** is saved in the **Takes folder**.

## Example dialogue

> **Dev:** "If **Passthrough** is off, can I still record a **Take**?"
> **User:** "Yes. **Passthrough** only decides whether I hear the **Synth audio** on the computer."

## Flagged ambiguities

- "Turn the synth volume down" meant silencing the **Synth speaker** while keeping the **Synth audio**. This is resolved by setting **USB level** to FIXED, which is a setting on the Synth and not something the app does.
