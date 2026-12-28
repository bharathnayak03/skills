---
name: drone-flight-replay
description: Turn DJI drone footage and its .SRT telemetry into an interactive 3D flight replay in the browser, with the drone flying its real GPS path over a 3D model of the real neighbourhood (OpenStreetMap buildings, real terrain) and the video projected onto the city from the drone's position. Use this whenever the user has a folder of DJI clips (Neo, Neo 2, Mini, Air, Mavic, Avata) or .SRT files and wants a flight replay, a 3D flight path, a map of where they flew, telemetry visualised, or "something cool/crazy" with drone data, even if they never say "replay". Also use it to calibrate a DJI camera's heading or field of view from footage.
---

# Drone flight replay

Produces a small local web app: a 3D city, the flight path coloured by height, the video in sync, four cameras (orbit, chase, drone's eye, top down) and live telemetry.

What makes it convincing is the **video projection**: the footage lands on the matching 3D buildings. That only works if the lens angle and true north are right, so calibration is the heart of this workflow. Budget your attention there, not on restyling the app.

Needs `python3` with numpy, `ffmpeg`, `node`, `curl`, and an internet connection for the map. Nothing else to install; three.js is bundled.

## Workflow

`S` is this skill's `scripts/` folder, `P` a new project folder outside the footage folder.

### 1. Prepare
```bash
python3 S/prepare.py <footage folder> P
```
Pairs videos with `.SRT` files, copies the app, makes 720p browser copies, groups clips into flights, and writes `P/replay.json`. It takes roughly half a minute per 4K clip on an Apple laptop; run it in the background. Originals are only read.

No `.SRT` files means no replay: DJI Fly records them only when "Video Subtitles" is on. Say so rather than inventing a path.

Look at `P/work/sheet*.jpg`, then edit `replay.json`:
- `label`: a short name for what each clip shows ("Sunset, part 1").
- `look`: `golden`, `day`, `overcast` or `night`. `auto` uses the sun's height but cannot see clouds, so set `overcast` yourself.
- `utc_offset`: taken from this computer. Correct it if the flight was in another timezone, because it drives the sun position.
- Remove clips not worth replaying. If locations are far apart, make one project per place.

### 2. Calibrate, and fetch the map
Independent, but both write `replay.json`, so run them one after the other.
```bash
python3 S/calibrate.py P
python3 S/fetch_map.py P
```
`calibrate.py` finds the lens from hover-and-pan sections, and north from GPS course and the sun, and prints its evidence. It leaves `north_offset` null when evidence is missing or contradictory. A null is a real answer: resolve it, don't fill in a guess or copy another flight's value, since the yaw zero is set at each power-on.

**If north is unknown**, run `python3 S/landmarks.py P <clip number> 0` and look at the image. Match a distinctive shape between the footage (top) and the map (bottom): a lake and its island, or a cluster of towers. Then
`north_offset = trial offset + (map bearing − footage bearing)`.
Use two landmarks in different directions; they should agree within about 3°. Set `north_source` to `landmarks`, and give the same offset to every clip in that flight.

More on the telemetry, the reasoning, and what goes wrong: `references/calibration.md`.

### 3. Build and run
```bash
python3 S/build.py P
node P/serve.mjs
```
Opens on http://localhost:4173 (set `PORT` to change it). It must be served, because browsers block video projection from `file://`. Re-run `build.py` after any `replay.json` edit, then reload.

### 4. Check the alignment (do not skip)
Numbers can look plausible and still be wrong; this view cannot. For **every flight**, pick a moment showing recognisable buildings, and in the browser console or JS tool run:
```js
__replay.load(0, false); __replay.setView('eye'); document.getElementById('proj').value = 0.5;
setTimeout(() => __replay.seek(110), 900)   // clip index, view, half blend, seconds
```
Screenshot after about 2 s. Real and 3D buildings should overlap.
- **Shifted sideways:** correct `north_offset`. If the footage sits to the *right* of the model by d degrees, subtract d; if left, add d. Convert pixels: at the image centre, 1° ≈ 0.01745 × `f_ratio` × (footage width on screen).
- **Aligned in the centre, drifting towards the edges:** `f_ratio` is wrong.
- **Shifted vertically everywhere:** takeoff was from a roof or slope.
- **Roof heights off on low buildings only:** normal, those heights are guesses.

Also check orbit and chase, play for a few seconds, and read the console for errors. A hidden browser pane throttles animation to a few frames per second, so don't diagnose slowness from there; time `__replay.tick` instead.

### 5. Hand over
Tell the user how to open it, their stats per flight, and which parts are estimates: how many buildings had mapped heights (`build.py` prints it), any stretch without GPS lock, and how north was found.

## Privacy

Flight paths often start at someone's home, and the last seconds of a clip often show faces.
- `fetch_map.py` requests only a box several km wide, snapped to a coarse grid. Keep it that way; don't send exact coordinates to other services.
- Keep the result local. Don't publish or deploy it unless the user asks, and then remind them it reveals where they flew.

## Changing the app

The app is `P/public/app.js` (plain three.js, no build step). Edit the project copy, not the skill. Keep the "© OpenStreetMap contributors" credit, which the map licence requires.
