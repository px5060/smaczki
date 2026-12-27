"""Hokej (NHL): serie z rzędu w pojedynkach par – jak smaczki piłkarskie – i kafelek „🏒 Hokej” w każdym dniu strony.

Dane: oficjalne API NHL (api-web.nhle.com, bez klucza) – tygodniowe terminarze z wynikami, sezon zasadniczy od 1917/18.
Zakończone sezony leżą w dane/nhl/sezon_<rok>.csv (cache GitHub Actions), bieżący sezon pobierany przy każdym uruchomieniu.

Serie liczone są tylko z meczów tej pary, w dwóch układach (jak w piłce): mecze u gospodarza z tym rywalem
i wszystkie mecze pary. Rodzaje: wygrana w 60 min (1/2), remis po 60 min (X), wygrana licząc dogrywkę i karne,
bez porażki w 60 min (1X/X2), powyżej/poniżej 5,5 gola. Mecz NHL jest pod datą amerykańską (gra się w nocy czasu
polskiego), godzina na karcie jest polska.
"""
import csv
import datetime as dt
import html
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from . import config as C
from .data_loader import _pobierz
from .rules import mecze, odmiana

PL = ZoneInfo("Europe/Warsaw")
POLA = ["id", "sezon", "data", "start", "stan", "dom_id", "gosc_id", "dom", "gosc", "dom_gole", "gosc_gole", "koniec"]
ZAKONCZONE = {"OFF", "FINAL"}
e = html.escape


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


# ---------- serie ----------

@dataclass
class Mecz:
    data: dt.date              # data meczu w USA (dzień meczowy)
    start: dt.datetime | None  # początek w czasie polskim
    sezon: int
    dom: int                   # franczyza gospodarza
    gosc: int
    h: str                     # nazwy (aktualne nazwy franczyz)
    v: str
    wynik: tuple | None = None  # (gole gospodarza, gole gościa, "REG"/"OT"/"SO") – mecz rozegrany
    stan: str = ""


@dataclass
class Fakt:
    tekst: str
    typ: str            # 1, X, 2, 1X, X2, W1, W2, O5.5, U5.5
    n: int              # długość serii
    rzadkosc: float
    waga: float
    od: dt.date
    uklad: str          # "u" – mecze u gospodarza, "h2h" – wszystkie mecze pary
    rodzina: tuple      # do usuwania powtórzeń (ten sam układ i drużyna – pokazujemy najmocniejszą serię)


@dataclass
class Pozycja:
    mecz: Mecz
    fakty: list
    ostatnie: list = field(default_factory=list)  # ostatnie mecze pary (Mecz), od najnowszego

    @property
    def waga(self):
        return self.fakty[0].waga if self.fakty else 0

    @property
    def dluga_historia(self):
        return self.waga >= C.HOKEJ_PROG_DNIA

    @property
    def ostateczny(self):
        """Typ najdłuższej serii; przy równej długości – rzadszej (brak kursów)."""
        return max(self.fakty, key=lambda f: (f.n, f.rzadkosc)) if self.fakty else None

    @property
    def rezultat(self):
        return self.mecz.wynik

    @property
    def czeka(self):
        return self.mecz.wynik is None and self.mecz.data < dt.date.today()


def wynik_60(h, a, koniec):
    """Wynik po 60 minutach: 1, X albo 2 (dogrywka i karne = remis po 60 min)."""
    return "X" if koniec in ("OT", "SO") or h == a else ("1" if h > a else "2")


def trafiony(typ, h, a, koniec):
    r = wynik_60(h, a, koniec)
    return {"1": r == "1", "2": r == "2", "X": r == "X", "1X": r != "2", "X2": r != "1",
            "W1": h > a, "W2": a > h, "O5.5": h + a > 5.5, "U5.5": h + a < 5.5}[typ]


# zdania o drużynie (D – gdy gra u siebie, G – na wyjeździe) i o meczu
ZDANIA_DRUZYNY = {"W60": ("1", "2"), "W": ("W1", "W2"), "B60": ("1X", "X2")}
ZDANIA_MECZU = {"X60": "X", "O": "O5.5", "U": "U5.5"}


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
    return Mecz(dt.date.fromisoformat(x["data"]), start, int(x["sezon"]), d, g, nazwy[d], nazwy[g], wynik, x["stan"])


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


