"""Every number the backend runs on, in one place. Each can be overridden with an environment variable of the same name."""
import os
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
# Local database file when no DATABASE_URL is set. On Vercel only /tmp is writable (and it is temporary).
DB_PATH = Path(os.getenv("COLDCHAIN_DB", "/tmp/coldchain.db" if os.getenv("VERCEL") else DATA_DIR / "coldchain.db"))


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, default))


# ---- Depot and the working day
DEPOT_NAME = os.getenv("DEPOT_NAME", "Peenya depot")
DEPOT_PLACE = os.getenv("DEPOT_PLACE", "Peenya")  # looked up in data/localities.json or on the map
CITY = os.getenv("CITY", "Bengaluru")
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
ACCEPT_QUALITY = _float("ACCEPT_QUALITY", 0.70)  # below this a delivery is rejected; shelf life = time to reach it
GOOD_QUALITY = _float("GOOD_QUALITY", 0.90)  # "Good" at or above this
OK_QUALITY = _float("OK_QUALITY", 0.80)  # "OK" at or above this, otherwise "Watch"
WARMING_TAU_HOURS = _float("WARMING_TAU_HOURS", 6)  # cargo warming after a cooling failure
SET_TEMP = {"chilled": 3.0, "cool": 13.0, "frozen": -18.0}

# ---- Solver
# Spreads work across trucks: ₹ per minute of the longest route, so one truck does not run late while another sits idle.
# Set to 0 for the paper's pure cost objective.
BALANCE_PER_MINUTE = _float("BALANCE_PER_MINUTE", 15)
PLAN_SECONDS = _float("PLAN_SECONDS", 5)
RESEQUENCE_SECONDS = _float("RESEQUENCE_SECONDS", 1)
EXPECTED_REPAIR_HOURS = _float("EXPECTED_REPAIR_HOURS", 4)
TRAFFIC_SLOWDOWN = _float("TRAFFIC_SLOWDOWN", 2.5)  # assumed slowdown after a reported traffic jam

# ---- Free online services (each falls back to an offline estimate when unreachable)
USE_ONLINE_SERVICES = os.getenv("USE_ONLINE_SERVICES", "1") == "1"
OSRM_URL = os.getenv("OSRM_URL", "https://router.project-osrm.org")
NOMINATIM_URL = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
WEATHER_URL = os.getenv("WEATHER_URL", "https://api.open-meteo.com/v1/forecast")
USER_AGENT = os.getenv("USER_AGENT", "coldchain-console/1.0 (student capstone project)")
FALLBACK_SPEED_KMH = _float("FALLBACK_SPEED_KMH", 35)
FALLBACK_ROAD_FACTOR = _float("FALLBACK_ROAD_FACTOR", 1.35)

ROUTE_COLORS = ["#1A73E8", "#0F766E", "#C2410C", "#6D28D9", "#334155", "#B45309", "#0E7490", "#9D174D"]
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:4173").split(",")  # not needed when served from the same site
