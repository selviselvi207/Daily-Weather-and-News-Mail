
"""Daily mail: weather for one coordinate, plus top 2 India and top 2 world news."""

import html
import os
import re
import smtplib
import ssl
import time
import xml.etree.ElementTree as ET

from datetime import datetime, timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

load_dotenv()

# ---------------- CONFIGURATION ----------------

PLACE_NAME = "Coimbatore (city centre)"
LATITUDE = 11.0168
LONGITUDE = 76.9558

TIMEZONE = "Asia/Kolkata"
TZ = ZoneInfo(TIMEZONE)

GOOGLE = "https://news.google.com/rss/headlines/section/topic/{}?hl=en-IN&gl=IN&ceid=IN:en"

FEEDS = {
    "Top India news": [
        GOOGLE.format("NATION"),
        "https://www.thehindu.com/news/national/feeder/default.rss"
    ],
    "Top international news": [
        GOOGLE.format("WORLD"),
        "https://feeds.bbci.co.uk/news/world/rss.xml"
    ],
}

WMO = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime fog",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    56: "Freezing drizzle",
    57: "Freezing drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Freezing rain",
    71: "Light snow",
    73: "Snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Light showers",
    81: "Showers",
    82: "Violent showers",
    85: "Snow showers",
    86: "Snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Thunderstorm with heavy hail"
}


# ---------------- REQUEST FUNCTION ----------------

def get(url, **params):
    for attempt in range(1, 4):
        try:
            response = requests.get(
                url,
                params=params or None,
                timeout=20,
                headers={"User-Agent": "Mozilla/5.0 weather-mail"}
            )
            response.raise_for_status()
            return response

        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(5 * attempt)


# ---------------- WEATHER FUNCTION ----------------

def fetch_weather():

    data = get(
        "https://api.open-meteo.com/v1/forecast",
        latitude=LATITUDE,
        longitude=LONGITUDE,
        timezone=TIMEZONE,
        forecast_days=1,
        current=(
            "temperature_2m,apparent_temperature,relative_humidity_2m,"
            "precipitation,weather_code,wind_speed_10m"
        ),
        daily=(
            "temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max,uv_index_max,sunrise,sunset"
        )
    ).json()

    now = data["current"]
    day = data["daily"]

    return [
        ("Condition", WMO.get(now["weather_code"], "Unknown")),
        (
            "Temperature",
            f"{now['temperature_2m']} °C "
            f"(feels like {now['apparent_temperature']} °C)"
        ),
        (
            "Today low / high",
            f"{day['temperature_2m_min'][0]} / "
            f"{day['temperature_2m_max'][0]} °C"
        ),
        ("Humidity", f"{now['relative_humidity_2m']} %"),
        ("Precipitation now", f"{now['precipitation']} mm"),
        (
            "Rain chance today",
            f"{day['precipitation_probability_max'][0]} %"
        ),
        ("Wind speed", f"{now['wind_speed_10m']} km/h"),
        ("Maximum UV index", str(day["uv_index_max"][0])),
        (
            "Sunrise / sunset",
            f"{day['sunrise'][0][-5:]} / {day['sunset'][0][-5:]}"
        )
    ]


# ---------------- NEWS FUNCTION ----------------

def fetch_news(urls, count=2):

    for url in urls:
        try:
            items = []

            root = ET.fromstring(get(url).content)

            for item in root.iter("item"):

                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                source = (item.findtext("source") or "").strip()

                description = item.findtext("description") or ""

                # Clean HTML and summary
                summary = html.unescape(description)
                summary = re.sub(r"<[^>]+>", "", summary)
                summary = " ".join(summary.split())

                if source:
                    title = title.removesuffix(f" - {source}")
                else:
                    source = "The Hindu" if "thehindu" in url else "BBC News"

                if not summary:
                    summary = "Summary is not available from this source."

                if title and link.startswith("http"):
                    items.append((title, link, source, summary))

                if len(items) == count:
                    return items

        except (requests.RequestException, ET.ParseError) as error:
            print(f"News source failed: {error}")

    return []


# ---------------- HTML TABLE FUNCTION ----------------

