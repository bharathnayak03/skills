# Telemetry and calibration notes

## What the .SRT contains
One block per video frame: `latitude`, `longitude`, `rel_alt` (from takeoff), `abs_alt`, exposure, and an orientation that depends on the model. `replay.json` records which was found, in `orientation`:

| Value | Source | Heading |
|---|---|---|
| `quaternion` | `pp_current: w, x, y, z` (seen on Neo 2) | Real camera orientation, but yaw is relative to an arbitrary zero. Needs `north_offset`. |
| `gimbal` | `gb_yaw`, `gb_pitch`, `gb_roll` | Treated as already relative to true north, offset 0. A few degrees of compass error is common; fix with the blend check. |
| `course` | nothing logged | Guessed from direction of travel, camera level. Wrong while hovering, panning or flying backwards. Warn the user; projection may not line up. |

Only the `quaternion` format has been checked against real footage. The others were tested with converted files, so verify their alignment carefully.

Position is `0, 0` until GPS locks, sometimes for 10+ seconds. The replay holds the drone at the first fix and says so on screen.

## Conventions
- Quaternion rotates camera to north-east-down; forward is +x, up is −z.
- `true heading = logged yaw + north_offset`.
- `f_ratio` = focal length in pixels / frame width. Horizontal FOV = 2·atan(0.5 / f_ratio). It changes with aspect ratio, crop, zoom and stabilisation mode, so portrait and landscape clips differ. Measured on a Neo 2: 0.56 at 16:9 (about 83°), 1.28 at 9:16.

## How each estimate can fail
- **Lens from panning:** needs 6+ s of slow yaw while hovering above 20 m with the camera level. A match score under 0.35 is rejected and the Neo 2 default is used, which is wrong for other models. For those, tune `f_ratio` in the blend check using objects near both edges.
- **GPS course:** assumes the drone flies where the camera points. Sideways, backwards or orbiting flight gives a steady but false answer. Wind crab adds 2–5°.
- **Sun:** the most accurate when it is really the sun. Accepted only if a small bright spot sits at the computed solar height in several frames. A wrong `utc_offset` breaks it.
- **Sun and GPS disagree by over 12°:** the script leaves north unset. Check `utc_offset`, then whether the drone was flying forwards, then use landmarks.
- **Landmarks:** far-off water and tall towers are best. Near objects shift with small GPS errors.

## Map data
- Building coverage and heights vary greatly by country. Untagged buildings get a guessed 2–4 floors.
- Elevation is about 10–30 m resolution and includes roofs and trees, so it is smoothed. Expect errors of a few metres.
- Overpass (the map server) is a shared free service. On a timeout, wait a minute; don't loop on it.
