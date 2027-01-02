"""Inne sporty (hokej NHL, koszykówka NBA): wspólny silnik serii par i pasek sportu na stronie.

Serie liczone są tylko z meczów tej pary, w dwóch układach (jak w piłce): mecze u gospodarza z tym rywalem i wszystkie
mecze pary. Każdy sport opisuje `Sport`: jakie zdania o drużynie i o meczu są liczone, jak sprawdzić typ na wyniku,
jak opisać serię po polsku. Mecze są pod datą amerykańską (gra się w nocy czasu polskiego), godziny na kartach – polskie.
"""
import datetime as dt
import html
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable

from . import config as C
from . import tabele
from .rules import mecze, odmiana

e = html.escape
DNI = ["pn", "wt", "śr", "czw", "pt", "sob", "nd"]


@dataclass(frozen=True)
class Sport:
    kod: str                    # "hokej" / "kosz" – klucz kafelka (data-k) i klasa CSS
    ikona: str
    nazwa: str                  # na pasku, np. "Hokej"
    liga: str                   # "NHL" / "NBA"
    zdania_druzyny: dict        # zdanie -> (typ, gdy drużyna gra u siebie, typ na wyjeździe), np. {"W": ("1", "2")}
    zdania_meczu: dict          # zdanie -> typ, np. {"X60": "X"}
    trafiony: Callable          # (typ, punkty gospodarza, punkty gościa, koniec) -> bool
    tekst: Callable             # (zdanie, układ, n, czy drużyna gospodarza|None, h, v, data startu) -> opis serii
    opis_typu: dict             # typ -> opis z {h}/{v}
    krotko: dict                # typ -> etykieta przy smaczku
    min_seria: int
    min_rzadkosc: float
    prog_dnia: float            # ★ długa historia
    maks_faktow: int
    skutecznosc_od: int
    uwaga: str                  # dopisek w panelu sportu (zasady liczenia)
    min_seria_zdania: dict = field(default_factory=dict)  # wyjątki od min_seria, np. {"O": 8}
    dogrywki: dict = field(default_factory=dict)          # koniec meczu -> dopisek przy wyniku, np. {"OT": " d."}
    opoznienie: str = ""        # kiedy źródło dopisuje wyniki (przy meczach czekających na wynik)
    sezon_w_roku: bool = False  # sezon w jednym roku kalendarzowym (MLB), a nie przez dwa (2024/25)
    rodzaj_tabeli: str = "proc"  # tabela ligi (tabele.py): "nhl" – punkty 2/1/0, "proc" – odsetek wygranych
    gole: str = "Punkty"        # jak nazywać zdobyte/stracone w tabeli (Gole, Punkty, Runy)
    zakres: str = "Tylko sezon zasadniczy."  # dopisek pod „Ostatnie mecze tej pary”


@dataclass
class Mecz:
    data: dt.date              # data meczu w USA (dzień meczowy)
    start: dt.datetime | None  # początek w czasie polskim
    sezon: int
    dom: object                # franczyza gospodarza
    gosc: object
    h: str                     # nazwy (aktualne nazwy franczyz)
    v: str
    wynik: tuple | None = None  # (punkty gospodarza, punkty gościa, koniec: "REG"/"OT"/…) – mecz rozegrany
    id: str = ""               # identyfikator meczu w źródle (NHL, MLB, NFL) – do sprawdzania, czy są nowe wyniki
    kursy: dict | None = None  # kursy dziesiętne bukmacherów na zwycięzcę {"1": 1.45, "2": 2.80} (NFL), jeśli są


@dataclass
class Fakt:
    tekst: str
    typ: str
    n: int              # długość serii
    rzadkosc: float
    waga: float
    od: dt.date
    uklad: str          # "u" – mecze u gospodarza, "h2h" – wszystkie mecze pary
    rodzina: tuple      # ten sam układ i drużyna – pokazujemy tylko najmocniejszą serię


