"""Every number the backend runs on, in one place. Each can be overridden with an environment variable of the same name."""
import os
from pathlib import Path


def _read_env_files() -> None:
    """On your own computer, settings may also go in backend/.env or backend/.env.local (as `NAME=value` lines; .env.local
    wins). A variable already set in the environment always wins over both. Not read on the server (Vercel sets its own),
    nor when COLDCHAIN_NO_ENV_FILE is set: the tests set it, so they never pick up your keys or your live database."""
    if os.getenv("VERCEL") or os.getenv("COLDCHAIN_NO_ENV_FILE"):
        return
    found: dict[str, str] = {}
    for name in (".env", ".env.local"):
        path = Path(__file__).resolve().parent.parent / name
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.removeprefix("export ").split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            elif " #" in value:  # a note after the value
                value = value.split(" #", 1)[0].rstrip()
            if key.strip() and value and value != "[SENSITIVE]":  # empty lines and Vercel's placeholders mean "not set"
                found[key.strip()] = value
    for key, value in found.items():
        os.environ.setdefault(key, value)


_read_env_files()

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
# Local database file when no DATABASE_URL is set. On Vercel only /tmp is writable (and it is temporary).
DB_PATH = Path(os.getenv("COLDCHAIN_DB", "/tmp/coldchain.db" if os.getenv("VERCEL") else DATA_DIR / "coldchain.db"))


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, default))


# ---- Where this is running, and who may use it
# On Vercel (or with ENV=production) a password is always required; without APP_PASSWORD the API refuses every request.
IS_PRODUCTION = bool(os.getenv("VERCEL")) or os.getenv("ENV", "").lower() == "production"
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
SESSION_HOURS = _float("SESSION_HOURS", 24 * 7)  # a driver's phone: a week, so it keeps working without signal
OFFICE_SESSION_HOURS = _float("OFFICE_SESSION_HOURS", 12)  # an office sign-in: one working day
# Admins are warned on every office screen when there were this many refused sign-ins in the last 24 hours.
REFUSED_SIGN_IN_ALERT = int(_float("REFUSED_SIGN_IN_ALERT", 5))
# Signs the sign-in cookie. Set a long random value in the server settings (e.g. `python -c "import secrets; print(secrets.token_hex(32))"`).
# Without it, a key is derived from APP_PASSWORD with a deliberately slow function, so a stolen cookie cannot be used to
# test password guesses quickly. Changing either signs everyone out.
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
# Error reports to Sentry (free tier), when set: the address Sentry gives for a project. Nothing personal is sent.
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
MIN_PASSWORD_LENGTH = 12
# The site's own account, signed in with APP_PASSWORD. Always an admin; it creates everyone else's account on the Users screen.
OWNER_USERNAME = "owner"
MAX_USERS = int(_float("MAX_USERS", 200))
# Every office change and sign-in is kept in the activity log this long (0: forever).
AUDIT_KEEP_DAYS = int(_float("AUDIT_KEEP_DAYS", 365))

# Requests allowed per address. (name: (how many, in how many seconds))
# A driver's code works once, within this many minutes of being made; so does a phone's request to sign in.
DRIVER_CODE_MINUTES = _float("DRIVER_CODE_MINUTES", 5)
MAX_SIGN_IN_REQUESTS = 3  # phones waiting at once to sign in as one truck

RATE_LIMITS = {
    # Password attempts from one address. There is deliberately no limit for everyone together: anyone could use it up
    # with wrong guesses and lock the owner out. A long password (12+ characters) is what stops guessing from many addresses.
    "login": (5, 15 * 60),
    "read": (240, 60),
    "write": (60, 60),
    "plan": (6, 60),  # planning the day again is the expensive request
    "sign-in-wait": (120, 15 * 60),  # a phone waiting for the office's answer asks every few seconds
}

# ---- Limits on what may be entered
MAX_TRUCK_CAPACITY = _float("MAX_TRUCK_CAPACITY", 5000)  # crates; a 40-foot refrigerated trailer holds about 1,500
MAX_QUANTITY = _float("MAX_QUANTITY", 100_000)
MIN_TEMP_C, MAX_TEMP_C = -90.0, 40.0
MIN_HALF_LIFE_HOURS, MAX_HALF_LIFE_HOURS = 1.0, 5 * 365 * 24.0
MAX_ITEMS_PER_ORDER = 20
# Orders sent together by an uploaded list. Small enough that looking up new addresses (one a second on the free map
# service) stays within one request's time on the server.
BULK_ORDERS = 10
MAX_ORDERS = int(_float("MAX_ORDERS", 300))  # per operating day
# Orders may be entered for a later day, up to this many days ahead. They wait, and are planned on their day.
MAX_DAYS_AHEAD = int(_float("MAX_DAYS_AHEAD", 30))
MAX_TRUCKS = int(_float("MAX_TRUCKS", 60))
MAX_PRODUCTS = int(_float("MAX_PRODUCTS", 500))
MAX_DOOR_SECONDS = 24 * 3600
# Finished days, with receivers' names and signatures, are kept this long and then deleted (personal data is not kept
# longer than needed). Set to 0 to keep them forever.
HISTORY_KEEP_DAYS = int(_float("HISTORY_KEEP_DAYS", 365))

