# Reach the Synth's MIDI through the ALSA sequencer, not amidi

The Rewind listens to the Synth MIDI the whole time the Synth is plugged in. While anything listens through the ALSA sequencer, the Synth's raw MIDI port is taken: `amidi -p hw:…` then fails with "Device or resource busy" (tested on the Felucca port). So PC only and the firmware read no longer use `amidi`. They send their SysEx requests and read the replies through the same sequencer client the Rewind listens with, which needs no pause and leaves no gap in the Rewind.

## Considered Options

- **Keep amidi and pause the Rewind's MIDI for each settings exchange.** Rejected: it leaves a gap of about a second in the Rewind on every plug-in and PC only press, and it still fights other programs for the raw port.
- **Hold the raw port with amidi for the Rewind too.** Rejected: one program per raw port means the web editor and installer could never open the Synth while the app runs.

## Consequences

Other sequencer clients, such as Chrome's Web MIDI on Linux, can share the Synth's port with the app. The README's advice to close the web editor before using PC only should be checked again once this is built (not yet tested).