@dataclass
class Pozycja:
    mecz: Mecz
    fakty: list
    sport: Sport
    ostatnie: list = field(default_factory=list)  # ostatnie mecze pary (Mecz), od najnowszego

    @property
    def waga(self):
        return self.fakty[0].waga if self.fakty else 0

    @property
    def dluga_historia(self):
        return self.waga >= self.sport.prog_dnia

    @property
    def ostateczny(self):
        """Typ najdłuższej serii; przy równej długości – rzadszej (kursów nie ma)."""
        return max(self.fakty, key=lambda f: (f.n, f.rzadkosc)) if self.fakty else None

    @property
    def rezultat(self):
        return self.mecz.wynik

    @property
    def czeka(self):
        return self.mecz.wynik is None and self.mecz.data < dt.date.today()

    def trafiony(self, typ):
        return self.sport.trafiony(typ, *self.mecz.wynik)


def szanse(sport, gry):
    """Odsetki zdarzeń w sezonach (do rzadkości serii): {sezon: {zdanie|strona: p}}; mało meczów – z poprzednim."""
    licz = defaultdict(Counter)
    for m in gry:
        if m.wynik is None:
            continue
        c = licz[m.sezon]
        c["n"] += 1
        for z, (td, tg) in sport.zdania_druzyny.items():
            c[z + "|D"] += sport.trafiony(td, *m.wynik)
            c[z + "|G"] += sport.trafiony(tg, *m.wynik)
        for z, t in sport.zdania_meczu.items():
            c[z] += sport.trafiony(t, *m.wynik)
    out, poprz = {}, None
    klucze = [z + s for z in sport.zdania_druzyny for s in ("|D", "|G")] + list(sport.zdania_meczu)
    for s in sorted(licz):
        c = licz[s]
        if c["n"] < 200 and poprz is not None:
            c = c + licz[poprz]
        p = {k: min(max(c.get(k, 0) / c["n"], 0.01), 0.99) for k in klucze}
        for z in sport.zdania_druzyny:  # w układzie h2h drużyna gra raz u siebie, raz na wyjeździe
            p[z + "|P"] = (p[z + "|D"] + p[z + "|G"]) / 2
        out[s] = p
        poprz = s
    return out


