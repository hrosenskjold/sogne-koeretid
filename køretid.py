"""
Køretid fra alle danske sogne til 33 byer.

Trin:
  1. Sognegrænser (DAGI, Datafordeleren)            -> data/raw/sogne_*.gml
  2. Indbyggertal pr. sogn (Danmarks Statistik SOGN1) -> data/raw/befolkning.json
  3. Geokodning af de 33 byer (OpenStreetMap Nominatim)-> data/raw/byer.json
  4. Køretid sogn-centroide -> by                     -> data/raw/koeretid_<kilde>.json
        kilde = "google", hvis miljøvariablen GOOGLE_MAPS_API_KEY er sat
                (Distance Matrix API, ca. 69.000 elementer - koster penge)
        kilde = "osrm" ellers (OpenStreetMap-vejnet, gratis)
  5. Shapefil med alle kolonner                       -> output/sogne_koeretid.shp
  6. Forenklet datasæt til webkortet                  -> docs/sogne.json

Alle mellemresultater caches i data/raw, så scriptet kan køres igen uden at hente alt på ny.
Kør:  python køretid.py
"""
import json
import os
import sys
import time
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests
import shapely

ROD = Path(__file__).resolve().parent
RAW = ROD / "data" / "raw"
OUT = ROD / "output"
WEB = ROD / "docs"  # GitHub Pages serverer denne mappe
for p in (RAW, OUT, WEB):
    p.mkdir(parents=True, exist_ok=True)

UA = {"User-Agent": "sogne-koeretid-script/1.0"}

# (visningsnavn, søgestreng til geokodning, kolonnenavn i shapefilen - maks. 10 tegn)
BYER = [
    ("Hjørring", "Hjørring", "HJOERRING"),
    ("Aalborg", "Aalborg", "AALBORG"),
    ("Thisted", "Thisted", "THISTED"),
    ("Skørping", "Skørping", "SKOERPING"),
    ("Skive", "Skive", "SKIVE"),
    ("Holstebro", "Holstebro", "HOLSTEBRO"),
    ("Randers", "Randers", "RANDERS"),
    ("Viby J", "Viby J, Aarhus", "VIBY_J"),
    ("Herning", "Herning", "HERNING"),
    ("Silkeborg", "Silkeborg", "SILKEBORG"),
    ("Skanderborg", "Skanderborg", "SKANDERBRG"),
    ("Horsens", "Horsens", "HORSENS"),
    ("Vejle", "Vejle", "VEJLE"),
    ("Esbjerg", "Esbjerg", "ESBJERG"),
    ("Aabenraa", "Aabenraa", "AABENRAA"),
    ("Kolding", "Kolding", "KOLDING"),
    ("Middelfart", "Middelfart", "MIDDELFART"),
    ("Odense", "Odense", "ODENSE"),
    ("Svendborg", "Svendborg", "SVENDBORG"),
    ("Holbæk", "Holbæk", "HOLBAEK"),
    ("Slagelse", "Slagelse", "SLAGELSE"),
    ("Næstved", "Næstved", "NAESTVED"),
    ("Køge", "Køge", "KOEGE"),
    ("Nykøbing Falster", "Nykøbing Falster", "NYKOEB_F"),
    ("Roskilde", "Roskilde", "ROSKILDE"),
    ("Frederikssund", "Frederikssund", "FREDERIKSS"),
    ("Helsingør", "Helsingør", "HELSINGOER"),
    ("Hvidovre", "Hvidovre", "HVIDOVRE"),
    ("Søllerød", "Søllerød, Rudersdal", "SOELLEROED"),
    ("Gentofte", "Gentofte", "GENTOFTE"),
    ("Herlev", "Herlev", "HERLEV"),
    ("Tårnby", "Tårnby", "TAARNBY"),
    ("Åkirkeby", "Aakirkeby, Bornholm", "AAKIRKEBY"),
]


# ---------------------------------------------------------------- 1. sogne
def hent_sogne() -> gpd.GeoDataFrame:
    filer = sorted(RAW.glob("sogne_*.gml"))
    if not filer:
        noegle = os.environ["DATAFORDELER_API_KEY"]
        url = "https://wfs.datafordeler.dk/DAGIM/DAGI_10MULTIGEOM_GMLSFP/1.0.0/WFS"
        i = 0
        while True:
            r = requests.get(url, timeout=600, params={
                "service": "WFS", "version": "2.0.0", "request": "GetFeature",
                "typeNames": "dagi10:Sogneinddeling", "count": 500,
                "startIndex": i * 500, "sortBy": "id.lokalId", "apikey": noegle})
            r.raise_for_status()
            f = RAW / f"sogne_{i}.gml"
            f.write_bytes(r.content)
            filer.append(f)
            if b'numberReturned="500"' not in r.content[:3000]:
                break
            i += 1
    g = pd.concat([gpd.read_file(f) for f in filer], ignore_index=True)
    g = gpd.GeoDataFrame(g, geometry="geometry", crs="EPSG:25832")
    g = g[["sognekode", "navn", "geometry"]].rename(columns={"sognekode": "SOGNEKODE", "navn": "SOGNENAVN"})
    g["SOGNEKODE"] = g["SOGNEKODE"].astype(str).str.zfill(4)
    # Et sogn kan være delt i flere objekter - saml dem
    g = g.dissolve(by="SOGNEKODE", aggfunc="first").reset_index()
    return g.sort_values("SOGNEKODE").reset_index(drop=True)


