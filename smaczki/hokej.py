"""Hokej (NHL): dane i zasady serii – pasek „🏒 Hokej · NHL” w każdym dniu strony (silnik i wygląd: sporty.py).

Dane: oficjalne API NHL (api-web.nhle.com, bez klucza) – tygodniowe terminarze z wynikami, sezon zasadniczy od 1917/18.
Zakończone sezony leżą w dane/nhl/sezon_<rok>.csv (cache GitHub Actions), bieżący sezon pobierany przy każdym uruchomieniu.

Serie liczone są tylko z meczów tej pary, w dwóch układach (jak w piłce): mecze u gospodarza z tym rywalem
i wszystkie mecze pary. Rodzaje: wygrana w 60 min (1/2), remis po 60 min (X), wygrana licząc dogrywkę i karne,
bez porażki w 60 min (1X/X2), powyżej/poniżej 5,5 gola. Mecz NHL jest pod datą amerykańską (gra się w nocy czasu
polskiego), godzina na karcie jest polska.
"""
import csv
import datetime as dt
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

from . import config as C
from . import sporty
from .data_loader import _pobierz
from .rules import mecze, odmiana
from .sporty import Mecz

PL = ZoneInfo("Europe/Warsaw")
POLA = ["id", "sezon", "data", "start", "stan", "dom_id", "gosc_id", "dom", "gosc", "dom_gole", "gosc_gole", "koniec"]
ZAKONCZONE = {"OFF", "FINAL"}


# ---------- dane ----------

def _franczyzy():
    with open(os.path.join(os.path.dirname(__file__), "aliasy", "nhl.json"), encoding="utf-8") as f:
        return {int(k): v for k, v in json.load(f)["franczyzy"].items()}


def _tydzien(data, pobierz, proby=3):
    for i in range(proby):
        try:
            return json.loads(pobierz(C.HOKEJ_API + data))
        except OSError:
            if i == proby - 1:
                raise
            time.sleep(2 + 3 * i)


def pobierz_sezon(rok, pobierz=_pobierz):
    """Mecze sezonu zasadniczego rok/rok+1 (lista słowników POLA); pusta lista, gdy sezonu nie było (lockout 2004/05)."""
    sid = rok * 10000 + rok + 1
    d0 = _tydzien(f"{rok + 1}-01-20", pobierz)
    start, koniec = d0.get("regularSeasonStartDate"), d0.get("regularSeasonEndDate")
    if not start or not koniec or int(start[:4]) not in (rok, rok + 1):
        return []
    dni, d = [], dt.date.fromisoformat(start)
    while d <= dt.date.fromisoformat(koniec):
        dni.append(d.isoformat())
        d += dt.timedelta(days=7)
    gry = {}
    with ThreadPoolExecutor(4) as ex:
        for tydz in ex.map(lambda x: _tydzien(x, pobierz), dni):
            for dzien in tydz.get("gameWeek", []):
                for g in dzien.get("games", []):
                    if g.get("gameType") != 2 or g.get("season") != sid:
                        continue
                    h, a = g["homeTeam"], g["awayTeam"]
                    nazwa = lambda t: f'{t.get("placeName", {}).get("default", "")} {t.get("commonName", {}).get("default", "")}'.strip()
                    gry[g["id"]] = {"id": g["id"], "sezon": rok, "data": dzien["date"], "start": g.get("startTimeUTC", ""),
                                    "stan": g.get("gameState", ""), "dom_id": h["id"], "gosc_id": a["id"],
                                    "dom": nazwa(h) or h.get("abbrev", ""), "gosc": nazwa(a) or a.get("abbrev", ""),
                                    "dom_gole": h.get("score", ""), "gosc_gole": a.get("score", ""),
                                    "koniec": (g.get("gameOutcome") or {}).get("lastPeriodType", "")}
    return sorted(gry.values(), key=lambda g: (g["data"], g["id"]))


def sezon_biezacy(dzis):
    """Rok rozpoczęcia bieżącego sezonu NHL (od lipca – nadchodzący)."""
    return dzis.year if dzis.month >= 7 else dzis.year - 1


def _zapisz_sezon(plik, gry):
    os.makedirs(os.path.dirname(plik), exist_ok=True)
    tmp = plik + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=POLA)
        w.writeheader()
        w.writerows(gry)
    os.replace(tmp, plik)


