# Talk to the Synth through the ALSA sequencer, shared with other programs

The Panel needs the Synth's MIDI port for as long as the app is open, because WATCH pushes stop unless the app pings about once a second. Opening the raw port with `amidi`, as PC only and the firmware check did, takes it exclusively and would lock out the Felucca web editor and installer whenever FM1 Desk runs. So the app talks to the Synth as an ALSA sequencer client, which several programs (Chrome included) can use at once; each then also sees the others' replies and must pick out its own.