class Serie:
    """Serie par liczone chronologicznie; fakty(m) – smaczki przed meczem m (z historii sprzed niego)."""

    def __init__(self, sport, szanse_sezonow):
        self.sport = sport
        self.szanse = szanse_sezonow
        self.stan = {}                 # klucz serii -> [długość, rzadkość, data startu]
        self.pary = defaultdict(list)  # para -> mecze (od najstarszego)

    def _p(self, sezon, klucz):
        if not self.szanse:
            return 0.5
        s = sezon if sezon in self.szanse else max([x for x in self.szanse if x <= sezon] or [min(self.szanse)])
        return self.szanse[s].get(klucz, 0.5)

    def _klucze(self, m):
        """(klucz stanu, zdanie, układ, czy dotyczy gospodarza|None, klucz szansy)."""
        para = tuple(sorted((m.dom, m.gosc), key=str))
        out = []
        for z in self.sport.zdania_druzyny:
            out.append((("u", m.dom, m.gosc, z, m.dom), z, "u", True, z + "|D"))
            out.append((("u", m.dom, m.gosc, z, m.gosc), z, "u", False, z + "|G"))
            out.append((("h2h", para, z, m.dom), z, "h2h", True, z + "|P"))
            out.append((("h2h", para, z, m.gosc), z, "h2h", False, z + "|P"))
        for z in self.sport.zdania_meczu:
            out.append((("u", m.dom, m.gosc, z), z, "u", None, z))
            out.append((("h2h", para, z), z, "h2h", None, z))
        return out

    def _typ(self, z, dom):
        return self.sport.zdania_meczu[z] if dom is None else self.sport.zdania_druzyny[z][0 if dom else 1]

    def fakty(self, m):
        sp, out = self.sport, []
        for klucz, z, uklad, dom, _ in self._klucze(m):
            st = self.stan.get(klucz)
            if not st:
                continue
            n, rz, od = st
            if n < sp.min_seria_zdania.get(z, sp.min_seria) or rz < sp.min_rzadkosc:
                continue
            lata = min((m.data - od).days / 365.25, C.MAKS_LAT_BONUSU)
            waga = C.WAGA_RZADKOSCI * rz + C.BONUS_ZA_ROK * lata
            rodzina = (uklad, "mecz" if dom is None else dom, z if dom is None else "druzyna")
            out.append(Fakt(sp.tekst(z, uklad, n, dom, m.h, m.v, od), self._typ(z, dom), n, rz, waga, od, uklad,
                            rodzina))
        najl = {}
        for f in out:  # ta sama drużyna w tym samym układzie: tylko najmocniejsza seria (np. 1 zamiast 1X)
            if f.rodzina not in najl or (f.rzadkosc, f.n) > (najl[f.rodzina].rzadkosc, najl[f.rodzina].n):
                najl[f.rodzina] = f
        return sorted(najl.values(), key=lambda f: -f.waga)

    def ostatnie(self, m, ile=10):
        return self.pary[tuple(sorted((m.dom, m.gosc), key=str))][-ile:][::-1]

    def dodaj(self, m):
        if m.wynik is None:
            return
        for klucz, z, uklad, dom, kp in self._klucze(m):
            if self.sport.trafiony(self._typ(z, dom), *m.wynik):
                st = self.stan.get(klucz)
                lg = -math.log10(self._p(m.sezon, kp))
                if st:
                    st[0] += 1
                    st[1] += lg
                else:
                    self.stan[klucz] = [1, lg, m.data]
            else:
                self.stan.pop(klucz, None)
        self.pary[tuple(sorted((m.dom, m.gosc), key=str))].append(m)


@dataclass
class Wynik:
    """Dane sportu dla strony: pozycje (mecze z okna dni) i skuteczność typu najdłuższej serii na historii."""
    sport: Sport
    pozycje: list
    liczba: int = 0            # rozegranych meczów w danych
    pierwszy: dt.date | None = None
    koniec: dt.date | None = None
    skut: tuple | None = None  # (meczów, trafionych, od sezonu)
    zwrot: tuple | None = None  # (meczów z kursem, zysk w stawkach, od sezonu) – gra za 1 na typ najdłuższej serii
    zrodlo: str = ""           # opis źródła do „Skąd dane” (HTML)
    tabela: dict | None = None  # tabela bieżącego sezonu (tabele.py) – panel „📊 Tabela i statystyki”

    def dnia(self, dzien):
        return [p for p in self.pozycje if p.mecz.data == dzien]

    @property
    def dni(self):
        return {p.mecz.data for p in self.pozycje}


def policz(sport, gry, od, do):
    """Pozycje meczów od..do (minione – smaczki sprzed meczu i wynik) i skuteczność ostatecznego typu na historii."""
    s = Serie(sport, szanse(sport, gry))
    poz, n_skut, ok_skut, n_kurs, zysk, od_kurs = [], 0, 0, 0, 0.0, None
    for m in gry:
        w_oknie = od <= m.data <= do
        do_skut = m.wynik is not None and m.sezon >= sport.skutecznosc_od and m.data < od
        if w_oknie or do_skut:
            f = s.fakty(m)
            if w_oknie:
                poz.append(Pozycja(m, f, sport, s.ostatnie(m)))
            if do_skut and f:
                t = max(f, key=lambda x: (x.n, x.rzadkosc))
                n_skut += 1
                traf = sport.trafiony(t.typ, *m.wynik)
                ok_skut += traf
                k = (m.kursy or {}).get(t.typ)
                if k:  # zwrot przy grze za 1 na typ najdłuższej serii po kursie bukmachera
                    n_kurs += 1
                    zysk += (k - 1) if traf else -1
                    od_kurs = od_kurs or m.sezon
        s.dodaj(m)
    rozegrane = [m for m in gry if m.wynik]
    return Wynik(sport, poz, len(rozegrane), rozegrane[0].data if rozegrane else None,
                 rozegrane[-1].data if rozegrane else None, (n_skut, ok_skut, sport.skutecznosc_od),
                 zwrot=(n_kurs, zysk, od_kurs) if n_kurs else None, tabela=tabele.sport(sport, gry, _sezon))


