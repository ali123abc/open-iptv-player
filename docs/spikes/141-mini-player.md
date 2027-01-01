# Spike #141: mini player for a live channel

Status: feasibility note (1 Jan 2027). No `src/` change yet.

## What the code does today

`App.show()` clears `page.controls` and adds the new view. The player is a `PlayerView`
that owns one `fv.Video`. Leaving the player calls `streams.close()` (rule 5), which
releases and disposes the native player. So today any navigation ends the stream.

## Findings

- `flet-video` gives one Flutter `VideoControl` per `fv.Video`. Flutter disposes the native
  player when the control leaves the tree (`video.dart`, `dispose`). Moving the same Python
  control to another parent re-creates the Flutter widget, so the stream would stop.
- Resizing is safe: changing `width`, `height` or `expand` on a control that stays at the same
  place in the tree updates the widget without disposing it.
- A second `fv.Video` is not needed and not wanted: the mini player IS the playing stream, so
  the one-connection rule holds with no change to `OneStream`.

## Recommended route

1. Make the page root a persistent `ft.Stack` with two layers: the screen (swapped by
   `show()`), and a player layer that holds the `PlayerView` while a stream is open.
2. Full mode: the player layer fills the stack and covers the screen. Mini mode: the same
   layer is a fixed-size box in the bottom-right corner (for example 320 x 180) with a small
   bar (title, expand, close). The control is never removed, only resized and moved.
3. `show()` only swaps layer 0. `back_from_player` (full mode Back) still closes the stream;
   a new "Minimise" button switches to mini mode instead of closing.
4. Starting another channel or any film replaces the stream as today (`OneStream.open`),
   and the mini player simply shows the new one. Close (X) calls `streams.close()`.
5. Guide lines, autoplay countdown and the resume saver stay on the `PlayerView` and keep
   working in mini mode. Keyboard shortcuts only apply in full mode.

## Risks

- Can only be proven on a real display: resize-without-dispose is expected from Flutter's
  model but untested here. The first build needs a try on the Mac and Windows test builds.
- Touches `main.py` (`show`, `play`, `back_from_player`) and `views/player.py`, which PRs
  143, 146, 148 and 164 also change. Build it after those merge, or stack it on the combined
  test branch.
- Live only for the first version: films resume from a saved position and are better closed.

## Size and split

1. Persistent root stack plus layers (`show()` change), no behaviour change: about 120 lines.
2. Minimise / Expand / Close buttons and mini layout: about 200 lines.
3. Polish: drag to another corner, remember the corner, Esc handling: optional.
