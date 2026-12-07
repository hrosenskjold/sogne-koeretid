# Køretid fra danske sogne til 33 byer

Interaktivt kort: https://hrosenskjold.github.io/sogne-koeretid/

- `køretid.py` henter sognegrænser (DAGI, Datafordeleren), indbyggertal (Danmarks Statistik, SOGN1) og beregner køretid i bil fra hvert sogns midtpunkt til 33 byer.
- `output/sogne_koeretid_shp.zip` er shapefilen (EPSG:25832) med indbyggertal og én køretidskolonne pr. by (minutter).
- `output/sogne_koeretid.csv` er samme tabel uden geometri, `output/byer.csv` viser byernes koordinater.
- `docs/` er kortsiden.

Køretiderne er beregnet med OSRM på vejnettet fra OpenStreetMap (© OpenStreetMap-bidragydere), uden trængsel og inklusive færger. Sættes `GOOGLE_MAPS_API_KEY`, bruger scriptet i stedet Google Distance Matrix (ikke afprøvet).
