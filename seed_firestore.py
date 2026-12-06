"""Load the demo price list, stock and FAQs into Firestore (optional). Usage: python3 seed_firestore.py"""
from google.cloud import firestore

from app import data

db = firestore.Client()
for city, models in data.PRICES.items():
    for model, variants in models.items():
        for variant, p in variants.items():
            db.collection("price_list").document(f"{city}|{model}|{variant}").set(
                {"city": city, "model": model, "variant": variant, **p, "valid_until": data.PRICE_LIST_VALID_UNTIL})
for (city, model, variant), colours in data.STOCK.items():
    db.collection("stock").document(f"{city}|{model}|{variant}").set(
        {"city": city, "model": model, "variant": variant, "colours": colours})
for i, f in enumerate(data.FAQS):
    db.collection("faqs").document(str(i)).set(f)
print("Seeded Firestore.")
