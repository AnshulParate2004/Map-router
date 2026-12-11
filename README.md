# Route fuel planner

API for a US driving route, the cheapest places to refuel along it, and the fuel bill.

```
analysis/   price file and the notebook that profiles it
backend/    Django API and the map page
```

The truck holds 50 gallons and gets 10 miles per gallon, so it can travel 500 miles between fill-ups. Fuel prices come from the truck-stop file in `analysis/data`. That file has no coordinates, so each stop is placed at its city or town center (`backend/data/us_cities.csv`) and saved in `backend/data/stations.json`. A request does not look up thousands of addresses.

## Run the API

```powershell
cd D:\Projects_Main\Map-router\backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python manage.py runserver
```

Open http://127.0.0.1:8000/ or POST `http://127.0.0.1:8000/api/route/` with:

```json
{"start": "Chicago, IL", "finish": "Denver, CO"}
```

`backend/postman/Map-Router.postman_collection.json` imports into Postman. The JSON response includes `map_path`, which opens the same trip on the map.

A cold request geocodes the two places (Photon, then Nominatim if needed) and asks OSRM for one driving route. The same trip is cached after that, so repeating it does not call those services again.

If `backend/data/stations.json` is missing, rebuild it from the price file and the city list:

```powershell
cd D:\Projects_Main\Map-router\backend
python scripts\geocode_stations.py
```

## Notebook

```powershell
cd D:\Projects_Main\Map-router\analysis
pip install -r requirements.txt
```

Open `analysis/fuel_price_analysis.ipynb`. It loads the CSV, shows the price distribution, compares states, and explains why duplicate rows keep the lowest price.

## How a stop is chosen

The tank starts empty. The first purchase is the cheapest station near the start, so that fuel is part of the bill. Every later station has to sit within a few miles of the OSRM route (8 miles, widened to 15 or 30 only if the tank cannot bridge a gap).

At each stop the plan either buys just enough to reach a cheaper station still inside the 500-mile range, fills the tank when the stations ahead cost as much or more, or buys just enough to finish. A station counts as cheaper only when it saves more than 3 cents a gallon, and stops within 15 miles of each other collapse to the cheapest price. Gallons left at the destination are not refunded. Where the file lists the same address more than once, the lowest price is kept.

The price file has almost no California stations (they are clustered on the Mexican border), so a route through California can fail even though the optimizer is working.