# ---------- strona ----------

def _wynik_txt(sport, w):
    h, a, k = w
    return f"{h}:{a}" + sport.dogrywki.get(k, "")


def _godzina(m):
    """(godzina polska do wyświetlenia, klucz sortowania): mecz po północy – z dniem tygodnia i kluczem 24:00+."""
    if not m.start:
        return "", "99:99"
    if m.start.date() > m.data:
        return f"{DNI[m.start.weekday()]} {m.start:%H:%M}", f"{24 + m.start.hour:02d}:{m.start.minute:02d}"
    return f"{m.start:%H:%M}", f"{m.start:%H:%M}"


def _znak(p, typ, tak="✔ utrzymała się", nie="✘ padła"):
    if not p.rezultat:
        return ""
    return f' <span class="wyn ok">{tak}</span>' if p.trafiony(typ) else f' <span class="wyn zle">{nie}</span>'


def _ostatnie_html(p):
    if not p.ostatnie:
        return ""
    sp = p.sport
    wiersze = "".join(
        f'<tr><td>{o.data:%d.%m.%Y}</td><td>{e(o.h)} – {e(o.v)}</td><td class="c">{_wynik_txt(sp, o.wynik)}</td></tr>'
        for o in p.ostatnie)
    dogr = ", ".join(f"{v.strip()} – {opis}" for k, v in sp.dogrywki.items()
                     for opis in [{"OT": "po dogrywce", "SO": "po karnych"}.get(k, "")] if opis)
    return (f'<details><summary>Ostatnie mecze tej pary ({len(p.ostatnie)})</summary>'
            f'<table><thead><tr><th>data</th><th>mecz</th><th class="c">wynik</th></tr></thead>'
            f'<tbody>{wiersze}</tbody></table><p class="legenda">{e(dogr) + ". " if dogr else ""}'
            f'{e(sp.zakres)}</p></details>')


def karta(p):
    m, sp = p.mecz, p.sport
    godz, klucz = _godzina(m)
    gw = '<span class="badge">★ długa historia</span>' if p.dluga_historia else ""
    serce = '<button type="button" class="ulub" aria-pressed="false" aria-label="Dodaj do ulubionych">♡</button>'
    mocny = ' class="mocny"'
    fakty = "".join(f'<li{mocny if f.waga >= sp.prog_dnia else ""}>{e(f.tekst)} '
                    f'<span class="tag">{e(sp.krotko[f.typ])}</span>{_znak(p, f.typ)}</li>'
                    for f in p.fakty[:sp.maks_faktow])
    t = p.ostateczny
    typ = ""
    if t:
        opis = sp.opis_typu[t.typ].format(h=m.h, v=m.v)
        kurs = (m.kursy or {}).get(t.typ)
        if kurs:
            opis += f" · kurs {kurs:.2f}"
        typ = (f'<div class="typy"><b>Typ meczu (najdłuższa seria – {mecze(t.n)})</b>'
               f'<div>{e(opis)}{_znak(p, t.typ, "✔ trafiony", "✘ nietrafiony")}</div></div>')
    rez = ""
    if p.rezultat:  # wynik i od razu werdykt: typ meczu (najdłuższa seria) siadł albo padł
        rez = (f' <span class="rez">{_wynik_txt(sp, p.rezultat)}</span>'
               + (_znak(p, t.typ, "✔ siadło", "✘ padło") if t else ""))
    if p.czeka:
        rez = ' <span class="rez czeka">⏳ czeka na wynik</span>'
    return (f'<div class="card{" star" if p.dluga_historia else ""}" data-ul="{e(f"{m.data.isoformat()}|{m.h}|{m.v}")}" '
            f'data-g="{klucz}"><div class="top"><span class="chip">{e(sp.liga)}</span><span>{e(godz)}</span>{gw}{serce}'
            f'</div><div class="teams">{e(m.h)} – {e(m.v)}{rez}</div>'
            f'<ul>{fakty}</ul>{typ}{_ostatnie_html(p)}{tabele.html(sp.kod)}</div>')


