#!/usr/bin/env python3
"""Czy źródła mają już wyniki meczów NHL/NBA/MLB/NFL, na które czeka strona? (workflow „Czekanie na terminarz”)

Strona zapisuje obok siebie stan.json z meczami ze smaczkami z minionych dni, które czekały na wynik. Ten skrypt
sprawdza w źródłach (API NHL, Basketball-Reference, API MLB, nflverse), czy któryś z nich ma już wynik.
Kod wyjścia: 0 – są nowe wyniki (warto odświeżyć stronę), 1 – mecze czekają, a źródła jeszcze nie mają wyników,
2 – nic nie czeka (albo nie udało się odczytać stan.json). Tylko biblioteka standardowa Pythona.
Użycie: python3 .github/wyniki.py https://<użytkownik>.github.io/<repo>/stan.json
"""
import csv
import datetime as dt
import html
import io
import json
import re
import sys
import time
import urllib.request

UA = {"User-Agent": "smaczki-meczowe/1.0 (python urllib)"}
MIESIACE = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
            "november", "december"]


def pobierz(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def nhl(mecze):
    ids = {m["id"] for m in mecze}
    for d in sorted({m["data"] for m in mecze}):
        for g in json.loads(pobierz(f"https://api-web.nhle.com/v1/score/{d}")).get("games", []):
            if str(g.get("id")) in ids and g.get("gameState") in ("OFF", "FINAL"):
                return f"NHL: jest wynik meczu z {d}"
    return None


def _komorka(wiersz, stat):
    m = re.search(rf'data-stat="{stat}"[^>]*>(.*?)</t[dh]>', wiersz, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def nba(mecze):
    czeka = {(m["data"], m["dom"]) for m in mecze}
    strony = sorted({(d.year + (d.month >= 8), MIESIACE[d.month - 1])
                     for d in (dt.date.fromisoformat(m["data"]) for m in mecze)})
    for i, (rok, miesiac) in enumerate(strony):
        if i:
            time.sleep(3.5)  # limit Basketball-Reference: 20 zapytań na minutę
        tekst = pobierz(f"https://www.basketball-reference.com/leagues/NBA_{rok}_games-{miesiac}.html")
        for w in re.findall(r"<tr[^>]*>.*?</tr>", tekst, re.S):
            d = _komorka(w, "date_game")
            try:
                d = dt.datetime.strptime(d, "%a, %b %d, %Y").date().isoformat()
            except ValueError:
                continue
            if (d, _komorka(w, "home_team_name")) in czeka and _komorka(w, "home_pts"):
                return f"NBA: jest wynik meczu z {d}"
    return None


def mlb(mecze):
    ids = {m["id"] for m in mecze}
    for d in sorted({m["data"] for m in mecze}):
        dane = json.loads(pobierz(f"https://statsapi.mlb.com/api/v1/schedule?sportId=1&date={d}"))
        for g in (g for x in dane.get("dates", []) for g in x.get("games", [])):
            if str(g.get("gamePk")) in ids and g.get("status", {}).get("codedGameState") in ("F", "O"):
                return f"MLB: jest wynik meczu z {d}"
    return None


def nfl(mecze):
    ids = {m["id"] for m in mecze}
    tekst = pobierz("https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv")
    for x in csv.DictReader(io.StringIO(tekst)):
        if x["game_id"] in ids and x["home_score"] != "":
            return f"NFL: jest wynik meczu z {x['gameday']}"
    return None


def main(url):
    try:
        czekaja = json.loads(pobierz(f"{url}?t={int(time.time())}")).get("czekaja") or []
    except (OSError, ValueError) as ex:
        print(f"Brak stanu strony ({ex}) – nie sprawdzam wyników NHL/NBA/MLB/NFL.")
        return 2
    if not czekaja:
        print("Strona nie czeka na wyniki NHL/NBA/MLB/NFL.")
        return 2
    for sport, sprawdz in (("hokej", nhl), ("kosz", nba), ("mlb", mlb), ("nfl", nfl)):
        mecze = [m for m in czekaja if m.get("sport") == sport]
        if not mecze:
            continue
        try:
            jest = sprawdz(mecze)
        except (OSError, ValueError, KeyError) as ex:
            print(f"{sport}: nie udało się sprawdzić ({ex}).")
            continue
        if jest:
            print(jest)
            return 0
    print(f"Na wynik czeka {len(czekaja)} meczów NHL/NBA/MLB/NFL – źródła jeszcze go nie mają.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
