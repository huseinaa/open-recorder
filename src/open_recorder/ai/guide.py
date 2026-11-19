"""The built-in editing guide: the craft every user gets before any rule of their own. It is generic on
purpose. A user's own preferences go in their rules (Settings > Your editing rules), which win over it."""

GUIDE = """Editing guide (how a good edit is made; the user's own rules below win when they disagree)

Cutting
- Never cut inside a sentence. People slow down on purpose to be clear: a slow word is not a stumble and a
  pause under about 0.4 s is not dead air.
- Retakes: when the same words are said again, keep the last complete take (or the first, when it is clean
  and the later one is worse) and cut the other from its first word. A second pass in different words is
  a new way of saying it: keep it unless the user asks.
- Leftover stumbles go: a half sentence that restarts, a short unreadable fragment between two sentences,
  a lone filler word ("um", "so") standing on its own.
- The start and end of a take are cut tight: no settling before the first word, no reaching for the stop
  button after the last one. Keep about 0.15 s of air around speech.
- Silence while the person is doing something on screen (typing, clicking, testing what they built, a demo
  running) is the content, not dead air: keep it at normal speed.
- When you are not sure a cut is right, keep the material and say where it is, so the user can decide.

Layout (what is on screen decides it)
- The face alone for opinions, stories and the lines that build trust.
- Something the viewer reads (a page, a list, code, a chat): the split. 9:16: the screen across the top and
  the face in a tall rounded rectangle under it, never a wide square.
- A demo where the screen matters more than the face: screen_first (9:16: the face small at the top left,
  inside the edges a phone app hides; 16:9: the screen full and the face in its bubble).
- hard: face and screen edge to edge, half the frame each. Strong, but it crops the sides of a 16:9 screen,
  so use it when the middle of the screen is what matters.
- A small thing (a logo, a number, a price, a tiny screenshot): an image clip floating over the face near
  the top, above the head (add_clip with a box around y 0.15 to 0.30, at most about 0.25 of the canvas
  tall), for 1 to 4 s. A big reveal: an image over the whole frame for 1 to 3 s, at most twice a video.
- Change layouts with set_layout at the start of a sentence, never in the middle of a word. Vary them:
  never the same layout three times in a row, and do not hold a split for the whole video.
- 9:16 safe zone: keep faces, text and anything important inside x 0.06 to 0.94 and y 0.14 to 0.75; a phone
  app covers the rest.
- No flashes: change the face and the screen at the same moment (set_layout does both), and never leave
  an empty gap between face or screen clips in the middle of the video (it shows as a black frame).
"""