def bilans(pozycje):
    """(serie utrzymane, serie przerwane) w rozegranych meczach."""
    ok = zle = 0
    for p in pozycje:
        if p.rezultat:
            for f in p.fakty[:p.sport.maks_faktow]:
                w = p.trafiony(f.typ)
                ok, zle = ok + w, zle + (not w)
    return ok, zle


def sprawdzenie(wynik, dzien):
    """Miniony dzień: (serie utrzymane, serie przerwane, trafione typy meczów, rozstrzygnięte typy, czekające mecze)."""
    ze = [p for p in wynik.dnia(dzien) if p.fakty]
    ok, zle = bilans(ze)
    typy = [p.trafiony(p.ostateczny.typ) for p in ze if p.rezultat]
    return ok, zle, sum(typy), len(typy), sum(1 for p in ze if p.rezultat is None)


def linia_dnia(wynik, dzien):
    """Jedna linia do podsumowania minionego dnia (nad kafelkami): jak sprawdziły się smaczki sportu; None – brak."""
    ok, zle, traf, typy, czeka = sprawdzenie(wynik, dzien)
    if not (ok or zle or czeka):
        return None
    sp = wynik.sport
    czesci = []
    if ok or zle:
        czesci.append(f'serie <span class="ok">✔ utrzymało się {ok}</span> · <span class="zle">✘ padło {zle}</span>')
        czesci.append(f"typy meczów: trafione {traf} z {typy}")
    if czeka:
        czesci.append(f"⏳ {mecze(czeka)} czeka na wynik")
    return f"{sp.ikona} {e(sp.liga)}: " + " · ".join(czesci)


def _sprawdzenie_html(wynik, dzien):
    """Panel minionego dnia: podsumowanie i listy – które serie przetrwały, a które padły (po wynikach z nocy)."""
    sp = wynik.sport
    ok, zle, traf, typy, czeka = sprawdzenie(wynik, dzien)
    trwa, padla, czekaja = [], [], []
    for p in sorted((p for p in wynik.dnia(dzien) if p.fakty), key=lambda p: -p.waga):
        m = p.mecz
        if p.rezultat is None:
            czekaja.append(f"{m.h} – {m.v}")
            continue
        mecz = f"<b>{e(m.h)} – {e(m.v)} {_wynik_txt(sp, p.rezultat)}</b>"
        for f in p.fakty[:sp.maks_faktow]:
            if p.trafiony(f.typ):
                trwa.append(f'<li>{mecz}<br>{e(f.tekst)} → <span class="ok">trwa, teraz {f.n + 1}</span></li>')
            else:
                padla.append(f'<li>{mecz}<br>{e(f.tekst)} → <span class="zle">przerwana</span></li>')
    czesci = []
    if ok or zle:
        czesci.append(f'serie: <span class="ok">✔ utrzymało się {ok}</span> · <span class="zle">✘ padło {zle}</span>'
                      f" · typy meczów: trafione {traf} z {typy}")
    if czeka:
        czesci.append(f"⏳ {mecze(czeka)} czeka na wynik" + (f" ({e(sp.opoznienie)})" if sp.opoznienie else ""))
    out = ('<p class="podsum minal">' + ("Rozegrane – " if (ok or zle) else "") + " · ".join(czesci)
           + ". Smaczki sprzed meczu.</p>")
    if trwa:
        out += f'<p class="spr-n ok">✔ Przetrwały ({len(trwa)})</p><ul class="spr">{"".join(trwa)}</ul>'
    if padla:
        out += f'<p class="spr-n zle">✘ Padły ({len(padla)})</p><ul class="spr">{"".join(padla)}</ul>'
    if czekaja:
        out += f'<p class="legenda">⏳ Czekają na wynik: {e(", ".join(czekaja))}.</p>'
    return out


