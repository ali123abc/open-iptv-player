"""Full-window player for one channel, movie or episode."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import flet as ft
import flet_video as fv  # type: ignore[import-untyped]

from iptv_app.playback import (
    STABLE_SECS,
    STALL_SECS,
    NextUp,
    friendly_error,
    reconnect_delay,
)
from iptv_app.player_keys import (
    SKIP_BACK,
    SKIP_FORWARD,
    VOLUME_STEP,
    Action,
    action_for_key,
    shortcut_help,
    skip_target,
    volume_after,
)
from iptv_app.theme import metrics
from iptv_core.progress import ProgressStore

log = logging.getLogger(__name__)

SUBTITLES_ON = "Hide subtitles"
SUBTITLES_OFF = "Show subtitles"
AUTOPLAY_SECONDS = 8  # how long the next episode waits before it starts
TITLE_WIDTH = 640  # fits beside Back in the narrowest window
SEEK_POLL_SECS = 0.5  # how often to ask whether the stream is ready to be moved through
SEEK_READY_TIMEOUT_SECS = 45  # a provider can take a while to open a film
SEEK_ATTEMPTS = 5
SEEK_TOLERANCE_SECS = 5
SAVE_EVERY_SECS = 10  # how often the position is kept; a crash loses at most this much
MINI_WIDTH, MINI_HEIGHT, MINI_MARGIN = 320, 180, 16
MINI_LAYOUT: dict[str, Any] = {
    "width": MINI_WIDTH,
    "height": MINI_HEIGHT,
    "right": MINI_MARGIN,
    "bottom": MINI_MARGIN,
    "border_radius": 12,
    "clip_behavior": ft.ClipBehavior.ANTI_ALIAS,
}
TRACK = ft.Colors.with_opacity(0.3, ft.Colors.ON_SURFACE)


def _controls(
    top: list[ft.Control], live: bool, extra: list[ft.Control] | None = None
) -> fv.MaterialDesktopVideoControls:
    """The player's own bars in theme colours. They hide while the mouse is still.

    Backgrounds on these bars are opaque, and the page gets no per-tick position events:
    in full screen on an older Mac, translucent layers over the video and a busy event
    channel made the picture flash and lag whenever the bars faded in.
    """
    bottom: list[ft.Control | fv.VideoBarItem] = [
        fv.VideoPlayOrPauseButton(),
        fv.VideoVolumeButton(),
        fv.VideoSpacer(),
        *(extra or []),
        fv.VideoFullscreenButton(),
    ]
    # A live channel can't be moved through, so it gets a badge in place of a position.
    bottom.insert(2, _live_badge() if live else fv.VideoPositionIndicator())
    return fv.MaterialDesktopVideoControls(
        visible_on_mount=True,
        display_seek_bar=not live,
        top_button_bar=[*top],
        bottom_button_bar=bottom,
        button_bar_height=72,
        button_bar_button_color=ft.Colors.ON_SURFACE,
        seek_bar_height=5,
        seek_bar_hover_height=8,
        seek_bar_color=TRACK,
        seek_bar_hover_color=TRACK,
        seek_bar_buffer_color=TRACK,
        seek_bar_position_color=ft.Colors.PRIMARY,
        seek_bar_thumb_color=ft.Colors.PRIMARY,
        volume_bar_color=TRACK,
        volume_bar_active_color=ft.Colors.ON_SURFACE,
        volume_bar_thumb_color=ft.Colors.ON_SURFACE,
    )


def _live_badge() -> ft.Control:
    return ft.Container(
        ft.Text("Live", theme_style=ft.TextThemeStyle.LABEL_MEDIUM, color=ft.Colors.ON_TERTIARY),
        bgcolor=ft.Colors.TERTIARY,
        border_radius=metrics().radius,
        padding=ft.Padding.symmetric(horizontal=metrics().gap_small, vertical=metrics().gap_tiny),
        margin=ft.Margin.only(left=metrics().gap_small),
    )


class PlayerView(ft.Container):
    """Shows one stream. ``release`` stops it and disposes the native player."""

    def __init__(
        self,
        title: str,
        url: str,
        on_back: Callable[[], Awaitable[None]],
        live: bool = False,
        progress: ProgressStore | None = None,
        key: str | None = None,
        start_at: float = 0.0,
        next_up: NextUp | None = None,
        autoplay_next: bool = True,
        mpv_options: dict[str, str] | None = None,
        on_drop: Callable[[int], Awaitable[None]] | None = None,
        retries: int = 0,
        on_step: Callable[[int], None] | None = None,
        on_minimise: Callable[[], Awaitable[None]] | None = None,
        mini: bool = False,
        on_expand: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.mini = mini and live  # the corner player is for live channels only
        self._on_minimise = on_minimise if live and not self.mini else None
        # Live only: ``on_step(-1 or +1)`` asks for the previous or next channel in the list.
        self._on_step = on_step if live else None
        # Live only: ``on_drop(n)`` opens the same channel again as retry n.
        self._on_drop = on_drop if live else None
        self.retries = retries
        self._watchdog: asyncio.Task[None] | None = None
        self._dropping = False
        self._retry: asyncio.Task[None] | None = None
        self.autoplay_next = autoplay_next
        self.title = title
        self.next_up = next_up
        self._countdown: asyncio.Task[None] | None = None
        self._progress = progress if key and not live else None
        self._key = key
        self._start_at = start_at
        self._saver: asyncio.Task[None] | None = None
        self._resumer: asyncio.Task[None] | None = None
        self._started = time.monotonic()

        async def back(_: ft.Event[ft.IconButton] | ft.Event[ft.FilledButton]) -> None:
            await on_back()

        self.names: list[ft.Text] = []
        self._guide_before = ""
        self._pending = False

        def heading(guide: ft.Text) -> ft.Control:
            name = ft.Text(
                title,
                theme_style=ft.TextThemeStyle.TITLE_LARGE,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
            self.names.append(name)
            return ft.Container(
                ft.Column([name, guide], spacing=0, tight=True),
                bgcolor=ft.Colors.SURFACE_DIM,
                border_radius=metrics().radius,
                padding=ft.Padding.symmetric(
                    horizontal=metrics().gap, vertical=metrics().gap_small
                ),
                margin=ft.Margin.only(left=metrics().gap_small),
                max_width=TITLE_WIDTH,  # the player's bar ignores expand
            )

        # One line for each set of controls: in the window, and in full screen.
        self.guides = [
            ft.Text(
                color=ft.Colors.ON_SURFACE_VARIANT,
                theme_style=ft.TextThemeStyle.BODY_SMALL,
                visible=False,
                no_wrap=True,
            )
            for _ in range(2)
        ]
        back_button = ft.IconButton(
            ft.Icons.ARROW_BACK,
            tooltip="Back",
            on_click=back,
            icon_color=ft.Colors.ON_SURFACE,  # these bars sit outside the page's icon theme
            bgcolor=ft.Colors.SURFACE_DIM,
        )
        # Live channels rarely carry subtitles, so only movies and episodes get the button.
        self.live = live
        self.premute_volume: float | None = None  # level to return to when unmuting
        self.subtitles_on = True
        self.subtitle_buttons = [] if live else [self._subtitle_button() for _ in range(2)]
        self.next_buttons = [self._next_button() for _ in range(2)] if next_up else []
        # Skip buttons, one set for each set of controls; a live channel has none.
        self.skip_buttons = [] if live else [self._skip_buttons() for _ in range(2)]
        # Previous and next channel, one pair for each set of controls; live only.
        self.channel_buttons = [self._channel_buttons() for _ in range(2)] if self._on_step else []
        self.video = fv.Video(
            playlist=[fv.VideoMedia(url)],
            autoplay=True,
            expand=True,
            title="Open IPTV Player",
            controls=self._mini_controls(back, on_expand)
            if self.mini
            else {
                fv.VideoControlsMode.NORMAL: _controls(
                    [back_button, heading(self.guides[0])], live, self._extras(0)
                ),
                # Full screen is left with its own button or Esc, and only then Back.
                fv.VideoControlsMode.FULLSCREEN: _controls(
                    [heading(self.guides[1])], live, self._extras(1)
                ),
            },
            configuration=fv.VideoConfiguration(mpv_properties=dict(mpv_options or {})),
            on_error=self._on_error,
            on_load=self._on_load,
            on_complete=self._on_complete,
        )
        self.error = ft.Text(text_align=ft.TextAlign.CENTER)
        self.error_card = ft.Container(
            ft.Column(
                [
                    ft.Icon(ft.Icons.ERROR_OUTLINE, size=40, color=ft.Colors.ERROR),
                    self.error,
                    ft.FilledButton("Back", on_click=back),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=metrics().gap,
                tight=True,
            ),
            visible=False,
            width=440,
            padding=metrics().gap_large,
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            border_radius=metrics().radius,
        )
        self.autoplay_text = ft.Text(text_align=ft.TextAlign.CENTER)
        self.autoplay_card = ft.Container(
            ft.Column(
                [
                    self.autoplay_text,
                    ft.Row(
                        [
                            ft.FilledButton("Play now", on_click=self.play_next),
                            ft.OutlinedButton("Cancel", on_click=self.cancel_autoplay),
                        ],
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=metrics().gap,
                tight=True,
            ),
            visible=False,
            width=440,
            padding=metrics().gap_large,
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            border_radius=metrics().radius,
        )
        self.help_card = ft.Container(
            ft.Column(
                [
                    ft.Text("Keyboard shortcuts", theme_style=ft.TextThemeStyle.TITLE_MEDIUM),
                    *[
                        ft.Row(
                            [
                                ft.Text(keys, weight=ft.FontWeight.BOLD, width=130),
                                ft.Text(what),
                            ]
                        )
                        for keys, what in shortcut_help(live)
                    ],
                    ft.Text(
                        "Press any key to close.",
                        color=ft.Colors.ON_SURFACE_VARIANT,
                        theme_style=ft.TextThemeStyle.BODY_SMALL,
                    ),
                ],
                spacing=metrics().gap_small,
                tight=True,
            ),
            visible=False,
            padding=metrics().gap_large,
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            border_radius=metrics().radius,
        )
        super().__init__(
            content=ft.Stack(
                [self.video, self.error_card, self.autoplay_card, self.help_card],
                alignment=ft.Alignment.CENTER,
                expand=True,
            ),
            bgcolor=ft.Colors.SHADOW,
            expand=not self.mini,
            **(MINI_LAYOUT if self.mini else {}),
        )

    def _next_button(self) -> ft.IconButton:
        assert self.next_up is not None
        return ft.IconButton(
            ft.Icons.SKIP_NEXT,
            tooltip=f"Next episode: {self.next_up.title}",
            on_click=self.play_next,
            icon_color=ft.Colors.ON_SURFACE,
        )

    async def play_next(self, _: ft.Event[Any] | None = None) -> None:
        """Hand over to the next episode; the app releases this stream before it opens."""
        if self.next_up is None:
            return
        self._cancel_countdown()
        await self.next_up.play()

    def cancel_autoplay(self, _: ft.Event[ft.OutlinedButton] | None = None) -> None:
        self._cancel_countdown()
        self.autoplay_card.visible = False
        with contextlib.suppress(RuntimeError):  # not on screen
            self.autoplay_card.update()

    def _cancel_countdown(self) -> None:
        task, self._countdown = self._countdown, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    def _on_complete(self, e: ft.Event[fv.Video]) -> None:
        """The episode ended: offer the next one, and start it unless cancelled.

        media_kit's ``completed`` stream also reports ``false`` each time a video opens, and
        flet-video forwards every value, so only a true payload means the episode finished.
        """
        if str(e.data).lower() != "true":
            return
        if self._on_drop is not None:
            self._start_drop("The stream ended.")
            return
        if self.next_up is None or not self.autoplay_next or self._countdown is not None:
            return  # with autoplay off, the Next button is still there
        self.video.fullscreen = False  # the card sits in the window, not over full screen
        with contextlib.suppress(RuntimeError):  # not on screen
            self.video.update()
        self.autoplay_card.visible = True
        self._countdown = asyncio.create_task(self._count_down())

    async def _count_down(self) -> None:
        assert self.next_up is not None
        for left in range(AUTOPLAY_SECONDS, 0, -1):
            self.autoplay_text.value = f"Next: {self.next_up.title}\nStarting in {left} s"
            with contextlib.suppress(RuntimeError):  # not on screen
                self.autoplay_card.update()
            await asyncio.sleep(1)
        self._countdown = None  # so releasing this player doesn't cancel its own hand-over
        await self.next_up.play()

    def _mini_controls(
        self,
        close: Callable[..., Awaitable[None]],
        on_expand: Callable[[], Awaitable[None]] | None,
    ) -> dict[fv.VideoControlsMode, fv.MaterialDesktopVideoControls]:
        """The corner player's own bars: title, make big again, close. Nothing else fits."""

        async def expand(_: ft.Event[ft.IconButton]) -> None:
            if on_expand is not None:
                await on_expand()

        top: list[ft.Control] = [
            ft.IconButton(
                ft.Icons.OPEN_IN_FULL,
                tooltip="Full size",
                on_click=expand,
                icon_color=ft.Colors.ON_SURFACE,
                icon_size=18,
            ),
            ft.Text(
                self.title,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
                theme_style=ft.TextThemeStyle.LABEL_MEDIUM,
                width=170,
            ),
            ft.IconButton(
                ft.Icons.CLOSE,
                tooltip="Close",
                on_click=close,
                icon_color=ft.Colors.ON_SURFACE,
                icon_size=18,
            ),
        ]
        bars = fv.MaterialDesktopVideoControls(
            visible_on_mount=True,
            display_seek_bar=False,
            top_button_bar=top,
            bottom_button_bar=[fv.VideoPlayOrPauseButton(), fv.VideoVolumeButton()],
            button_bar_height=36,
            button_bar_button_color=ft.Colors.ON_SURFACE,
        )
        return {fv.VideoControlsMode.NORMAL: bars, fv.VideoControlsMode.FULLSCREEN: bars}

    def _extras(self, which: int) -> list[ft.Control]:
        skips = self.skip_buttons[which] if self.skip_buttons else []
        subtitles = self.subtitle_buttons[which : which + 1]
        following = self.next_buttons[which : which + 1]
        channels = self.channel_buttons[which] if self.channel_buttons else []
        mini = [self._minimise_button()] if self._on_minimise else []
        return [*mini, *channels, *skips, *following, *subtitles]

    def _minimise_button(self) -> ft.IconButton:
        async def click(_: ft.Event[ft.IconButton]) -> None:
            if self._on_minimise is not None:
                await self._on_minimise()

        return ft.IconButton(
            ft.Icons.PICTURE_IN_PICTURE_ALT,
            tooltip="Keep watching in a small window",
            on_click=click,
            icon_color=ft.Colors.ON_SURFACE,
        )

    def _channel_buttons(self) -> list[ft.Control]:
        def button(icon: ft.IconData, tip: str, action: Action) -> ft.IconButton:
            async def click(_: ft.Event[ft.IconButton]) -> None:
                await self.do(action)

            return ft.IconButton(icon, tooltip=tip, on_click=click, icon_color=ft.Colors.ON_SURFACE)

        return [
            button(
                ft.Icons.SKIP_PREVIOUS, "Previous channel (Page Down, P)", Action.PREVIOUS_CHANNEL
            ),
            button(ft.Icons.SKIP_NEXT, "Next channel (Page Up, N)", Action.NEXT_CHANNEL),
        ]

    def show_pending(self, title: str) -> None:
        """Show the channel being switched to at once; its stream opens a moment later."""
        self.title = title
        self._dropping = True  # the old stream is about to go: don't reopen it
        if not self._pending:  # a second press keeps the first line to go back to
            self._guide_before = self.guides[0].value or ""
        self._pending = True
        for name in self.names:
            name.value = title
            with contextlib.suppress(RuntimeError):  # not on screen
                name.update()
        self.show_guide("Switching channel\u2026")

    def _skip_buttons(self) -> list[ft.Control]:
        def button(icon: ft.IconData, tip: str, action: Action) -> ft.IconButton:
            async def click(_: ft.Event[ft.IconButton]) -> None:
                await self.do(action)

            return ft.IconButton(icon, tooltip=tip, on_click=click, icon_color=ft.Colors.ON_SURFACE)

        return [
            button(ft.Icons.REPLAY_10, f"Back {SKIP_BACK:.0f} seconds", Action.SKIP_BACK),
            button(ft.Icons.FORWARD_30, f"Forward {SKIP_FORWARD:.0f} seconds", Action.SKIP_FORWARD),
        ]

    async def handle_key(
        self, key: str, ctrl: bool = False, alt: bool = False, meta: bool = False
    ) -> bool:
        """Run the action for a key press; False if the key means nothing here."""
        if self.help_card.visible:  # any key closes the list
            self._set_help(False)
            return True
        action = action_for_key(key, self.live, ctrl, alt, meta)
        if action is None:
            return False
        await self.do(action)
        return True

    async def do(self, action: Action) -> None:
        """One player action, shared by the buttons and the keyboard."""
        try:
            if action is Action.PLAY_PAUSE:
                await self.video.play_or_pause()
            elif action in (Action.SKIP_BACK, Action.SKIP_FORWARD):
                delta = SKIP_FORWARD if action is Action.SKIP_FORWARD else -SKIP_BACK
                position = (await self.video.get_current_position()).in_milliseconds / 1000
                duration = (await self.video.get_duration()).in_milliseconds / 1000
                await self.video.seek(ft.Duration(seconds=skip_target(position, duration, delta)))
            elif action in (Action.PREVIOUS_CHANNEL, Action.NEXT_CHANNEL):
                if self._on_step is not None:
                    self._on_step(1 if action is Action.NEXT_CHANNEL else -1)
            elif action is Action.FULLSCREEN:
                self.video.fullscreen = not self.video.fullscreen
            elif action is Action.EXIT_FULLSCREEN:
                self.video.fullscreen = False
            elif action is Action.HELP:
                self._set_help(not self.help_card.visible)
            elif action is Action.MUTE:
                self._toggle_mute()
            elif action is Action.VOLUME_UP:
                self._set_volume(volume_after(float(self.video.volume), VOLUME_STEP))
            elif action is Action.VOLUME_DOWN:
                self._set_volume(volume_after(float(self.video.volume), -VOLUME_STEP))
            if action in (Action.FULLSCREEN, Action.EXIT_FULLSCREEN):
                self._refresh()
        except Exception as exc:  # a key press must never take the app down
            log.warning("Player action %s failed: %s", action.value, type(exc).__name__)

    def _toggle_mute(self) -> None:
        if self.premute_volume is None:
            self.premute_volume = float(self.video.volume) or VOLUME_STEP
            self._set_volume(0.0, remember=True)
        else:
            volume, self.premute_volume = self.premute_volume, None
            self._set_volume(volume, remember=True)

    def _set_volume(self, volume: float, remember: bool = False) -> None:
        if not remember:
            self.premute_volume = None  # moving the volume ends a mute
        self.video.volume = volume
        self._refresh()

    def _set_help(self, visible: bool) -> None:
        self.help_card.visible = visible
        with contextlib.suppress(RuntimeError):  # not on screen
            self.help_card.update()

    def _refresh(self) -> None:
        with contextlib.suppress(RuntimeError):  # not on screen
            self.video.update()

    def _subtitle_button(self) -> ft.IconButton:
        return ft.IconButton(
            ft.Icons.SUBTITLES,
            tooltip=SUBTITLES_ON,
            on_click=self.toggle_subtitles,
            icon_color=ft.Colors.ON_SURFACE,
        )

    async def toggle_subtitles(self, _: ft.Event[ft.IconButton] | None = None) -> None:
        """Show or hide subtitles; the picture and sound carry on."""
        self.subtitles_on = not self.subtitles_on
        self.video.subtitle_track = (
            fv.VideoSubtitleTrack.auto() if self.subtitles_on else fv.VideoSubtitleTrack.none()
        )
        for button in self.subtitle_buttons:
            button.icon = ft.Icons.SUBTITLES if self.subtitles_on else ft.Icons.SUBTITLES_OFF
            button.tooltip = SUBTITLES_ON if self.subtitles_on else SUBTITLES_OFF
            with contextlib.suppress(RuntimeError):  # not on screen
                button.update()
        with contextlib.suppress(RuntimeError):
            self.video.update()

    def show_guide(self, line: str) -> None:
        """Now and next under the title; an empty line hides it."""
        for guide in self.guides:
            guide.value = line
            guide.visible = bool(line)
            with contextlib.suppress(RuntimeError):  # not on screen
                guide.update()

    def restore(self, title: str) -> None:
        """The switch came back to this channel: show it again and keep watching it drop."""
        self.title = title
        self._pending = False
        self._dropping = False
        for name in self.names:
            name.value = title
            with contextlib.suppress(RuntimeError):  # not on screen
                name.update()
        self.show_guide(self._guide_before)

    async def release(self) -> None:
        """Stop playback and drop the native player so the server connection closes."""
        self._cancel_countdown()
        for task in (self._saver, self._resumer, self._watchdog, self._retry):
            if task is not None and task is not asyncio.current_task():
                task.cancel()  # the retry task itself is the one releasing: let it finish
        self._saver = self._resumer = self._watchdog = self._retry = None
        await self.save_position()
        try:
            await self.video.stop()
        finally:
            self.video.playlist = []
            self.content = None
            if self.page:
                self.update()

    def _on_error(self, e: ft.Event[fv.Video]) -> None:
        message = friendly_error(str(e.data) if e.data is not None else None)
        if self._on_drop is not None and self._start_drop(message):
            return
        self._show_error(message)

    def _show_error(self, message: str) -> None:
        self.error.value = message
        self.error_card.visible = True
        with contextlib.suppress(RuntimeError):  # not on screen
            self.error_card.update()

    def _start_drop(self, message: str) -> bool:
        """A live stream stopped: reopen it after a short wait, or show why it can't be.

        Returns False once the retries are used up, so the caller shows the error instead.
        """
        if self._dropping:
            return True
        delay = reconnect_delay(self.retries)
        if delay is None:
            self._dropping = True
            self._show_error(f"{message} It dropped too many times to keep trying.")
            return True
        self._dropping = True
        log.warning("Live stream dropped; reconnecting in %.0f s (try %d)", delay, self.retries + 1)
        self._show_error("The stream dropped. Reconnecting\u2026")
        self._retry = asyncio.create_task(self._reconnect(delay))
        return True

    async def _reconnect(self, delay: float) -> None:
        await asyncio.sleep(delay)
        if self._on_drop is None or self.content is None:
            return  # the player was released while waiting
        try:
            await self._on_drop(self.retries + 1)
        except Exception as exc:
            log.warning("Reconnect failed: %s", type(exc).__name__)

    async def _watch(self) -> None:
        """Catch a live picture that froze without an error: no movement for STALL_SECS."""
        last, since, stable = -1.0, time.monotonic(), time.monotonic()
        while True:
            await asyncio.sleep(3)
            try:
                position = (await self.video.get_current_position()).in_milliseconds / 1000
                playing = await self.video.is_playing()
            except Exception as exc:  # not ready yet
                log.debug("Live watch skipped: %s", type(exc).__name__)
                continue
            now = time.monotonic()
            if not playing or position != last:
                last, since = position, now
                if playing and now - stable >= STABLE_SECS:
                    self.retries = 0  # it holds: a later drop starts the count again
                continue
            stable = now
            if now - since >= STALL_SECS and not self._dropping and self._start_drop("Frozen."):
                return

    async def _on_load(self, _: ft.Event[fv.Video]) -> None:
        log.info("Player ready after %.2fs", time.monotonic() - self._started)
        if self._on_drop is not None and self._watchdog is None:
            self._watchdog = asyncio.create_task(self._watch())
        if self._progress is None:
            return
        if self._start_at > 0 and self._resumer is None:
            self._resumer = asyncio.create_task(self._resume())
        if self._saver is None:
            self._saver = asyncio.create_task(self._save_loop())

    async def _resume(self) -> None:
        """Move to the saved position once the stream can be moved through.

        The player reports "loaded" before a provider's stream is ready, and a seek sent too
        early is dropped. So wait for a known duration, seek, check where playback actually
        is, and ask again if it did not move. Never raises: resuming must not block playback.
        """
        try:
            waited = 0.0
            while waited < SEEK_READY_TIMEOUT_SECS:
                if (await self.video.get_duration()).in_seconds > 0:
                    break
                await asyncio.sleep(SEEK_POLL_SECS)
                waited += SEEK_POLL_SECS
            for _ in range(SEEK_ATTEMPTS):
                await self.video.seek(ft.Duration(seconds=int(self._start_at)))
                await asyncio.sleep(SEEK_POLL_SECS * 2)
                now = (await self.video.get_current_position()).in_seconds
                if now >= self._start_at - SEEK_TOLERANCE_SECS:
                    return
            log.warning("Could not move to the saved position")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Could not resume: %s", type(exc).__name__)

    async def _save_loop(self) -> None:
        while True:
            await asyncio.sleep(SAVE_EVERY_SECS)
            await self.save_position()

    async def save_position(self) -> None:
        """Keep where playback is now. Never raises: progress must not break playback."""
        if self._progress is None or self._key is None:
            return
        if self._resumer is not None and not self._resumer.done():
            return  # still on the way to the saved spot: don't overwrite it with the start
        try:
            position = (await self.video.get_current_position()).in_seconds
            duration = (await self.video.get_duration()).in_seconds
            await self._progress.save(self._key, float(position), float(duration))
        except Exception as exc:
            # Visible in the log: a silent failure here once hid that nothing was being saved.
            log.warning("Could not save watch progress: %s", type(exc).__name__)
