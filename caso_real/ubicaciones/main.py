#!/usr/bin/env python3
import json
import sys

from next_supermarket import pipeline
from search_ingredient import load_apis, search_ingredient


def main():
    origin, supermarkets = pipeline()
    print(f"Origen: {origin.to_text()} ({origin.lat}, {origin.lon}) [{origin.source}]")
    print(f"{len(supermarkets)} supermercados encontrados:")
    for s in supermarkets[:5]:
        print(f"  {s.name} ({s.lat:.6f}, {s.lon:.6f}) {s.address}")

    ingredient = sys.argv[1] if len(sys.argv) > 1 else "leche"
    print(f"\nBuscando '{ingredient}' en los supermercados...")
    result = search_ingredient(ingredient, load_apis())
    skipped = [r["supermercado"] for r in result["resultados"] if r["status"] != "ok"]
    result["resultados"] = [r for r in result["resultados"] if r["status"] == "ok"]
    if skipped:
        print(f"Omitidas (bloqueadas o con error): {', '.join(skipped)}")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