# ---- Depot and the working day
DEPOT_NAME = os.getenv("DEPOT_NAME", "Peenya depot")
DEPOT_PLACE = os.getenv("DEPOT_PLACE", "Peenya")  # looked up in data/localities.json or on the map
CITY = os.getenv("CITY", "Bengaluru")
# The operating day runs from DAY_STARTS_AT to the same time the next morning, so a night shift (deliveries at 23:00 and
# 01:30) is one day: times after midnight count on from 24:00 (01:30 is 25:30). Nothing may be planned across this hour.
DAY_STARTS_AT = os.getenv("DAY_STARTS_AT", "04:00")
DAY_START_MINUTE = int(DAY_STARTS_AT[:2]) * 60 + int(DAY_STARTS_AT[3:5])
DISPATCH_TIME = os.getenv("DISPATCH_TIME", "06:00")
SERVICE_MINUTES = _float("SERVICE_MINUTES", 15)
TRANSFER_MINUTES = _float("TRANSFER_MINUTES", 30)  # moving cargo to a spare truck

# Normally the real time in India. Tests set a fixed time, e.g. FIXED_CLOCK=08:42.
FIXED_CLOCK = os.getenv("FIXED_CLOCK", "")

# ---- Costs (paper, Section III-B)
COST_PER_KM = _float("COST_PER_KM", 40)  # ₹ per km
COST_PER_LATE_MINUTE = _float("COST_PER_LATE_MINUTE", 20)  # ₹ per minute late
VALUE_PER_LOAD_UNIT = _float("VALUE_PER_LOAD_UNIT", 1500)  # ₹ of goods per crate-equivalent, prices the freshness lost

# How much truck space one unit takes, in crate-equivalents. Truck capacity is in crates.
LOAD_PER_UNIT = {"crates": 1.0, "boxes": 0.5, "kg": 0.05, "litres": 0.05, "packets": 0.02, "trays": 0.2, "pieces": 0.01, "vials": 0.005, "doses": 0.0005}

# ---- Freshness (paper, Section III-A)
EA_OVER_R = _float("EA_OVER_R", 8000)  # Arrhenius activation energy / gas constant, kelvin
ACCEPT_QUALITY = _float("ACCEPT_QUALITY", 0.70)  # below this a delivery is rejected
GOOD_QUALITY = _float("GOOD_QUALITY", 0.90)  # "Good" at or above this
OK_QUALITY = _float("OK_QUALITY", 0.80)  # "OK" at or above this, otherwise "Watch"
WARMING_TAU_HOURS = _float("WARMING_TAU_HOURS", 6)  # cargo warming after a cooling failure
# Doors open at a stop: the goods still on board warm towards the outside temperature (time constant DOOR_WARM_TAU_MINUTES),
# and once the doors close the cooling brings them back (DOOR_COOL_TAU_MINUTES). Plans assume DOOR_MINUTES of open doors
# at each stop; the driver's real door times replace that as the day goes on. Assumptions, not measured for these trucks.
DOOR_MINUTES = _float("DOOR_MINUTES", 5)
DOOR_WARM_TAU_MINUTES = _float("DOOR_WARM_TAU_MINUTES", 90)
DOOR_COOL_TAU_MINUTES = _float("DOOR_COOL_TAU_MINUTES", 20)
# What each kind of refrigerated truck can be set to (°C). Like a real reefer, a truck is set for the goods it carries on
# the trip: the middle of what every product on board accepts (planner.set_point). Goods only travel together when their
# storage ranges overlap, so there is always such a setting.
TRUCK_RANGE = {"chilled": (0.0, 8.0), "cool": (10.0, 15.0), "frozen": (-30.0, -15.0)}
SET_TEMP = {"chilled": 4.0, "cool": 12.5, "frozen": -18.0}  # the setting when nothing is on board
# A driver's reading above the warmest temperature the goods on board accept, plus this margin, raises a cooling problem
# for the dispatcher (doors opening and the display's accuracy). Medicines get no margin: above their range is an excursion.
ALARM_MARGIN_C = _float("ALARM_MARGIN_C", 1.0)
GPS_FRESH_MINUTES = _float("GPS_FRESH_MINUTES", 5)
# A driver loads, collects or delivers only where the phone shows them: within this many metres of the place, plus the
# phone's own GPS uncertainty (counted up to GPS_SLACK_M). Elsewhere the driver asks the office, which may allow it.
# Generous, because a shop's place on the map can be off by a street or two. 0 switches the check off.
ARRIVE_WITHIN_M = _float("ARRIVE_WITHIN_M", 500)
GPS_SLACK_M = _float("GPS_SLACK_M", 250)
GPS_VAGUE_M = _float("GPS_VAGUE_M", 1000)  # a position less exact than this counts as not known
MAX_PERMISSIONS_PER_DAY = int(_float("MAX_PERMISSIONS_PER_DAY", 100))  # per truck  # a phone position older than this is ignored; the estimate is shown
MAX_READINGS = 500  # temperature readings kept per truck per day