def _szanse(gry):
    """Odsetki zdarzeń w sezonach (do rzadkości serii): {sezon: {zdanie|strona: p}}; mało meczów – z poprzednim."""
    licz = defaultdict(Counter)
    for m in gry:
        if m.wynik is None:
            continue
        h, a, k = m.wynik
        c = licz[m.sezon]
        c["n"] += 1
        for z, (td, tg) in ZDANIA_DRUZYNY.items():
            c[z + "|D"] += trafiony(td, h, a, k)
            c[z + "|G"] += trafiony(tg, h, a, k)
        for z, t in ZDANIA_MECZU.items():
            c[z] += trafiony(t, h, a, k)
    out, poprz = {}, None
    for s in sorted(licz):
        c = licz[s]
        if c["n"] < 200 and poprz is not None:
            c = c + licz[poprz]
        n = c["n"]
        klucze = [z + s_ for z in ZDANIA_DRUZYNY for s_ in ("|D", "|G")] + list(ZDANIA_MECZU)
        p = {k: min(max(c.get(k, 0) / n, 0.01), 0.99) for k in klucze}
        for z in ZDANIA_DRUZYNY:  # w układzie h2h drużyna gra raz u siebie, raz na wyjeździe
            p[z + "|P"] = (p[z + "|D"] + p[z + "|G"]) / 2
        out[s] = p
        poprz = s
    return out


def _tekst(z, uklad, n, druz_dom, h, v, od):
    """Opis serii po polsku – w stylu smaczków piłkarskich."""
    rok = od.year
    oba = uklad == "h2h"
    if z in ZDANIA_MECZU:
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


class Serie:
    """Serie par liczone chronologicznie; fakty(m) – smaczki przed meczem m (z historii sprzed niego)."""

    def __init__(self, szanse):
        self.szanse = szanse
        self.stan = {}            # (układ, zdanie, drużyna|None) -> [długość, rzadkość, data startu]
        self.pary = defaultdict(list)  # para -> mecze (od najstarszego)
        self.u_gosp = {}          # (gospodarz, gość) -> ostatni mecz

    def _p(self, sezon, klucz):
        s = sezon if sezon in self.szanse else max([x for x in self.szanse if x <= sezon] or [min(self.szanse)])
        return self.szanse[s].get(klucz, 0.5)

    def _klucze(self, m):
        """(klucz stanu, zdanie, układ, czy dotyczy gospodarza|None, klucz szansy)."""
        para = tuple(sorted((m.dom, m.gosc)))
        out = []
        for z in ZDANIA_DRUZYNY:
            out.append((("u", m.dom, m.gosc, z, m.dom), z, "u", True, z + "|D"))
            out.append((("u", m.dom, m.gosc, z, m.gosc), z, "u", False, z + "|G"))
            out.append((("h2h", para, z, m.dom), z, "h2h", True, z + "|P"))
            out.append((("h2h", para, z, m.gosc), z, "h2h", False, z + "|P"))
        for z in ZDANIA_MECZU:
            out.append((("u", m.dom, m.gosc, z), z, "u", None, z))
            out.append((("h2h", para, z), z, "h2h", None, z))
        return out

    def fakty(self, m):
        out = []
        for klucz, z, uklad, dom, _ in self._klucze(m):
            st = self.stan.get(klucz)
            if not st:
                continue
            n, rz, od = st
            if n < (C.HOKEJ_MIN_SERIA_GOLI if z in ("O", "U") else C.HOKEJ_MIN_SERIA) or rz < C.HOKEJ_MIN_RZADKOSC:
                continue
            typ = ZDANIA_MECZU[z] if dom is None else ZDANIA_DRUZYNY[z][0 if dom else 1]
            lata = min((m.data - od).days / 365.25, C.MAKS_LAT_BONUSU)
            waga = C.WAGA_RZADKOSCI * rz + C.BONUS_ZA_ROK * lata
            rodzina = (uklad, "mecz" if dom is None else dom, z if dom is None else "druzyna")
            out.append(Fakt(_tekst(z, uklad, n, dom, m.h, m.v, od), typ, n, rz, waga, od, uklad, rodzina))
        najl = {}
        for f in out:  # ta sama drużyna w tym samym układzie: tylko najmocniejsza seria (np. 1 zamiast 1X)
            if f.rodzina not in najl or (f.rzadkosc, f.n) > (najl[f.rodzina].rzadkosc, najl[f.rodzina].n):
                najl[f.rodzina] = f
        return sorted(najl.values(), key=lambda f: -f.waga)

    def ostatnie(self, m, ile=10):
        return self.pary[tuple(sorted((m.dom, m.gosc)))][-ile:][::-1]

    def dodaj(self, m):
        if m.wynik is None:
            return
        h, a, k = m.wynik
        for klucz, z, uklad, dom, kp in self._klucze(m):
            typ = ZDANIA_MECZU[z] if dom is None else ZDANIA_DRUZYNY[z][0 if dom else 1]
            if trafiony(typ, h, a, k):
                st = self.stan.get(klucz)
                p = self._p(m.sezon, kp)
                if st:
                    st[0] += 1
                    st[1] += -math.log10(p)
                else:
                    self.stan[klucz] = [1, -math.log10(p), m.data]
            else:
                self.stan.pop(klucz, None)
        self.pary[tuple(sorted((m.dom, m.gosc)))].append(m)
        self.u_gosp[(m.dom, m.gosc)] = m