DNI_TYG = ("pn", "wt", "śr", "czw", "pt", "sob", "nd")


def _pusty(wynik, dzien):
    """Pasek sportu w dniu bez jego meczów: odsyła do najbliższego dnia z meczami (kliknięcie – przejście do tego dnia),
    a poza sezonem (MLB zimą) – „przerwa między sezonami”."""
    sp = wynik.sport
    nazwa = f"{sp.ikona} {sp.nazwa} · {sp.liga}"
    dalej = sorted(d for d in wynik.dni if d > dzien)
    if dalej:
        d = dalej[0]
        return (f'<button type="button" class="kafel sport {sp.kod} pusty idz" data-k="{sp.kod}" data-idz="{d.isoformat()}">'
                f'<span class="kn">{e(nazwa)}</span><span class="km">brak meczów tego dnia · najbliższe: '
                f'{DNI_TYG[d.weekday()]} {d:%d.%m} ›</span></button>')
    if wynik.koniec and (dzien - wynik.koniec).days > 20:
        opis = f"przerwa między sezonami (ostatni mecz {wynik.koniec:%d.%m.%Y})"
    else:
        opis = "brak meczów tego dnia"
    return (f'<button type="button" class="kafel sport {sp.kod} pusty" data-k="{sp.kod}" disabled>'
            f'<span class="kn">{e(nazwa)}</span><span class="km">{opis}</span></button>')


def kafel(wynik, dzien, minal):
    """(kafelek, panel) sportu w dniu: pasek na całą szerokość pod kafelkami krajów. Dzień bez meczów tego sportu
    (NFL gra głównie w niedziele, MLB – od końca marca do września) – szary pasek z najbliższym dniem z meczami."""
    sp = wynik.sport
    nazwa = f"{sp.ikona} {sp.nazwa} · {sp.liga}"
    dnia = wynik.dnia(dzien)
    if not dnia:
        return _pusty(wynik, dzien), ""
    ze = sorted([p for p in dnia if p.fakty], key=lambda p: -p.waga)
    dlugie = sum(1 for p in ze if p.dluga_historia)
    wyniki = ""
    if minal:
        ok, zle = bilans(ze)
        czeka = sum(1 for p in ze if p.czeka)
        wyniki = (f'<span class="ok">✔ {ok}</span> <span class="zle">✘ {zle}</span> serii' if (ok or zle) else "") \
            + (f" · ⏳ {czeka}" if czeka else "")
        wyniki = f'<span class="kw">{wyniki}</span>' if wyniki else ""
    k = (f'<button type="button" class="kafel sport {sp.kod}" data-k="{sp.kod}" aria-expanded="false">'
         f'<span class="kn">{e(nazwa)}</span><span class="ile">★ {len(ze)}</span>'
         f'<span class="km">{odmiana(len(ze), "smaczek", "smaczki", "smaczków").split(" ", 1)[1]} · '
         f'{mecze(len(dnia))}</span>'
         + (f'<span class="kd">{dlugie} z długą historią</span>' if dlugie else "") + wyniki + "</button>")
    gdzie = ("Wyniki z nocy po tym dniu." if minal else
             "Godziny polskie; mecz jest pod datą amerykańską, więc często gra się w nocy po tym dniu.")
    licz = odmiana(len(ze), "mecz ze smaczkiem", "mecze ze smaczkami", "meczów ze smaczkami") \
        + (f" · ★{dlugie}" if dlugie else "")
    if minal and ze:
        ok, zle = bilans(ze)
        licz += f" · ✔{ok} ✘{zle}"
    bez = len(dnia) - len(ze)
    sprawdz = _sprawdzenie_html(wynik, dzien) if minal and ze else ""
    if ze:
        # miniony dzień: na górze listy „przetrwały / padły”, karty meczów zwinięte pod nimi
        liga = (f'<details class="liga"{"" if sprawdz else " open"}><summary><span>{e(sp.liga)}</span><span class="lic">{e(licz)}</span>'
                '</summary>' + "".join(karta(p) for p in ze)
                + (f'<p class="legenda">Bez serii: {mecze(bez)}.</p>' if bez else "") + "</details>")
    else:
        liga = (f'<div class="liga pusta"><span>{e(sp.liga)}</span><span class="lic">brak smaczków '
                f'({mecze(len(dnia))})</span></div>')
    tab = tabele.html(sp.kod, "📊 Tabela ligi") if wynik.tabela else ""
    panel = (f'<div class="kraj" data-k="{sp.kod}" hidden><p class="podsum">{gdzie} {e(sp.uwaga)}</p>' + sprawdz + liga
             + tab + "</div>")
    return k, panel