# ---- Risk (paper, Section VI-E): exposure score = planned hours on the road × the product's spoilage rate,
# i.e. the share of freshness it is expected to lose. A delivery at or above this is flagged as a risky trip.
RISK_LIMIT = _float("RISK_LIMIT", 0.02)

# ---- Solver
# Spreads work across trucks: ₹ per minute of the longest route, so one truck does not run late while another sits idle.
# Set to 0 for the paper's pure cost objective.
BALANCE_PER_MINUTE = _float("BALANCE_PER_MINUTE", 15)
PLAN_SECONDS = _float("PLAN_SECONDS", 5)
# The solver stops sooner when it has found no cheaper plan for this long (most days: about 2 seconds in all).
STALL_SECONDS = _float("STALL_SECONDS", 1)
# A driver's day (Motor Transport Workers Act, 1961): at most 8 hours of work (driving and unloading) and at most
# 12 hours from leaving the depot to coming back, waits included. Stops that do not fit are left out with the reason.
MAX_WORK_HOURS = _float("MAX_WORK_HOURS", 8)
MAX_SPREAD_HOURS = _float("MAX_SPREAD_HOURS", 12)
RESEQUENCE_SECONDS = _float("RESEQUENCE_SECONDS", 1)
EXPECTED_REPAIR_HOURS = _float("EXPECTED_REPAIR_HOURS", 4)
TRAFFIC_SLOWDOWN = _float("TRAFFIC_SLOWDOWN", 2.5)  # assumed slowdown after a reported traffic jam

# ---- Free online services (each falls back to an offline estimate when unreachable)
USE_ONLINE_SERVICES = os.getenv("USE_ONLINE_SERVICES", "1") == "1"
OSRM_URL = os.getenv("OSRM_URL", "https://router.project-osrm.org")
NOMINATIM_URL = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
WEATHER_URL = os.getenv("WEATHER_URL", "https://api.open-meteo.com/v1/forecast")
USER_AGENT = os.getenv("USER_AGENT", "coldchain-console/1.0 (student capstone project)")
# Optional live traffic from the Google Routes API. Set the key in the server settings only; it is never sent to the browser.
# Google bills per matrix element (origins x destinations) after 5,000 free a month, so the app stops itself below that.
GOOGLE_MAPS_SERVER_KEY = os.getenv("GOOGLE_MAPS_SERVER_KEY", "")
GOOGLE_MONTHLY_ELEMENTS = int(_float("GOOGLE_MONTHLY_ELEMENTS", 4500))
GOOGLE_MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
# Optional: Google Gemini suggests the properties of a product typed in for the first time (smell, ripening gas, ...).
# Set the key in the server settings only. Without it, the usual properties of the product's kind are suggested.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_MONTHLY_CALLS = int(_float("GEMINI_MONTHLY_CALLS", 1000))  # each new product is asked about once, then remembered
OUTBOUND_PER_MINUTE = int(_float("OUTBOUND_PER_MINUTE", 90))  # most requests this server sends to those services
OSRM_MAX_POINTS = int(_float("OSRM_MAX_POINTS", 100))  # most places the route service takes in one request (the public server's limit)
FALLBACK_SPEED_KMH = _float("FALLBACK_SPEED_KMH", 35)
FALLBACK_ROAD_FACTOR = _float("FALLBACK_ROAD_FACTOR", 1.35)

ROUTE_COLORS = ["#1A73E8", "#0F766E", "#C2410C", "#6D28D9", "#334155", "#B45309", "#0E7490", "#9D174D"]
# Only needed when the web app is served from a different address than the API. Normally both are on one site.
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
# The driver app's own site (e.g. https://coldchain-driver.vercel.app). It forwards /api here, so its pages may change data.
DRIVER_APP_URL = os.getenv("DRIVER_APP_URL", "").strip().rstrip("/")