# ---------------------------------------------------------------- 2. befolkning
def hent_befolkning() -> tuple[dict, str]:
    f = RAW / "befolkning.json"
    if not f.exists():
        info = requests.get("https://api.statbank.dk/v1/tableinfo/SOGN1", params={"format": "JSON"}, timeout=60).json()
        aar = [v for v in info["variables"] if v["id"] == "Tid"][0]["values"][-1]["id"]
        r = requests.post("https://api.statbank.dk/v1/data", timeout=120, json={
            "table": "SOGN1", "format": "JSONSTAT", "lang": "da",
            "variables": [{"code": "SOGN", "values": ["*"]}, {"code": "Tid", "values": [aar]}]})
        r.raise_for_status()
        ds = r.json()["dataset"]
        idx = ds["dimension"]["SOGN"]["category"]["index"]
        pop = {kode: ds["value"][i] for kode, i in idx.items()}
        f.write_text(json.dumps({"aar": aar, "pop": pop}), encoding="utf-8")
    d = json.loads(f.read_text(encoding="utf-8"))
    return d["pop"], d["aar"]


# ---------------------------------------------------------------- 3. byer
def hent_byer() -> list[dict]:
    f = RAW / "byer.json"
    if not f.exists():
        ud = []
        for navn, soeg, kol in BYER:
            r = requests.get("https://nominatim.openstreetmap.org/search", headers=UA, timeout=30,
                             params={"q": soeg + ", Danmark", "format": "json", "limit": 5, "countrycodes": "dk"})
            r.raise_for_status()
            hits = r.json()
            # Foretræk selve byen frem for kommunens midtpunkt
            hit = next((h for h in hits if h.get("addresstype") != "municipality"), hits[0])
            ud.append({"navn": navn, "kol": kol, "lat": float(hit["lat"]), "lon": float(hit["lon"]),
                       "fundet": hit["display_name"]})
            time.sleep(1.1)
        f.write_text(json.dumps(ud, ensure_ascii=False, indent=1), encoding="utf-8")
    return json.loads(f.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 4. køretid
def koeretid_osrm(punkter, byer):
    """OSRM (OpenStreetMap). Returnerer minutter [sogn][by]; None hvis ingen rute."""
    dest = ";".join(f"{b['lon']:.5f},{b['lat']:.5f}" for b in byer)
    n_b, trin, ud = len(byer), 60, []
    for s in range(0, len(punkter), trin):
        del_ = punkter[s:s + trin]
        coords = dest + ";" + ";".join(f"{x:.5f},{y:.5f}" for x, y in del_)
        url = f"https://router.project-osrm.org/table/v1/driving/{coords}"
        par = {"destinations": ";".join(map(str, range(n_b))),
               "sources": ";".join(map(str, range(n_b, n_b + len(del_)))), "annotations": "duration"}
        for forsoeg in range(5):
            try:
                r = requests.get(url, params=par, headers=UA, timeout=120)
                d = r.json()
                if d.get("code") == "Ok":
                    break
            except Exception as e:  # netværksfejl - prøv igen
                d = {"message": str(e)}
            time.sleep(5 * (forsoeg + 1))
        else:
            raise RuntimeError(f"OSRM fejlede: {d}")
        ud += [[None if v is None else round(v / 60, 1) for v in raekke] for raekke in d["durations"]]
        print(f"  OSRM {min(s + trin, len(punkter))}/{len(punkter)}", flush=True)
        time.sleep(1)
    return ud


def koeretid_google(punkter, byer, noegle):
    """Google Distance Matrix API (maks. 100 elementer pr. kald -> 3 sogne x 33 byer).
    IKKE afprøvet i praksis, da der ikke var en nøgle til rådighed."""
    dest = "|".join(f"{b['lat']:.5f},{b['lon']:.5f}" for b in byer)
    ud = []
    for s in range(0, len(punkter), 3):
        del_ = punkter[s:s + 3]
        r = requests.get("https://maps.googleapis.com/maps/api/distancematrix/json", timeout=60, params={
            "origins": "|".join(f"{y:.5f},{x:.5f}" for x, y in del_), "destinations": dest,
            "mode": "driving", "key": noegle})
        d = r.json()
        if d.get("status") != "OK":
            raise RuntimeError(f"Google fejlede: {d.get('status')} {d.get('error_message')}")
        for raekke in d["rows"]:
            ud.append([round(e["duration"]["value"] / 60, 1) if e.get("status") == "OK" else None
                       for e in raekke["elements"]])
        if s % 150 == 0:
            print(f"  Google {s}/{len(punkter)}", flush=True)
    return ud


def hent_koeretid(g, byer):
    noegle = os.environ.get("GOOGLE_MAPS_API_KEY")
    kilde = "google" if noegle else "osrm"
    f = RAW / f"koeretid_{kilde}.json"
    if not f.exists():
        punkter = list(zip(g["LON"], g["LAT"]))
        m = koeretid_google(punkter, byer, noegle) if noegle else koeretid_osrm(punkter, byer)
        f.write_text(json.dumps({"koder": g["SOGNEKODE"].tolist(), "min": m}), encoding="utf-8")
    d = json.loads(f.read_text(encoding="utf-8"))
    assert d["koder"] == g["SOGNEKODE"].tolist(), "Cache passer ikke til sognelisten - slet koeretid_*.json"
    return d["min"], kilde


# ---------------------------------------------------------------- hovedprogram
def main():
    print("1. Sogne ...")
    g = hent_sogne()
    print(f"   {len(g)} sogne")

    print("2. Indbyggertal ...")
    pop, aar = hent_befolkning()
    g["INDB"] = g["SOGNEKODE"].map(pop)
    print(f"   {aar}: {int(g['INDB'].sum()):,} indbyggere i alt, {g['INDB'].isna().sum()} sogne uden tal")
    g["INDB"] = g["INDB"].fillna(0).astype(int)

    # Centroide; ligger den uden for sognet (fx sogne med øer), bruges et punkt inde i sognet
    c = g.geometry.centroid
    inde = g.geometry.contains(c)
    c = c.where(inde, g.geometry.representative_point())
    c = gpd.GeoSeries(c, crs=g.crs).to_crs(4326)
    g["LON"], g["LAT"] = c.x.round(5), c.y.round(5)

    print("3. Byer ...")
    byer = hent_byer()

    print("4. Køretid ...")
    minutter, kilde = hent_koeretid(g, byer)
    for j, b in enumerate(byer):
        g[b["kol"]] = [r[j] for r in minutter]
    kol = [b["kol"] for b in byer]
    g["MIN_NAERM"] = g[kol].min(axis=1)
    g["NAERM_BY"] = g[kol].idxmin(axis=1).map({b["kol"]: b["navn"] for b in byer})
    print(f"   kilde: {kilde}; celler uden rute: {int(g[kol].isna().sum().sum())}")

    print("5. Shapefil ...")
    g.to_file(OUT / "sogne_koeretid.shp", encoding="utf-8")
    g.drop(columns="geometry").to_csv(OUT / "sogne_koeretid.csv", index=False, encoding="utf-8-sig", sep=";", decimal=",")
    pd.DataFrame([{"KOLONNE": b["kol"], "BY": b["navn"], "LAT": b["lat"], "LON": b["lon"], "GEOKODET_SOM": b["fundet"]}
                  for b in byer]).to_csv(OUT / "byer.csv", index=False, encoding="utf-8-sig", sep=";", decimal=",")

    print("6. Webdata ...")
    enkel = shapely.coverage_simplify(g.geometry.values, 120)
    w = gpd.GeoSeries(enkel, crs=g.crs).to_crs(4326)
    w = shapely.set_precision(w.values, 0.0001)
    linjer = []
    for i, geom in enumerate(w):
        if geom is None or geom.is_empty:
            continue
        r = g.iloc[i]
        linjer.append(json.dumps({
            "k": r["SOGNEKODE"], "n": r["SOGNENAVN"], "p": int(r["INDB"]),
            "t": [None if v is None else round(v) for v in minutter[i]],
            "g": json.loads(shapely.to_geojson(geom))}, ensure_ascii=False, separators=(",", ":")))
    (WEB / "sogne.json").write_text("[\n" + ",\n".join(linjer) + "\n]\n", encoding="utf-8")
    (WEB / "byer.json").write_text(json.dumps(
        [{"navn": b["navn"], "lat": round(b["lat"], 4), "lon": round(b["lon"], 4)} for b in byer]
        + [{"meta": True, "aar": aar, "kilde": kilde}], ensure_ascii=False), encoding="utf-8")
    print(f"   docs/sogne.json: {(WEB / 'sogne.json').stat().st_size / 1e6:.1f} MB")
    print("Færdig.")


if __name__ == "__main__":
    sys.exit(main())