def czekajace(wyniki, dzis):
    """Mecze ze smaczkami z minionych dni, które czekają na wynik – do stan.json obok strony (workflow „Czekanie na
    terminarz” sprawdza, czy źródło już je ma, i wtedy odświeża stronę)."""
    return [{"sport": w.sport.kod, "data": p.mecz.data.isoformat(), "id": p.mecz.id, "dom": p.mecz.h, "gosc": p.mecz.v}
            for w in wyniki for p in w.pozycje if p.fakty and p.rezultat is None and p.mecz.data < dzis]


def _sezon(sport, rok):
    """Sezon do opisu: przez dwa lata kalendarzowe (2024/25) albo w jednym (MLB – sezon_rok_kalendarzowy)."""
    return str(rok) if sport.sezon_w_roku else f"{rok}/{(rok + 1) % 100:02d}"


def _tys(n):
    return f"{n:,}".replace(",", "\u00a0")


def dane_html(wynik):
    """Pozycja sportu w sekcji „Skąd dane”."""
    sp = wynik.sport
    txt = (f"<b>{e(sp.nazwa)} ({e(sp.liga)}):</b> {wynik.zrodlo} – {_tys(wynik.liczba)} meczów sezonu zasadniczego "
           f"od {wynik.pierwszy:%d.%m.%Y} do {wynik.koniec:%d.%m.%Y}. Mecz jest pod datą amerykańską – w Polsce gra się "
           "zwykle wieczorem albo w nocy. Serie jak w piłce: tylko mecze tej pary, wszystkie albo u gospodarza.")
    n, ok, od = wynik.skut or (0, 0, 0)
    if n:
        txt += f" Typ najdłuższej serii trafiał w {100 * ok / n:.0f}% z {_tys(n)} meczów od sezonu {_sezon(sp, od)}"
        if wynik.zwrot:
            nk, zysk, odk = wynik.zwrot
            proc = f"{100 * zysk / nk:+.1f}".replace("-", "−").replace(".", ",")
            txt += (f"; gra za 1 na ten typ po kursach bukmacherów ({_tys(nk)} meczów od {_sezon(sp, odk)}) dała zwrot "
                    f"{proc}%.")
        else:
            txt += " – bez kursów nie wiadomo, czy to się opłaca (serię ma zwykle lepsza drużyna, z niskim kursem)."
    return txt