@dataclass
class Hokej:
    """Wynik dla strony: pozycje (mecze z oknem dni) i skuteczność typu najdłuższej serii na historii."""
    pozycje: list
    liczba: int = 0            # rozegranych meczów w danych
    pierwszy: dt.date | None = None
    koniec: dt.date | None = None
    skut: tuple | None = None  # (meczów, trafionych, od sezonu)
    ostrzezenie: str = ""

    def dnia(self, dzien):
        return [p for p in self.pozycje if p.mecz.data == dzien]

    @property
    def dni(self):
        return {p.mecz.data for p in self.pozycje}


def policz(gry, od, do):
    """Pozycje meczów od..do (minione – smaczki sprzed meczu i wynik) oraz skuteczność ostatecznego typu od 1990/91."""
    szanse = _szanse(gry)
    s = Serie(szanse)
    poz, n_skut, ok_skut = [], 0, 0
    for m in gry:
        w_oknie = od <= m.data <= do
        if w_oknie or (m.wynik and m.sezon >= C.HOKEJ_SKUTECZNOSC_OD):
            f = s.fakty(m)
            if w_oknie:
                poz.append(Pozycja(m, f, s.ostatnie(m)))
            if m.wynik and m.sezon >= C.HOKEJ_SKUTECZNOSC_OD and f and m.data < od:
                t = max(f, key=lambda x: (x.n, x.rzadkosc))
                n_skut += 1
                ok_skut += trafiony(t.typ, *m.wynik)
        s.dodaj(m)
    rozegrane = [m for m in gry if m.wynik]
    return Hokej(poz, len(rozegrane), rozegrane[0].data if rozegrane else None,
                 rozegrane[-1].data if rozegrane else None, (n_skut, ok_skut, C.HOKEJ_SKUTECZNOSC_OD))


def zbierz(folder, dzis, od, do, pobierz=_pobierz):
    """Dane NHL i smaczki dla dni od..do; przy błędzie pobierania – None (strona bez kafelka) i ostrzeżenie na stderr."""
    try:
        gry = mecze_z_wierszy(wczytaj(folder, dzis, pobierz))
    except (OSError, ValueError, KeyError) as ex:
        print(f"OSTRZEŻENIE: hokej (NHL) – nie udało się pobrać danych ({ex}); strona bez kafelka Hokej.", file=sys.stderr)
        return None
    return policz(gry, od, do)


# ---------- strona ----------

OPIS_TYPU = {"1": "wygra {h} w 60 min (1)", "2": "wygra {v} w 60 min (2)", "X": "remis po 60 min (X)",
             "1X": "{h} nie przegra w 60 min (1X)", "X2": "{v} nie przegra w 60 min (X2)",
             "W1": "wygra {h}, licząc dogrywkę i karne", "W2": "wygra {v}, licząc dogrywkę i karne",
             "O5.5": "powyżej 5,5 gola", "U5.5": "poniżej 5,5 gola"}
