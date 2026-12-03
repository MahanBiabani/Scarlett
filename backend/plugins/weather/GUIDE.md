# Weather plugin

Tools: `get_weather`, `get_weather_forecast`.

## Setup

- `OPENWEATHER_API_KEY` must be set in `backend/.env` (Settings -> Full Settings -> .env).
- `WEATHER_CITY` is optional: the default city used when the user doesn't name one.
- If the key is missing the tool returns a short setup message - repeat that to the user plainly,
  don't pretend you checked the weather.

## Usage

- Always pass a `city` unless the user's city is the configured default; the model has no built-in
  location knowledge. Town names are ambiguous, so include the country for small towns
  (`"Tehran,IR"`, `"Springfield,US"`).
- `units` is `"metric"` (Celsius, default) or `"imperial"` (Fahrenheit). Match the user's own units
  when they've stated a preference; otherwise metric.
- `get_weather_forecast` returns **daily** summaries (min/max, rain chance) for up to 5 days, not
  hour-by-hour data. For "will it rain this afternoon?" give the day's rain chance and say it's daily.
- Results are already written as spoken-style sentences. Summarise rather than reading every number
  aloud, and mention the feels-like temperature when it differs a lot from the actual one.
