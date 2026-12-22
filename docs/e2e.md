# End-to-end journeys

`make e2e` starts the fake Xtream server (`tests/e2e/fake_xtream/`), serves the app as a web page
(`tests/e2e/web_app.py`, with an in-memory keychain and a throwaway data folder) and drives it with
headless Chromium (Playwright). Journeys: wrong password, sign in, Live TV category and channel,
search, play a film, resume a film.

- Flutter draws to a canvas, so tests find things through the accessibility tree. The page fixture
  switches that on. The player's own bars have no accessible names: `leave_player` clicks Back by
  position.
- The video element is never in the page, so `TRACK_MEDIA` records every element that plays and
  tests read `currentTime` from it.
- Positions under 30 s are not saved, so the test video is 60 s and the resume journey skips ahead.
- The page may only reach localhost, plus Flutter's renderer (served from the app's own copy) and
  Google font files. Any other request fails the test.
- Failures leave a screenshot and a Playwright trace in `e2e-artifacts/`; passing runs keep nothing.
- Set `E2E_CHROMIUM_PATH` to use an existing Chromium instead of the one `playwright install` fetches.
