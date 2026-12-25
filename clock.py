"""Digital clock with local weather, a world clock and light/dark themes."""

import json
import queue
import threading
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox
from zoneinfo import ZoneInfo, available_timezones

import requests

SETTINGS_PATH = Path.home() / ".digital_clock.json"
DEFAULT_CITIES = ["America/New_York", "Europe/London", "Asia/Tokyo"]
MAX_CITIES = 6
SPLASH_MS = 1500
WEATHER_REFRESH_MS = 600_000  # 10 minutes
FONT = "Helvetica"

THEMES = {
    "dark": {
        "bg": "#2b2d42",
        "panel": "#3a3b58",
        "text": "#edf2f4",
        "muted": "#a9b4c6",
        "time": "#ff5c70",
        "weather": "#ffadad",
        "button": "#50527a",
    },
    "light": {
        "bg": "#e4e8ee",
        "panel": "#ffffff",
        "text": "#2b2d42",
        "muted": "#5c677d",
        "time": "#c1121f",
        "weather": "#a4343a",
        "button": "#d5dbe5",
    },
}


# --- Settings ---------------------------------------------------------------

def load_settings(path=SETTINGS_PATH):
    """Read saved settings, using the default for anything missing or invalid."""
    settings = {"use_24h": True, "theme": "dark", "cities": list(DEFAULT_CITIES)}
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if not isinstance(saved, dict):
        return settings

    if isinstance(saved.get("use_24h"), bool):
        settings["use_24h"] = saved["use_24h"]
    if saved.get("theme") in list(THEMES):
        settings["theme"] = saved["theme"]
    if isinstance(saved.get("cities"), list):
        known = available_timezones()
        names = [c for c in saved["cities"] if isinstance(c, str) and c in known]
        settings["cities"] = list(dict.fromkeys(names))[:MAX_CITIES]
    return settings


def save_settings(settings, path=SETTINGS_PATH):
    """Save settings. Returns False if the file could not be written."""
    try:
        Path(path).write_text(json.dumps(settings, indent=2), encoding="utf-8")
        return True
    except OSError:
        return False


# --- Formatting -------------------------------------------------------------

def format_time(moment, use_24h):
    return moment.strftime("%H:%M:%S" if use_24h else "%I:%M:%S %p")


def city_name(zone):
    """'America/New_York' -> 'New York'"""
    return zone.split("/")[-1].replace("_", " ")


# --- Network (called from a worker thread, never the UI thread) --------------

def get_location():
    """Return (city, latitude, longitude) from the IP address, or None."""
    try:
        response = requests.get("https://ipinfo.io/json", timeout=5)
        response.raise_for_status()
        data = response.json()
        lat, lon = (float(part) for part in data["loc"].split(","))
        return data.get("city") or "your area", lat, lon
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return None


def fetch_temperature(lat, lon):
    """Return the current temperature in °C from Open-Meteo, or None."""
    try:
        response = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": lat, "longitude": lon, "current": "temperature_2m"},
            timeout=6,
        )
        response.raise_for_status()
        return float(response.json()["current"]["temperature_2m"])
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


# --- User interface ---------------------------------------------------------

