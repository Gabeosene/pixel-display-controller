# Pixel Display Controller

A simple desktop app for controlling **iPixel Color** LED matrix displays over Bluetooth, so you don't need the command line.
It is built on the [pypixelcolor](https://github.com/lucagoc/pypixelcolor) library.

## What it can do

- **Text:** send messages with colours, backgrounds, animations (scroll, blink, fade…), speed and rainbow effects. Emoji and inline colours (`[#ff0000]red[/] normal`) work.
- **Image:** send photos and animated GIFs, with a preview and fit or crop resizing.
- **Draw:** paint pixel art with the mouse and send it to the display, or save it as a PNG.
- **Clock:** choose a clock style, 12- or 24-hour time and whether to show the date, and sync the time from your PC.
- **Settings:** brightness, power on/off and rotation.
- **Slots:** save content to slots 1–10, then show or delete it later.
- **Extras:** scoreboard and stopwatch.

## Requirements

- Python 3.9 or newer, with Tkinter (included in the standard Windows and macOS installers)
- A computer with Bluetooth Low Energy
- An iPixel Color display

## Setup

```bash
git clone https://github.com/Gabeosene/pixel-display-controller.git
cd pixel-display-controller
python -m venv .venv
```

Activate the environment:

- Windows (PowerShell): `.\.venv\Scripts\Activate.ps1`
- macOS / Linux: `source .venv/bin/activate`

Then install the dependencies:

```bash
pip install -r requirements.txt
```

## Run

```bash
python pixel_app.py
```

On Windows, after setup you can double-click **`Start Pixel App.bat`** instead. It opens the app without a console window.

## How to use

1. Turn the display on and close the official iPixel phone app, because the display accepts only one connection at a time.
2. Click **Scan**, pick your display from the list and click **Connect**.
3. Use the tabs to send text, images or drawings, or to change settings. The **Activity** box at the bottom shows progress and any errors.

## Notes

- The factory reset command (`clear`) is left out on purpose, because it erases everything stored on the device, including its settings.
- This project is not affiliated with or endorsed by the manufacturer of iPixel devices or the official "iPixel Color" app.
