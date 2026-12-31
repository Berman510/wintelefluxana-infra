# The recording behind /demo.html

`site/assets/demo/rdr2-2026-12-05.js` holds 100 minutes of real readings, one per second, around two GPU driver
failures. The browser loads only that file. It never talks to a database or to Grafana.

## Make it again

```powershell
# 1. Read the session into a PRIVATE folder outside this repository (SELECT only, viewer token)
python tools/telemetry-demo/fetch.py tools/telemetry-demo/rdr2-2026-12-05.json --token-file FILE --datasource UID --out PRIVATE
# 2. Build the public file, or compare with the committed one
python tools/telemetry-demo/prepare.py tools/telemetry-demo/rdr2-2026-12-05.json --raw PRIVATE
python tools/telemetry-demo/prepare.py tools/telemetry-demo/rdr2-2026-12-05.json --raw PRIVATE --check
```

Both refuse a private folder inside the repository. `fetch.py` stops when the window holds data of more than one PC; choose
one with `--host`. It reads the sensor names of WTFA 1.x (`sensorName`, `readingName`). A 2.x recording names them differently
and would need its own reader.

## Rules

- **Allowlist.** Only the sensors and event ids named in the config are copied, by exact name. No tag, message, device
  path, host or other program is read into the output.
- **Checked twice.** `validate()` accepts only known keys, types, words and ranges. An unknown word (a PC name) stops the
  run. The tests repeat it on the committed file, and `scripts/content_scan.py` scans it again before publishing.
- **Nothing invented.** Each reading keeps its own second and is only rounded. A missing second is `null` and is drawn
  as a gap. There is no interpolation, smoothing or downsampling.
- **Whole-session claims** ("no thermal limit") come from `constant` in the config: the build fails if any reading differs.

## Another session

Copy the config, change the window, names and events, and extend `WORDS`, `METRICS` and `ID_WORDS` in `prepare.py` by hand for new names. Then
write the page's text from the data: `tests/test_demo.py` compares every marked number on the page with the file.

## Why no chart library

uPlot (about 50 KB, MIT) and ECharts (far larger, Apache-2.0) were considered. The page needs one line per graph, gaps, event
lines and a shared crosshair, which is about 150 lines of canvas code. Drawing all 6,000 seconds takes a few
milliseconds, so nothing has to be thinned out, and there is no dependency to update.
