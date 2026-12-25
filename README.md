# Digital Clock

A desktop clock built with Python and Tkinter.

## Features

- Current time and date, in 12-hour or 24-hour format
- Dark and light themes
- World clock with up to 6 cities
- Current temperature for your location, refreshed every 10 minutes

Your format, theme and cities are saved in `.digital_clock.json` in your home folder.

## Run

Requires Python 3.9 or newer.

```
pip install -r requirements.txt
python clock.py
```

## Tests

```
pip install pytest
python -m pytest
```

## Data sources

No API key is needed. Your approximate location comes from your IP address via
[ipinfo.io](https://ipinfo.io), and the temperature from
[Open-Meteo](https://open-meteo.com). The clock still works offline, without the temperature.