KROTKO = {"1": "1", "2": "2", "X": "X", "1X": "1X", "X2": "X2", "W1": "zwycięzca: gosp.", "W2": "zwycięzca: gość",
          "O5.5": "pow. 5,5", "U5.5": "pon. 5,5"}


def _wynik_txt(w):
    h, a, k = w
    return f"{h}:{a}" + {"OT": " d.", "SO": " k."}.get(k, "")


def _godzina(m):
    """Godzina polska; mecz po północy – z dniem tygodnia (gra się w nocy po dniu meczowym)."""
    if not m.start:
        return "", "99:99"
    if m.start.date() > m.data:
        dni = ["pn", "wt", "śr", "czw", "pt", "sob", "nd"]
        return f"{dni[m.start.weekday()]} {m.start:%H:%M}", f"{24 + m.start.hour:02d}:{m.start.minute:02d}"
    return f"{m.start:%H:%M}", f"{m.start:%H:%M}"


def _znak(p, typ, tak="✔ utrzymała się", nie="✘ padła"):
    if not p.rezultat:
        return ""
    return f' <span class="wyn ok">{tak}</span>' if trafiony(typ, *p.rezultat) else f' <span class="wyn zle">{nie}</span>'


def _ostatnie_html(p):
    if not p.ostatnie:
        return ""
    wiersze = "".join(
        f"<tr><td>{o.data:%d.%m.%Y}</td><td>{e(o.h)} – {e(o.v)}</td><td class=\"c\">{_wynik_txt(o.wynik)}</td></tr>"
        for o in p.ostatnie)
    return (f'<details><summary>Ostatnie mecze tej pary ({len(p.ostatnie)})</summary>'
            f'<table><thead><tr><th>data</th><th>mecz</th><th class="c">wynik</th></tr></thead>'
            f'<tbody>{wiersze}</tbody></table><p class="legenda">d. – po dogrywce, k. – po karnych. '
            'Tylko sezon zasadniczy.</p></details>')


def karta(p):
    m = p.mecz
    godz, klucz = _godzina(m)
    gw = '<span class="badge">★ długa historia</span>' if p.dluga_historia else ""
    serce = '<button type="button" class="ulub" aria-pressed="false" aria-label="Dodaj do ulubionych">♡</button>'
    mocny = ' class="mocny"'
    fakty = "".join(f'<li{mocny if f.waga >= C.HOKEJ_PROG_DNIA else ""}>{e(f.tekst)} '
                    f'<span class="tag">{e(KROTKO[f.typ])}</span>{_znak(p, f.typ)}</li>'
                    for f in p.fakty[:C.HOKEJ_MAKS_FAKTOW])
    t = p.ostateczny
    typ = ""
    if t:
        opis = OPIS_TYPU[t.typ].format(h=m.h, v=m.v)
        typ = (f'<div class="typy"><b>Typ meczu (najdłuższa seria – {mecze(t.n)})</b>'
               f'<div>{e(opis)}{_znak(p, t.typ, "✔ trafiony", "✘ nietrafiony")}</div></div>')
    rez = f' <span class="rez">{_wynik_txt(p.rezultat)}</span>' if p.rezultat else ""
    if p.czeka:
        rez = ' <span class="rez czeka">⏳ czeka na wynik</span>'
    return (f'<div class="card{" star" if p.dluga_historia else ""}" data-ul="{e(f"{m.data.isoformat()}|{m.h}|{m.v}")}" '
            f'data-g="{klucz}"><div class="top"><span class="chip">NHL</span><span>{e(godz)}</span>{gw}{serce}</div>'
            f'<div class="teams">{e(m.h)} – {e(m.v)}{rez}</div>'
            f'<ul>{fakty}</ul>{typ}{_ostatnie_html(p)}</div>')


def bilans(pozycje):
    """(serie utrzymane, serie przerwane) w rozegranych meczach dnia."""
    ok = zle = 0
    for p in pozycje:
        if p.rezultat:
            for f in p.fakty[:C.HOKEJ_MAKS_FAKTOW]:
                w = trafiony(f.typ, *p.rezultat)
                ok, zle = ok + w, zle + (not w)
    return ok, zle


