#!/usr/bin/env python3
from next_supermarket import pipeline


def main():
    origin, supermarkets = pipeline()
    print(f"Origen: {origin.to_text()} ({origin.lat}, {origin.lon}) [{origin.source}]")
    print(f"{len(supermarkets)} supermercados encontrados:")
    for s in supermarkets[:5]:
        print(f"  {s.name} ({s.lat:.6f}, {s.lon:.6f}) {s.address}")


if __name__ == "__main__":
    main()
