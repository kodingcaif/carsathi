"""Demo dealership knowledge base.

All car models and the dealership are fictional demo data. In production this is
loaded from the dealer's own price list / DMS into Firestore (see seed_firestore.py).
"""

DEALER = {
    "name": "Saathi Motors",
    "brand_models": ["Aurex", "Vela", "Tarang EV"],
    "showroom_hours": "9:30 AM to 7:30 PM, all days",
    "cities": ["Delhi", "Mumbai", "Chennai", "Bengaluru"],
}

PRICE_LIST_VALID_UNTIL = "2026-12-31"

# city -> model -> variant -> {ex_showroom, on_road} (INR)
_BASE = {
    "Aurex": {  # compact hatchback
        "LXi Petrol MT": 649000,
        "VXi Petrol MT": 729000,
        "ZXi Petrol AMT": 845000,
        "VXi CNG MT": 819000,
    },
    "Vela": {  # mid-size SUV
        "S Petrol MT": 1129000,
        "SX Petrol AT": 1449000,
        "SX(O) Diesel AT": 1789000,
    },
    "Tarang EV": {  # electric crossover
        "Plus 40 kWh": 1499000,
        "Max 55 kWh": 1849000,
    },
}

# on-road multiplier (RTO + insurance + TCS etc. differ by state) and EV road-tax waiver
_CITY_FACTOR = {"Delhi": 1.11, "Mumbai": 1.15, "Chennai": 1.16, "Bengaluru": 1.19}
_EV_FACTOR = {"Delhi": 1.04, "Mumbai": 1.05, "Chennai": 1.05, "Bengaluru": 1.06}


def _build_prices():
    prices = {}
    for city in DEALER["cities"]:
        prices[city] = {}
        for model, variants in _BASE.items():
            prices[city][model] = {}
            for variant, ex in variants.items():
                f = _EV_FACTOR[city] if model == "Tarang EV" else _CITY_FACTOR[city]
                # small city-level ex-showroom differences
                ex_city = ex + (0 if city in ("Delhi", "Mumbai") else 6000)
                prices[city][model][variant] = {
                    "ex_showroom": ex_city,
                    "on_road": int(round(ex_city * f, -3)),
                }
    return prices


PRICES = _build_prices()

COLOURS = {
    "Aurex": ["Pearl White", "Fire Red", "Metallic Silver", "Midnight Blue"],
    "Vela": ["Pearl White", "Titan Grey", "Deep Forest Green", "Phantom Black"],
    "Tarang EV": ["Glacier White", "Electric Teal", "Cosmic Black"],
}

# (city, model, variant) -> {colour: units}; missing colour = 0 units
STOCK = {
    ("Delhi", "Aurex", "VXi Petrol MT"): {"Pearl White": 4, "Fire Red": 2},
    ("Delhi", "Aurex", "ZXi Petrol AMT"): {"Metallic Silver": 1},
    ("Delhi", "Vela", "SX Petrol AT"): {"Titan Grey": 2, "Pearl White": 1},
    ("Delhi", "Tarang EV", "Plus 40 kWh"): {"Electric Teal": 1},
    ("Mumbai", "Aurex", "VXi CNG MT"): {"Pearl White": 3},
    ("Mumbai", "Vela", "SX(O) Diesel AT"): {"Phantom Black": 1},
    ("Mumbai", "Tarang EV", "Max 55 kWh"): {"Glacier White": 2, "Cosmic Black": 1},
    ("Chennai", "Aurex", "LXi Petrol MT"): {"Pearl White": 5, "Metallic Silver": 3},
    ("Chennai", "Aurex", "VXi Petrol MT"): {"Fire Red": 2},
    ("Chennai", "Vela", "S Petrol MT"): {"Pearl White": 2},
    ("Chennai", "Vela", "SX Petrol AT"): {"Deep Forest Green": 1},
    ("Chennai", "Tarang EV", "Plus 40 kWh"): {"Glacier White": 2},
    ("Bengaluru", "Vela", "SX Petrol AT"): {"Titan Grey": 3},
    ("Bengaluru", "Tarang EV", "Plus 40 kWh"): {"Electric Teal": 2, "Glacier White": 2},
    ("Bengaluru", "Tarang EV", "Max 55 kWh"): {"Cosmic Black": 1},
}

# waiting period in weeks when not in stock, by model/variant
WAITING_WEEKS = {
    ("Aurex", None): 3,
    ("Aurex", "VXi CNG MT"): 8,
    ("Vela", None): 6,
    ("Vela", "SX(O) Diesel AT"): 12,
    ("Tarang EV", None): 4,
}

TEST_DRIVE_SLOTS = ["10:00", "11:30", "13:00", "15:00", "16:30", "18:00"]

FAQS = [
    {"q": "showroom timings hours open", "a": "The showroom is open 9:30 AM to 7:30 PM, all seven days."},
    {"q": "warranty", "a": "Standard warranty is 3 years or 1,00,000 km, whichever is earlier. Extended warranty up to 5 years is available. Tarang EV battery warranty is 8 years or 1,60,000 km."},
    {"q": "mileage fuel efficiency average kmpl range", "a": "Aurex petrol: 22.4 km/l (ARAI). Aurex CNG: 30.6 km/kg. Vela petrol: 17.1 km/l, diesel: 20.6 km/l. Tarang EV range (MIDC): Plus 40 kWh 390 km, Max 55 kWh 510 km."},
    {"q": "charging charger home fast ev charge time", "a": "Tarang EV includes a 7.2 kW home wall-box with free installation. Home charging 0-100% takes about 6 hours (40 kWh) or 8.5 hours (55 kWh). DC fast charging 10-80% takes about 45 minutes."},
    {"q": "service interval maintenance cost servicing", "a": "Service is due every 10,000 km or 12 months. First three services are free (labour). Typical paid service: Aurex about Rs 4,500, Vela about Rs 7,000, Tarang EV about Rs 2,500."},
    {"q": "booking amount advance book car token", "a": "Booking amount is Rs 21,000 for Aurex and Rs 25,000 for Vela and Tarang EV, fully refundable if cancelled before invoicing."},
    {"q": "documents required kyc paperwork", "a": "You need an ID proof (Aadhaar/PAN), address proof, and two passport photos. For a loan, the bank will ask for income proof separately."},
    {"q": "safety airbags rating features adas", "a": "All models have 6 airbags, ESC and ISOFIX as standard. Vela SX(O) and Tarang EV Max have Level-2 ADAS."},
    {"q": "home test drive doorstep", "a": "Home test drives are available within city limits. Just ask to book a test drive and choose the home option."},
    {"q": "colours colors available shades", "a": "Aurex: Pearl White, Fire Red, Metallic Silver, Midnight Blue. Vela: Pearl White, Titan Grey, Deep Forest Green, Phantom Black. Tarang EV: Glacier White, Electric Teal, Cosmic Black."},
]

STAFF = {
    "sales": {"name": "Priya (Sales)", "phone": "+91-90000-00001"},
    "finance": {"name": "Arjun (Finance desk)", "phone": "+91-90000-00002"},
    "service": {"name": "Meena (Customer care)", "phone": "+91-90000-00003"},
}