def table(title, rows):

    cell = (
        "border:1px solid #d6dae0;"
        "padding:9px 11px;"
        "vertical-align:top;"
    )

    body = "".join(
        "<tr>" +
        "".join(
            f'<td style="{cell}">{value}</td>'
            for value in row
        ) +
        "</tr>"
        for row in rows
    )

    return (
        f'<h3 style="font-size:15px;color:#3d4a5c;'
        f'margin:22px 0 8px;">{title}</h3>'
        f'<table width="100%" cellspacing="0" '
        f'style="border-collapse:collapse;font-size:13px;">'
        f'{body}</table>'
    )


# ---------------- BUILD EMAIL FUNCTION ----------------

def build_mail(weather, news):

    esc = html.escape
    today = datetime.now(TZ)

    page = (
        '<html><body style="font-family:Arial,sans-serif;color:#333333;">'
        '<div style="max-width:640px;margin:auto;">'
        '<h2 style="font-size:19px;color:#3d4a5c;">'
        'Daily weather and news</h2>'
        f'<p style="font-size:13px;">'
        f'{today:%A, %d %B %Y, %H:%M} | {esc(PLACE_NAME)}</p>'
        + table(
            "Weather",
            [(esc(k), esc(v)) for k, v in weather]
        )
    )

    text = [
        f"Daily weather and news, {today:%d %B %Y}",
        PLACE_NAME,
        ""
    ]

    text += [f"{k}: {v}" for k, v in weather]

    # IMPORTANT: This loop must remain inside build_mail()

    for section, items in news.items():

        rows = []

        text += ["", section]

        for title, link, source, summary in items:

            news_html = (
                f'<b><a style="color:#3d4a5c;" '
                f'href="{esc(link)}">{esc(title)}</a></b><br>'
                f'<small>Source: {esc(source)}</small><br>'
                f'<p><b>Summary:</b> {esc(summary)}</p>'
            )

            rows.append((news_html,))

            text += [
                f"News: {title}",
                f"Source: {source}",
                f"Summary: {summary}",
                f"Link: {link}",
                ""
            ]

        page += table(
            section,
            rows or [("News is unavailable right now.",)]
        )

    page += (
        '<p style="font-size:11px;color:#6b7280;">'
        'Weather data by Open-Meteo.com</p>'
        '</div></body></html>'
    )

    message = EmailMessage()

    message["Subject"] = f"Weather and news | {today:%d %b %Y}"

    message.set_content("\n".join(text))

    message.add_alternative(page, subtype="html")

    return message


# ---------------- SCHEDULE FUNCTION ----------------

def wait_for_send_time():

    value = os.getenv("SEND_AT", "")

    if not value:
        return

    hour, minute = map(int, value.split(":"))

    target = datetime.now(TZ).replace(
        hour=hour,
        minute=minute,
        second=0,
        microsecond=0
    )

    if target - datetime.now(TZ) > timedelta(hours=1):
        return

    while (left := (target - datetime.now(TZ)).total_seconds()) > 0:
        time.sleep(min(left, 30))


# ---------------- MAIN FUNCTION ----------------

def main():

    sender = os.getenv("GMAIL_ADDRESS")
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    receiver = os.getenv("MAIL_TO")

    if not sender or not password or not receiver:
        print("Error: Gmail details missing. Check your .env file.")
        return

    try:

        print("Fetching weather...")
        weather = fetch_weather()

        print("Fetching news...")
        news = {
            section: fetch_news(urls)
            for section, urls in FEEDS.items()
        }

        wait_for_send_time()

        print("Building email...")
        message = build_mail(weather, news)

        message["From"] = sender
        message["To"] = receiver

        print("Sending email...")

        with smtplib.SMTP_SSL(
            "smtp.gmail.com",
            465,
            timeout=30,
            context=ssl.create_default_context()
        ) as server:

            server.login(sender, password)
            server.send_message(message)

        print("Mail sent successfully!")

    except Exception as error:
        print(f"Error: {error}")


# ---------------- RUN PROGRAM ----------------

if __name__ == "__main__":
    main()