def kafel(hokej, dzien, minal):
    """(kafelek, panel) dnia; None – brak danych NHL."""
    dnia = hokej.dnia(dzien)
    if not dnia:
        return ('<button type="button" class="kafel pusty hokej" data-k="hokej" disabled>'
                '<span class="kn">🏒 Hokej · NHL</span><span class="km">brak meczów tego dnia</span></button>', "")
    ze = sorted([p for p in dnia if p.fakty], key=lambda p: -p.waga)
    dlugie = sum(1 for p in ze if p.dluga_historia)
    wyniki = ""
    if minal:
        ok, zle = bilans(ze)
        czeka = sum(1 for p in ze if p.czeka)
        wyniki = (f'<span class="ok">✔ {ok}</span> <span class="zle">✘ {zle}</span> serii' if (ok or zle) else "") \
            + (f" · ⏳ {czeka}" if czeka else "")
        wyniki = f'<span class="kw">{wyniki}</span>' if wyniki else ""
    k = (f'<button type="button" class="kafel hokej" data-k="hokej" aria-expanded="false">'
         f'<span class="kn">🏒 Hokej · NHL</span><span class="ile">★ {len(ze)}</span>'
         f'<span class="km">{odmiana(len(ze), "smaczek", "smaczki", "smaczków").split(" ", 1)[1]} · '
         f'{mecze(len(dnia))}</span>'
         + (f'<span class="kd">{dlugie} z długą historią</span>' if dlugie else "") + wyniki + "</button>")
    gdzie = ("Wyniki z nocy po tym dniu; przy smaczkach ✔ seria utrzymała się, ✘ padła." if minal else
             "Mecze grane w nocy po tym dniu – godziny polskie.")
    licz = odmiana(len(ze), "mecz ze smaczkiem", "mecze ze smaczkami", "meczów ze smaczkami") \
        + (f" · ★{dlugie}" if dlugie else "")
    if minal and ze:
        ok, zle = bilans(ze)
        licz += f" · ✔{ok} ✘{zle}"
    bez = len(dnia) - len(ze)
    if ze:
        liga = (f'<details class="liga" open><summary><span>NHL</span><span class="lic">{e(licz)}</span></summary>'
                + "".join(karta(p) for p in ze)
                + (f'<p class="legenda">Bez serii: {mecze(bez)}.</p>' if bez else "") + "</details>")
    else:
        liga = f'<div class="liga pusta"><span>NHL</span><span class="lic">brak smaczków ({mecze(len(dnia))})</span></div>'
    panel = (f'<div class="kraj" data-k="hokej" hidden><p class="podsum">{gdzie} Tylko sezon zasadniczy; '
             '„w 60 min” = w regulaminowym czasie (dogrywka i karne to remis po 60 min).</p>' + liga + "</div>")
    return k, panel


def dane_html(hokej):
    """Pozycja do sekcji „Skąd dane”."""
    if hokej is None:
        return ""
    txt = (f"<b>Hokej (NHL):</b> oficjalne API NHL (api-web.nhle.com) – {hokej.liczba:,} meczów sezonu zasadniczego "
           f"od {hokej.pierwszy:%d.%m.%Y} do {hokej.koniec:%d.%m.%Y} (pełna historia od 1917/18; drużyny przeniesione "
           "do innego miasta liczone razem, np. Quebec → Colorado). Mecz jest pod datą amerykańską – w Polsce gra się "
           "w nocy. Serie jak w piłce: tylko mecze tej pary, wszystkie albo u gospodarza.").replace(",", "\u00a0")
    n, ok, od = hokej.skut or (0, 0, 0)
    if n:
        txt += (f" Typ najdłuższej serii trafiał w {100 * ok / n:.0f}% z {n:,} meczów od sezonu {od}/{(od + 1) % 100:02d} "
                "– bez kursów nie wiadomo, czy to się opłaca (serię ma zwykle lepsza drużyna, z niskim kursem)."
                ).replace(",", "\u00a0")
    return txt
