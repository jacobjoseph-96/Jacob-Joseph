# Jacob Joseph, portfolio

Static site: plain HTML, CSS and JavaScript modules. No framework, no build step, no requests to other servers.

| File | What |
|---|---|
| `index.html` | The page, with the English text |
| `assets/i18n/de.json` | German text, matched by `data-i18n` keys |
| `style.css` | All styles, circuit-board green, robot yellow, black and white. The palette is in the `:root` block at the top |
| `src/vision/` | Python: finds olives by colour and shape in a stereo pair and measures the distance |
| `src/arm/` | C++20: kinematics, motion limits, picking sequence and pulses for five servos |
| `src/arm/firmware/` | Arduino sketch that passes the pulses to a PCA9685 servo board |
| `src/pick.py` | The small program that runs both together |
| `assets/arm/` | The controller as WebAssembly, and the recorded result of the Python program |
| `assets/js/arm.js` | Draws the arm (canvas), the angles come from the C++ controller |
| `assets/js/main.js` | Language, motion switch, scroll scenes, project panels, films |
| `assets/portrait.webp` | Portrait with a transparent background. Replace this file to change the photo |

Run it locally: `python -m http.server 8080`, then open http://localhost:8080. `?lang=de` opens the page in German.

## The olive picker

```
pip install -r src/vision/requirements.txt
cmake -S src/arm -B src/arm/build
cmake --build src/arm/build --config Release
python src/pick.py
```

`pick.py` renders a stereo pair, finds the olives, sends their positions to the C++ program and prints what was picked.
With `--left`, `--right` and `--camera` it uses your own rectified pictures. With `--port COM3` it also sends the
servo pulses to an Arduino (needs `pyserial`).

* Tests: `ctest --test-dir src/arm/build -C Release` and `python -m pytest` in `src/vision`.
* Website files: `src/arm/build.ps1` builds the WebAssembly, `python src/pick.py --record assets/arm` writes the pictures and results.
* Limits: the pictures are simulated, and neither the servo output nor the Arduino sketch has run on a real robot yet.

This is a demo written for this site. It is inspired by my Bachelor thesis and is not the thesis code.

Font: DINish (SIL Open Font License).