class ClockApp:
    def __init__(self, root, settings_path=SETTINGS_PATH):
        self.root = root
        self.settings_path = settings_path
        self.settings = load_settings(settings_path)
        self.location = None
        self.weather_results = queue.Queue()
        self.styled = {}  # widget -> {tk option: theme colour name}
        self.city_rows = []  # (zone, time label, day label)
        self.picker = None

        root.withdraw()
        self.build_main_ui()
        self.apply_theme()
        self.show_splash()
        self.tick()
        self.refresh_weather()

    # Theming

    def style(self, widget, **colours):
        self.styled[widget] = colours
        return widget

    def label(self, parent, size, colour="text", bg="panel", bold=False, **options):
        font = (FONT, size, "bold") if bold else (FONT, size)
        return self.style(tk.Label(parent, font=font, **options), fg=colour, bg=bg)

    def button(self, parent, text, command):
        widget = tk.Button(
            parent, text=text, command=command, font=(FONT, 11), relief="flat", padx=10
        )
        return self.style(
            widget, fg="text", bg="button", activeforeground="text", activebackground="panel"
        )

    def apply_theme(self):
        palette = THEMES[self.settings["theme"]]
        self.styled = {w: c for w, c in self.styled.items() if w.winfo_exists()}
        for widget, colours in self.styled.items():
            widget.configure(**{option: palette[name] for option, name in colours.items()})

    # Windows

    def show_splash(self):
        self.splash = tk.Toplevel(self.root)
        self.splash.title("Welcome")
        self.splash.geometry("600x300")
        self.style(self.splash, bg="bg")
        self.label(
            self.splash, 26, bg="bg", bold=True, text="Hello, Welcome to Digital Clock!"
        ).pack(expand=True)
        self.apply_theme()
        self.splash.protocol("WM_DELETE_WINDOW", self.close_splash)
        self.splash_timer = self.root.after(SPLASH_MS, self.close_splash)

    def close_splash(self):
        self.root.after_cancel(self.splash_timer)
        self.splash.destroy()
        self.root.deiconify()

    def build_main_ui(self):
        self.root.title("Digital Clock")
        self.root.resizable(False, False)
        self.root.minsize(500, 0)
        self.style(self.root, bg="bg")

        toolbar = self.style(tk.Frame(self.root), bg="bg")
        toolbar.pack(fill="x", padx=20, pady=(15, 0))
        self.theme_button = self.button(toolbar, "", self.toggle_theme)
        self.theme_button.pack(side="right")
        self.format_button = self.button(toolbar, "", self.toggle_format)
        self.format_button.pack(side="right", padx=8)

        panel = self.style(tk.Frame(self.root, padx=20, pady=15), bg="panel")
        panel.pack(fill="both", expand=True, padx=20, pady=15)
        self.time_label = self.label(panel, 48, "time", bold=True)
        self.time_label.pack()
        self.date_label = self.label(panel, 18)
        self.date_label.pack(pady=(5, 0))
        self.temp_label = self.label(panel, 16, "weather", text="Temperature: Loading…")
        self.temp_label.pack(pady=(8, 0))

        world = self.style(tk.Frame(self.root, padx=20, pady=12), bg="panel")
        world.pack(fill="x", padx=20)
        header = self.style(tk.Frame(world), bg="panel")
        header.pack(fill="x", pady=(0, 6))
        self.label(header, 14, "muted", bold=True, text="World Clock").pack(side="left")
        self.add_button = self.button(header, "+ Add city", self.open_city_picker)
        self.add_button.pack(side="right")
        self.rows_frame = self.style(tk.Frame(world), bg="panel")
        self.rows_frame.pack(fill="x")
        self.rows_frame.columnconfigure(0, weight=1)

        self.label(
            self.root, 11, "muted", bg="bg", text="Designed by Hardikgowda"
        ).pack(pady=10)

        self.update_button_text()
        self.build_city_rows()

    def build_city_rows(self):
        for child in self.rows_frame.winfo_children():
            child.destroy()
        self.city_rows = []
        cities = self.settings["cities"]
        if not cities:
            self.label(self.rows_frame, 12, "muted", text="No cities added").grid(row=0, column=0)
        for row, zone in enumerate(cities):
            self.label(self.rows_frame, 14, text=city_name(zone)).grid(
                row=row, column=0, sticky="w", pady=3
            )
            day = self.label(self.rows_frame, 12, "muted")
            day.grid(row=row, column=1, padx=10)
            time = self.label(self.rows_frame, 14, bold=True)
            time.grid(row=row, column=2, padx=10)
            self.button(
                self.rows_frame, "✕", lambda zone=zone: self.remove_city(zone)
            ).grid(row=row, column=3)
            self.city_rows.append((zone, time, day))
        self.add_button.configure(state="disabled" if len(cities) >= MAX_CITIES else "normal")
        self.apply_theme()
        self.update_times()

    def open_city_picker(self):
        if self.picker is not None and self.picker.winfo_exists():
            self.picker.lift()
            return
        self.picker = picker = self.style(tk.Toplevel(self.root, padx=15, pady=15), bg="bg")
        picker.title("Add city")
        picker.transient(self.root)
        self.label(picker, 12, bg="bg", text="Search for a city or region:").pack(anchor="w")

        search = tk.StringVar()
        entry = tk.Entry(picker, textvariable=search, font=(FONT, 12), width=36)
        self.style(entry, fg="text", bg="panel", insertbackground="text").pack(fill="x", pady=6)

        list_frame = tk.Frame(picker)
        list_frame.pack(fill="both", expand=True)
        scrollbar = tk.Scrollbar(list_frame)
        scrollbar.pack(side="right", fill="y")
        listbox = tk.Listbox(
            list_frame, font=(FONT, 12), height=12, yscrollcommand=scrollbar.set
        )
        self.style(listbox, fg="text", bg="panel").pack(side="left", fill="both", expand=True)
        scrollbar.configure(command=listbox.yview)

        zones = sorted(available_timezones())

        def show_matches(*_):
            wanted = search.get().strip().lower().replace(" ", "_")
            listbox.delete(0, "end")
            for zone in zones:
                if wanted in zone.lower() and zone not in self.settings["cities"]:
                    listbox.insert("end", zone)
            if listbox.size():
                listbox.selection_set(0)

        def add_selected(_event=None):
            selection = listbox.curselection()
            if selection:
                zone = listbox.get(selection[0])
                picker.destroy()
                self.add_city(zone)

        search.trace_add("write", show_matches)
        entry.bind("<Return>", add_selected)
        listbox.bind("<Return>", add_selected)
        listbox.bind("<Double-Button-1>", add_selected)
        self.button(picker, "Add", add_selected).pack(pady=(10, 0))
        show_matches()
        self.apply_theme()
        entry.focus_set()

    # Actions

    def save(self):
        if not save_settings(self.settings, self.settings_path):
            messagebox.showwarning(
                "Digital Clock", f"Could not save settings to {self.settings_path}"
            )

    def update_button_text(self):
        # Each button names what clicking it switches to.
        self.format_button.configure(text="12-hour" if self.settings["use_24h"] else "24-hour")
        self.theme_button.configure(text="Light" if self.settings["theme"] == "dark" else "Dark")

    def toggle_format(self):
        self.settings["use_24h"] = not self.settings["use_24h"]
        self.update_button_text()
        self.update_times()
        self.save()

    def toggle_theme(self):
        self.settings["theme"] = "light" if self.settings["theme"] == "dark" else "dark"
        self.update_button_text()
        self.apply_theme()
        self.save()

    def add_city(self, zone):
        cities = self.settings["cities"]
        if zone in cities or len(cities) >= MAX_CITIES:
            return
        cities.append(zone)
        self.build_city_rows()
        self.save()

    def remove_city(self, zone):
        self.settings["cities"].remove(zone)
        self.build_city_rows()
        self.save()

    # Periodic updates

    def update_times(self):
        use_24h = self.settings["use_24h"]
        now = datetime.now()
        self.time_label.configure(text=format_time(now, use_24h))
        self.date_label.configure(text=now.strftime("%A, %d %B %Y"))
        utc_now = datetime.now(timezone.utc)
        for zone, time_label, day_label in self.city_rows:
            local = utc_now.astimezone(ZoneInfo(zone))
            time_label.configure(text=format_time(local, use_24h))
            day_label.configure(text=local.strftime("%a"))

    def tick(self):
        self.update_times()
        # Aim just past the next second boundary so ticks never drift.
        self.root.after(1005 - datetime.now().microsecond // 1000, self.tick)

    def refresh_weather(self):
        threading.Thread(target=self.load_weather, args=(self.location,), daemon=True).start()
        self.root.after(200, self.check_weather)
        self.root.after(WEATHER_REFRESH_MS, self.refresh_weather)

    def load_weather(self, location):
        """Worker thread: must not touch any widget."""
        location = location or get_location()
        temperature = fetch_temperature(*location[1:]) if location else None
        self.weather_results.put((location, temperature))

    def check_weather(self):
        try:
            self.location, temperature = self.weather_results.get_nowait()
        except queue.Empty:
            self.root.after(200, self.check_weather)
            return
        place = f"Temperature in {self.location[0]}" if self.location else "Temperature"
        value = "unavailable" if temperature is None else f"{temperature:.1f}°C"
        self.temp_label.configure(text=f"{place}: {value}")


def main():
    root = tk.Tk()
    ClockApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
