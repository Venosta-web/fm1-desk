# The Panel redraws the Synth's values instead of copying its screen

Felucca cannot send its screen: the 240×240 display is drawn in strips straight to the panel with no full framebuffer, and the editor protocol has no command for pixels, the current page or button presses. So the Panel draws its own view of the Synth's values (read with GET/DUMP/DESC, kept live with WATCH pushes) and does not follow which page the Synth shows. A pixel-faithful copy would need a new firmware command, which means maintaining a Felucca fork or getting it merged upstream; we chose not to depend on that.

## Considered Options

- **Pixel mirror**: needs a firmware change; a full frame is about 130 KB as SysEx, so only changed strips would be practical. Possible later if upstream adds a screen or button-event command.
- **Run the firmware's own UI code (`web/emu`) in the app**: looks identical but cannot follow the Synth's page without its button input, so it would mislead more than an honest own view.