def _wczytaj_sezon(plik):
    with open(plik, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def wczytaj(folder, dzis, pobierz=_pobierz):
    """Wszystkie mecze sezonu zasadniczego od 1917/18 do bieżącego (z cache folder/nhl/, brakujące i bieżący – z API)."""
    kat = os.path.join(folder, "nhl")
    biez = sezon_biezacy(dzis)
    do_pobrania, gry = [], {}
    for rok in range(C.HOKEJ_OD, biez + 1):
        plik = os.path.join(kat, f"sezon_{rok}.csv")
        if rok < biez - 1 and os.path.exists(plik):
            gry[rok] = _wczytaj_sezon(plik)
        elif rok == biez - 1 and os.path.exists(plik):  # poprzedni sezon: ponownie tylko, gdy czegoś brakowało
            g = _wczytaj_sezon(plik)
            if all(x["stan"] in ZAKONCZONE for x in g):
                gry[rok] = g
            else:
                do_pobrania.append(rok)
        else:
            do_pobrania.append(rok)
    if do_pobrania:
        with ThreadPoolExecutor(min(2, len(do_pobrania))) as ex:  # pierwsze uruchomienie: ok. 2700 zapytań
            for rok, g in zip(do_pobrania, ex.map(lambda r: pobierz_sezon(r, pobierz), do_pobrania)):
                gry[rok] = g
                _zapisz_sezon(os.path.join(kat, f"sezon_{rok}.csv"), g)
    return [x for rok in sorted(gry) for x in gry[rok]]


# ---------- zasady serii ----------

def wynik_60(h, a, koniec):
    """Wynik po 60 minutach: 1, X albo 2 (dogrywka i karne = remis po 60 min)."""
    return "X" if koniec in ("OT", "SO") or h == a else ("1" if h > a else "2")


def trafiony(typ, h, a, koniec):
    r = wynik_60(h, a, koniec)
    return {"1": r == "1", "2": r == "2", "X": r == "X", "1X": r != "2", "X2": r != "1",
            "W1": h > a, "W2": a > h, "O5.5": h + a > 5.5, "U5.5": h + a < 5.5}[typ]


def _tekst(z, uklad, n, druz_dom, h, v, od):
    """Opis serii po polsku – w stylu smaczków piłkarskich."""
    rok = od.year
    oba = uklad == "h2h"
    if druz_dom is None:
        co = {"X60": odmiana(n, "remis", "remisy", "remisów") + " po 60 min z rzędu",
              "O": mecze(n) + " z rzędu powyżej 5,5 gola",
              "U": mecze(n) + " z rzędu poniżej 5,5 gola"}[z]
        if oba:
            return f"{co} w meczach {h} z {v}, u siebie i na wyjeździe (od {rok} r.)"
        return f"{co} w meczach u {h} z {v} (od {rok} r.)"
    kto, rywal = (h, v) if druz_dom else (v, h)
    if oba:
        return {"W60": f"{kto} wygrał z {rywal} {n} razy z rzędu w 60 min, u siebie i na wyjeździe (od {rok} r.)",
                "W": f"{kto} wygrał z {rywal} {n} razy z rzędu, licząc dogrywki i karne (u siebie i na wyjeździe, "
                     f"od {rok} r.)",
                "B60": f"{kto} nie przegrał z {rywal} w 60 min od {rok} r. ({mecze(n)}, u siebie i na wyjeździe)"}[z]
    gdzie = f"u siebie z {v}" if druz_dom else f"u {h}"
    return {"W60": f"{kto} wygrał {gdzie} {n} razy z rzędu w 60 min (od {rok} r.)",
            "W": f"{kto} wygrał {gdzie} {n} razy z rzędu, licząc dogrywki i karne (od {rok} r.)",
            "B60": f"{kto} nie przegrał {gdzie} w 60 min od {rok} r. ({mecze(n)})"}[z]


SPORT = sporty.Sport(
    kod="hokej", ikona="🏒", nazwa="Hokej", liga="NHL",
    # zdania o drużynie (typ, gdy gra u siebie / na wyjeździe) i o meczu
    zdania_druzyny={"W60": ("1", "2"), "W": ("W1", "W2"), "B60": ("1X", "X2")},
    zdania_meczu={"X60": "X", "O": "O5.5", "U": "U5.5"},
    trafiony=trafiony, tekst=_tekst,
    opis_typu={"1": "wygra {h} w 60 min (1)", "2": "wygra {v} w 60 min (2)", "X": "remis po 60 min (X)",
               "1X": "{h} nie przegra w 60 min (1X)", "X2": "{v} nie przegra w 60 min (X2)",
               "W1": "wygra {h}, licząc dogrywkę i karne", "W2": "wygra {v}, licząc dogrywkę i karne",
               "O5.5": "powyżej 5,5 gola", "U5.5": "poniżej 5,5 gola"},
    krotko={"1": "1", "2": "2", "X": "X", "1X": "1X", "X2": "X2", "W1": "zwycięzca: gosp.", "W2": "zwycięzca: gość",
            "O5.5": "pow. 5,5", "U5.5": "pon. 5,5"},
    min_seria=C.HOKEJ_MIN_SERIA, min_rzadkosc=C.HOKEJ_MIN_RZADKOSC, prog_dnia=C.HOKEJ_PROG_DNIA,
    maks_faktow=C.HOKEJ_MAKS_FAKTOW, skutecznosc_od=C.HOKEJ_SKUTECZNOSC_OD,
    min_seria_zdania={"O": C.HOKEJ_MIN_SERIA_GOLI, "U": C.HOKEJ_MIN_SERIA_GOLI},
    dogrywki={"OT": " d.", "SO": " k."},
    rodzaj_tabeli="nhl", gole="Gole",
    opoznienie="API NHL podaje wynik zaraz po meczu, strona dociąga go przy najbliższym odświeżeniu",
    uwaga="Tylko sezon zasadniczy; „w 60 min” = w regulaminowym czasie (dogrywka i karne to remis po 60 min).")

ZRODLO = ("oficjalne API NHL (api-web.nhle.com; pełna historia od 1917/18, drużyny przeniesione do innego miasta "
          "liczone razem, np. Quebec → Colorado)")


def _mecz_z_wiersza(x, fr, nazwy):
    d, g = fr.get(int(x["dom_id"])), fr.get(int(x["gosc_id"]))
    if d is None or g is None:
        return None
    start = None
    if x.get("start"):
        start = dt.datetime.fromisoformat(x["start"].replace("Z", "+00:00")).astimezone(PL).replace(tzinfo=None)
    wynik = None
    if x["stan"] in ZAKONCZONE and x["dom_gole"] not in ("", None) and x["gosc_gole"] not in ("", None):
        wynik = (int(x["dom_gole"]), int(x["gosc_gole"]), x["koniec"] or "REG")
    return Mecz(dt.date.fromisoformat(x["data"]), start, int(x["sezon"]), d, g, nazwy[d], nazwy[g], wynik, str(x["id"]))


def mecze_z_wierszy(wiersze):
    fr = _franczyzy()
    nazwy = {}
    for x in sorted(wiersze, key=lambda x: x["data"]):  # aktualna nazwa franczyzy = ostatnia w danych
        for k in ("dom", "gosc"):
            f = fr.get(int(x[k + "_id"]))
            if f is not None and x[k]:
                nazwy[f] = x[k]
    out = [m for m in (_mecz_z_wiersza(x, fr, nazwy) for x in wiersze) if m is not None]
    return sorted(out, key=lambda m: (m.data, m.start or dt.datetime.min))


def policz(gry, od, do):
    w = sporty.policz(SPORT, gry, od, do)
    w.zrodlo = ZRODLO
    return w


def zbierz(folder, dzis, od, do, pobierz=_pobierz):
    """Dane NHL i smaczki dla dni od..do; przy błędzie pobierania – None (strona bez paska) i ostrzeżenie na stderr."""
    try:
        gry = mecze_z_wierszy(wczytaj(folder, dzis, pobierz))
    except (OSError, ValueError, KeyError) as ex:
        print(f"OSTRZEŻENIE: hokej (NHL) – nie udało się pobrać danych ({ex}); strona bez paska Hokej.", file=sys.stderr)
        return None
    return policz(gry, od, do)
