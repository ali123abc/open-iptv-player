# Spike #142: pause and rewind live TV

Status: feasibility note (1 Jan 2027). No `src/` change yet.

## Findings

- `fv.Video` exposes `pause`, `play`, `seek`, `get_current_position` and `get_duration`.
  `VideoConfiguration.mpv_properties` is applied once when the player opens, so mpv cache
  settings can be set for live channels only.
- mpv can pause a live stream and keep reading into its demuxer cache; playing again resumes
  from the paused point, and it can seek back inside the cached span. The span is limited by
  `demuxer-max-bytes` (forward) and `demuxer-max-back-bytes` (already played). Suggested for
  live: `cache=yes`, `demuxer-max-bytes=150MiB`, `demuxer-max-back-bytes=150MiB`. At a
  typical 4 to 8 Mbit/s HD channel that is roughly 2 to 5 minutes of rewind, using RAM.
- This uses the ONE connection the channel already has. No second stream is opened, so the
  one-connection rule is not affected. It does not depend on provider catch-up (`tv_archive`).
- Unknowns that need a real line: whether the provider's MPEG-TS stream keeps timestamps that
  let mpv seek inside the cache, and how the player reports position for a live stream
  (`get_duration` may be 0). If seeking does not work, the fallback is pause only.
- Pause with a long gap: the provider may drop an idle connection. The reopen logic from PR
  148 would then jump to the live edge, which is an acceptable result.

## Recommended route

1. Live only: add the cache properties to `mpv_options` in `main.play` when `live` is true.
2. Add Pause/Play and "Back 10 s" / "Back 30 s" buttons and keys to the live controls
   (today live has none), plus a "Back to live" button when behind the live edge.
3. Show "Behind live by N s" using position versus the cache end; hide the control if the
   position cannot be read.

## Risks

- Real provider behaviour is unproven: label the first PR `needs-human` and ask Ali to try
  pause, back 30 s and back to live on a real channel.
- RAM use: make the size a setting later (off by default is an option).
- Touches `views/player.py` and `player_keys.py`, which PRs 148 and 164 change: build it after
  they merge.

## Size and split

1. mpv cache options for live plus pause/play button and key: about 100 lines.
2. Back 10/30 s, Back to live, and the behind-live label: about 150 lines.
