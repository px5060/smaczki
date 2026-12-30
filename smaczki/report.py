"""Raporty: tekst (konsola / plik), strona HTML na telefon i treść powiadomienia."""
import datetime as dt
import html
from dataclasses import dataclass, field

import pandas as pd

from . import config as C
from . import sporty as S
from . import tabele as TB
from .rules import (TypWspolny, fmt, klucz_wyboru, kurs_typu, mecze, odmiana, przebieg_serii, rynek_typu,
                    serie_wczesniejsze, trafiony, typ_ostateczny, typy_wspolne)

DNI = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
DNI_KROTKO = ["pn", "wt", "śr", "czw", "pt", "sob", "nd"]
MIESIACE = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
            "września", "października", "listopada", "grudnia"]


@dataclass
class Pozycja:
    data: dt.datetime | None
    liga: str
    h: str
    v: str
    fakty: list
    ostatni: object = None  # ostatni mecz u gospodarza (wiersz historii) albo None
    wyniki: dict = None     # mecze do podglądu (rules.wyniki_pary)
    kursy: tuple = None     # aktualne średnie kursy (1, X, 2), jeśli są
    kraj: str = C.KRAJ_DOMYSLNY
    zakres: object = None   # rules.Zakres – zakres danych kraju (None = Anglia: pełna historia 4 poziomów)
    stawki: object = None   # odsetki wyników sezonów (rules.stawki_sezonow) – do wcześniejszych serii pary
    rezultat: tuple = None  # wynik rozegranego meczu (gole gospodarza, gole gościa) – widok minionych dni
    czeka: bool = False     # miniony mecz, którego wyniku źródło jeszcze nie dopisało
    _wcz: dict = field(default_factory=dict, repr=False, compare=False)

    def mecze_ukladu(self, uklad):
        """Mecze pary chronologicznie: "u" – u gospodarza, "h2h" – wszystkie (u siebie i na wyjeździe)."""
        if not self.wyniki:
            return None
        u, rew = self.wyniki["u_gosp"], self.wyniki["rewanze"]
        return u.iloc[::-1] if uklad == "u" else pd.concat([u, rew]).sort_values("Date", kind="stable")

    def wczesniejsze(self, uklad):
        """Przerwane serie pary każdego rodzaju, które spełniały próg smaczka (rules.serie_wczesniejsze)."""
        if uklad not in self._wcz:
            df = self.mecze_ukladu(uklad)
            st = self.stawki if self.stawki is not None else pd.DataFrame(columns=["1", "X", "2", "O", "B"], dtype=float)
            self._wcz[uklad] = [] if df is None else serie_wczesniejsze(df, self.h, self.v, st, uklad)
        return self._wcz[uklad]

    @property
    def waga(self):
        return self.fakty[0].waga if self.fakty else 0

    @property
    def dluga_historia(self):
        return self.waga >= C.PROG_DNIA

    @property
    def ma_serie(self):
        """Czy w meczu jest jakaś seria (1X2, under/over, obie strzelą, dokładny wynik) – tylko takie pokazujemy."""
        return any(f.typ for f in self.fakty)

    @property
    def wspolne(self):
        return typy_wspolne(self.fakty)

    @property
    def ostateczny(self):
        return typ_ostateczny(self.fakty, self.kursy)

    @property
    def dzien(self):
        return self.data.date() if self.data else None


def termin(d):
    if d is None:
        return ""
    s = f"{DNI_KROTKO[d.weekday()]} {d:%d.%m.%Y}"
    return s + (f" {d:%H:%M}" if (d.hour, d.minute) != (0, 0) else "")


def naglowek_dnia(dzien, dzis):
    nazwa = f"{DNI[dzien.weekday()]} {dzien.day} {MIESIACE[dzien.month - 1]}"
    if dzien == dzis:
        return f"Dziś · {nazwa}"
    if dzien == dzis - dt.timedelta(days=1):
        return f"Wczoraj · {nazwa}"
    if dzien == dzis + dt.timedelta(days=1):
        return f"Jutro · {nazwa}"
    return nazwa[0].upper() + nazwa[1:]


def _sezony(lista):
    return ", ".join(f"{s}/{(s + 1) % 100:02d}" for s in lista)


def _opis_zakresu(p):
    return p.zakres.opis if p.zakres is not None else ""


def _ostatni_txt(p):
    if p.ostatni is None:
        if _opis_zakresu(p):
            return f"{p.v} nie grał u {p.h} w danych ({_opis_zakresu(p)})"
        return f"{p.v} jeszcze nie grał ligowo u {p.h}"
    r = p.ostatni
    return f"ostatni mecz u {p.h}: {fmt(r.Date)}, {r.hgoal}:{r.vgoal}"


def _podsumowanie(pozycje):
    ze = sum(1 for p in pozycje if p.ma_serie)
    dlugie = sum(1 for p in pozycje if p.dluga_historia)
    return (f"Meczów w terminarzu: {len(pozycje)}, z seriami (pokazane): {ze}, z długą historią (★): {dlugie}. "
            "Mecze bez żadnej serii nie są pokazywane.")


OPIS_TYPU = {"1": "wygra gospodarz", "X": "remis", "2": "wygra gość",
             "1X": "gospodarz nie przegra", "X2": "gość nie przegra", "12": "nie będzie remisu",
             "O2.5": "powyżej 2.5 bramki", "U2.5": "poniżej 2.5 bramki",
             "BTTS": "obie drużyny strzelą", "noBTTS": "co najmniej jedna nie strzeli"}
NAZWA_TYPU = {"O2.5": "Over 2.5", "U2.5": "Under 2.5", "BTTS": "BTTS tak", "noBTTS": "BTTS nie"}


def nazwa_typu(typ):
    if typ.startswith("S"):
        return f"dokładny wynik {typ[1:]}"
    return f"{NAZWA_TYPU.get(typ, typ)} ({OPIS_TYPU[typ]})"


def _procent(x):
    return f"{x * 100:+.0f}%".replace("-", "−")


RYNEK = {"1X2": "1X2", "gole": "Gole", "BTTS": "Obie strzelą", "wynik": "Wynik"}


def _krotko(typ):
    return f"wynik {typ[1:]}" if typ.startswith("S") else NAZWA_TYPU.get(typ, typ)


def typ_tekst(t, p, skut):
    """Typ meczu na rynku t (TypWspolny) z kursem i wynikiem takiego typu w przeszłości."""
    rynek = RYNEK[t.rynek]
    if t.typ is None:
        return f"{rynek}: serie się wykluczają ({', '.join(_krotko(x) for x in t.skladowe)}) – bez typu"
    czesci = [f"{rynek}: {nazwa_typu(t.typ)}"]
    if len(t.skladowe) > 1:
        rozne = list(dict.fromkeys(t.skladowe))
        czesci[0] += (f" – część wspólna serii {', '.join(_krotko(x) for x in rozne)}" if len(rozne) > 1
                      else f" – zgodny z {odmiana(len(t.skladowe), 'serią', 'seriami', 'seriami')}")
    k = kurs_typu(p.kursy, t.typ)
    if k:
        czesci.append(f"kurs ok. {k:.2f}")
    st = ((skut or {}).get("reguly") or {}).get(t.regula) if t.regula else None  # typ z jednej serii
    st = st or ((skut or {}).get("wspolne") or {}).get(t.klucz)
    if st and st.get("typow", 0) >= 30:
        typow = odmiana(st["typow"], "typ", "typy", "typów").replace(str(st["typow"]), _tys(st["typow"]), 1)
        if st.get("zwrot") is not None:
            wynik = f"zwrot {_procent(st['zwrot'])}"
        else:
            wynik = f"przeciętnie {st['przecietnie'] * 100:.0f}%, brak kursów w danych"
        czesci.append(f"w przeszłości {st['trafione'] * 100:.0f}% trafień, {wynik} ({typow} od {skut['okres'][:7]})")
    return " · ".join(czesci)


def ostateczny_tekst(p, skut):
    """Jeden typ na mecz: typ najdłuższej serii (potem najwyższy kurs) z kursem i wynikiem w przeszłości."""
    t = p.ostateczny
    if t is None:
        return ""
    czesci = [f"OSTATECZNY TYP: {nazwa_typu(t.typ)}"]
    czesci += [c for c in typ_tekst(t, p, skut).split(" · ")[1:]]
    return " · ".join(czesci)


def predykcja(pozycje, dzien=None):
    """Jedna ostateczna predykcja: mecz z najdłuższą serią, przy równej długości – z najwyższym kursem
    (opcjonalnie tylko z danego dnia). Zwraca (Pozycja, TypWspolny, Fakt – najdłuższa seria za typem) albo None."""
    kandydaci = []
    for p in pozycje:
        if dzien is not None and p.dzien != dzien:
            continue
        t = p.ostateczny
        if t is None:
            continue
        seria = t.fakt or max((f for f in p.fakty if f.typ and rynek_typu(f.typ) == t.rynek), key=lambda f: (f.n, f.waga))
        kandydaci.append((klucz_wyboru(t, p.kursy), p, t, seria))
    if not kandydaci:
        return None
    _, p, t, seria = max(kandydaci, key=lambda x: x[0])
    return p, t, seria


def typy_dnia(pozycje):
    """Ostateczne typy wszystkich meczów z serią: [(Pozycja, TypWspolny)] od najdłuższej serii
    (przy równej długości – od najwyższego kursu). Pierwszy = ostateczna predykcja dnia."""
    out = [(p, p.ostateczny) for p in pozycje if p.ostateczny is not None]
    return sorted(out, key=lambda x: klucz_wyboru(x[1], x[0].kursy), reverse=True)


def typ_linia(p, t):
    """Krótka linia typu meczu, np. „21:00 Derby County – Bolton Wanderers: 1X · kurs 1.52 · seria 16 meczów”."""
    godz = f"{p.data:%H:%M} " if p.data and (p.data.hour, p.data.minute) != (0, 0) else ""
    k = kurs_typu(p.kursy, t.typ)
    return (f"{godz}{p.h} – {p.v}: {_krotko(t.typ)}" + (f" · kurs {k:.2f}" if k else "")
            + f" · seria {mecze(t.najdluzsza)}")


def predykcja_tekst(pr, skut):
    """(nagłówek meczu, typ z kursem i historią, uzasadnienie)."""
    p, t, seria = pr
    nag = " ".join(x for x in [f"[{p.liga}]" if p.liga else "", termin(p.data), f"{p.h} – {p.v}"] if x)
    typ = ostateczny_tekst(p, skut).replace("OSTATECZNY TYP: ", "")
    st = (skut or {}).get("typ_dnia")
    hist = ""
    if st and st.get("zwrot") is not None:
        hist = (f"Taka predykcja (typ dnia z najdłuższej serii) w przeszłości: {st['trafione'] * 100:.0f}% trafień, "
                f"zwrot {_procent(st['zwrot'])} ({_tys(st['typow'])} dni od {skut['okres'][:7]}).")
    return nag, typ, f"Najdłuższa seria ({mecze(seria.n)}): {seria.tekst}", hist


def ostrzezenia(info):
    """Linie ostrzeżeń do nagłówka raportu."""
    out = []
    if info["tylko_archiwum"]:
        out.append(f"UWAGA: brak danych bieżących – historia kończy się {fmt(info['koniec'])}. "
                   "Sprawdź ręcznie mecze tych drużyn z ostatnich sezonów – passa mogła się przerwać.")
    out += info["ostrzezenia"]
    niedop = info["niedopasowane"]
    if isinstance(niedop, (set, list)):  # starszy format: same nazwy (Anglia)
        niedop = {("Anglia", "england"): {n: [] for n in niedop}} if niedop else {}
    for (nazwa, kraj), nazwy in niedop.items():
        lista = "; ".join(n + (f" (najbliższe: {', '.join(k)})" if k else "") for n, k in nazwy.items())
        out.append(f"Nazwy bez dopasowania w archiwum – {nazwa} (dopisz alias w smaczki/aliasy/{kraj}.json, "
                   f"jeśli to znany klub): {lista}")
    return out


def _kraje(info):
    """Kraje z raportu: [{"kraj", "nazwa", "ligi": [StanLigi]…}] (zgodność wstecz: sama Anglia)."""
    if info.get("kraje"):
        return info["kraje"]
    from .data_loader import StanLigi
    return [{"kraj": C.KRAJ_DOMYSLNY, "nazwa": C.KRAJE[C.KRAJ_DOMYSLNY].nazwa,
             "ligi": [StanLigi(k, n, t) for k, (n, t, _) in C.LIGI.items()]}]


def grupy(pozycje, info, puste_ligi=False):
    """Mecze pogrupowane po kraju i lidze (kolejność z config, w lidze od najciekawszego):
    [(kraj, [(nazwa ligi, [Pozycja])])]. puste_ligi – także ligi bez meczów."""
    out = []
    znane = set()
    for k in _kraje(info):
        mecze_kraju = [p for p in pozycje if p.kraj == k["kraj"]]
        znane.add(k["kraj"])
        nazwy = [st.nazwa for st in k["ligi"]]
        ligi = [(n, sorted([p for p in mecze_kraju if p.liga == n], key=lambda p: -p.waga)) for n in nazwy]
        inne = [p for p in mecze_kraju if p.liga not in nazwy]
        if inne:
            ligi.append(("Inne mecze", sorted(inne, key=lambda p: -p.waga)))
        ligi = [(n, m) for n, m in ligi if m or puste_ligi]
        if mecze_kraju or puste_ligi:
            out.append((k, ligi))
    reszta = [p for p in pozycje if p.kraj not in znane]
    if reszta:
        out.append(({"kraj": "", "nazwa": "Inne"}, [("Inne mecze", sorted(reszta, key=lambda p: -p.waga))]))
    return out


def stan_lig_txt(info):
    """Raport per liga: ostatni mecz w historii, dopisane mecze, ostrzeżenie o niezamkniętej luce."""
    linie = []
    for k in info.get("kraje") or []:
        for st in k["ligi"]:
            if st.koniec is None:
                continue
            linia = f"  {k['nazwa']} – {st.nazwa}: historia do {fmt(st.koniec)}"
            if st.dopisane:
                linia += f" · dopisano {st.dopisane} meczów ze źródła bieżącego"
            if st.ostrzezenie:
                linia += f" · UWAGA: {st.ostrzezenie}"
            linie.append(linia)
    return (["Stan danych per liga:"] + linie) if linie else []


def _mecz_txt(p, info):
    gw = "  ★" if p.dluga_historia else ""
    nag = " ".join(x for x in [f"[{p.liga}]" if p.liga else "", termin(p.data)] if x)
    linie = [f"{nag}  {p.h} – {p.v}{gw}" if nag else f"{p.h} – {p.v}{gw}", f"   ({_ostatni_txt(p)})"]
    for f in p.fakty[:C.MAKS_FAKTOW]:
        linie.append(f"   • {f.tekst}" + (f"  [{_krotko(f.typ)}]" if f.typ else ""))
    for t in p.wspolne:
        linie.append(f"   ⇒ Typ meczu – {typ_tekst(t, p, info.get('skutecznosc'))}")
    ost = ostateczny_tekst(p, info.get("skutecznosc"))
    if ost:
        linie.append(f"   ★ {ost}")
    return linie + [""]


def _predykcja_txt(pr, skut, tytul):
    nag, typ, why, hist = predykcja_tekst(pr, skut)
    return (["=" * 60, f"{tytul}: {nag}", f"   {typ}", f"   {why}"] + ([f"   {hist}"] if hist else [])
            + ["=" * 60, ""])


def _grupy_txt(pozycje, info, wszystkie):
    """Mecze pogrupowane po kraju i lidze, w grupie od najciekawszego."""
    linie = []
    wiele = len(_kraje(info)) > 1
    for k, ligi in grupy(pozycje, info):
        blok = []
        for nazwa, mecze_ligi in ligi:
            pokazane = [p for p in mecze_ligi if p.ma_serie or wszystkie]
            if pokazane:
                blok += [f"· {nazwa} ·", ""] + [x for p in pokazane for x in _mecz_txt(p, info)]
        if blok:
            linie += ([f"== {k['nazwa']} ==", ""] if wiele else []) + blok
    return linie


def raport_txt(pozycje, info, tytul, wszystkie=False, po_dniach=False):
    """Raport tekstowy pogrupowany po kraju i lidze (w grupie od najciekawszego). po_dniach: dzień po dniu
    i ostateczna predykcja każdego dnia; inaczej: jedna ostateczna predykcja na końcu."""
    skut = info.get("skutecznosc")
    linie = [f"{tytul}  (historia ligowa do {fmt(info['koniec'])}; {info['zrodlo']})"]
    if info.get("uzupelnione"):
        linie.append(f"Sezon {_sezony(info['uzupelnione'])} – brak w archiwum, uzupełniony z {info['zrodlo_biezace']}.")
    for k in info.get("kraje") or []:
        if len(info["kraje"]) > 1 and k.get("uzupelnione"):
            linie.append(f"{k['nazwa']}: sezon {_sezony(k['uzupelnione'])} – brak w archiwum, uzupełniony z "
                         f"{info['zrodlo_biezace']}.")
    linie += ostrzezenia(info)
    linie += stan_lig_txt(info)
    linie.append("")
    if po_dniach:
        for dzien in sorted({p.dzien for p in pozycje}, key=lambda d: d or dt.date.max):
            dnia = sorted([p for p in pozycje if p.dzien == dzien], key=lambda p: -p.waga)
            linie += [f"--- {DNI[dzien.weekday()]} {dzien:%d.%m.%Y} ---" if dzien else "--- bez daty ---", ""]
            linie += _grupy_txt(dnia, info, wszystkie)
            pr = predykcja(dnia)
            if pr:
                linie += _predykcja_txt(pr, skut, "OSTATECZNA PREDYKCJA DNIA")[:-2]
                linie += ["Wszystkie typy dnia (od najdłuższej serii):"]
                linie += [f"  {i}. {typ_linia(p, t)}" for i, (p, t) in enumerate(typy_dnia(dnia), 1)]
                linie += ["=" * 60, ""]
    else:
        linie += _grupy_txt(pozycje, info, wszystkie)
        pr = predykcja(pozycje)
        if pr:
            linie += _predykcja_txt(pr, skut, "OSTATECZNA PREDYKCJA")
    if not pozycje:
        linie += ["Brak meczów włączonych lig w tym okresie.", ""]
    linie.append(_podsumowanie(pozycje))
    return "\n".join(linie)


# ---------- strona HTML ----------

CSS = """
:root{--bg:#f6f4ef;--card:#fff;--ink:#1d1d1b;--muted:#6b6a65;--line:#e4e1d8;--accent:#b4232c;--chip:#efece4;
--star:#b77900;--zebra:#f8f7f3;--ziel:#d9f2d5;--nieb:#d9e6fa}
@media (prefers-color-scheme:dark){:root{--bg:#141413;--card:#1f1f1d;--ink:#ecebe6;--muted:#a3a29b;--line:#34332f;
--accent:#f0656d;--chip:#2b2a27;--star:#f2b443;--zebra:#252522;--ziel:#1e4426;--nieb:#1c3255}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:680px;margin:0 auto;padding:16px 16px 40px}
h1{font-size:1.5rem;margin:.2rem 0 .1rem}
.sub{color:var(--muted);font-size:.85rem;margin:0 0 .8rem}
.odsw{display:flex;align-items:center;gap:.6rem;flex-wrap:wrap;margin:-.4rem 0 .7rem;font-size:.8rem;color:var(--muted)}
.odsw button,.odsw-klucz button{font:inherit;font-size:.85rem;border:1px solid var(--line);background:var(--card);color:var(--ink);
border-radius:999px;padding:.3rem .85rem;cursor:pointer}
.odsw button:disabled{opacity:.55;cursor:default}
.odsw button.lnk,.odsw-klucz button.lnk{border:0;background:none;padding:0;color:var(--muted);text-decoration:underline;font-size:.78rem}
.odsw-klucz{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:.7rem .8rem;margin:0 0 .8rem;font-size:.82rem}
.odsw-klucz p{margin:.2rem 0 .4rem}
.odsw-klucz input{width:100%;font:inherit;font-size:.9rem;padding:.45rem .55rem;border:1px solid var(--line);border-radius:8px;
background:var(--bg);color:var(--ink);margin:.2rem 0 .5rem}
.odsw-klucz .rzad{display:flex;gap:.8rem;align-items:center;flex-wrap:wrap}
.odsw-klucz details{margin-top:.6rem;color:var(--muted)}
.warn{background:#fff3cd;color:#5c4400;border-radius:10px;padding:.6rem .8rem;font-size:.85rem;margin:.5rem 0}
@media (prefers-color-scheme:dark){.warn{background:#3d3210;color:#f5e2a8}}
h2{font-size:1.05rem;margin:1.6rem 0 .6rem;padding-bottom:.3rem;border-bottom:1px solid var(--line)}
h3{font-size:.9rem;color:var(--muted);font-weight:600;margin:1.1rem 0 .3rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:.8rem .9rem;margin:.6rem 0}
.card.star{border-color:var(--star);box-shadow:0 0 0 1px var(--star) inset}
.card.plain{padding:.6rem .9rem}
.card.plain .teams{font-size:1rem}
.top{display:flex;gap:.5rem;align-items:center;font-size:.8rem;color:var(--muted)}
.chip{background:var(--chip);border-radius:999px;padding:.1rem .55rem;color:var(--ink)}
.badge{margin-left:auto;color:var(--star);font-weight:600}
.teams{font-size:1.1rem;font-weight:650;margin:.35rem 0 .15rem}
.last{font-size:.8rem;color:var(--muted);margin-bottom:.35rem}
ul{margin:.2rem 0 0;padding-left:1.1rem}
li{margin:.25rem 0}
li.mocny{font-weight:600}
.tag{font-weight:500;font-size:.72rem;color:var(--muted);background:var(--chip);border-radius:6px;
padding:0 .35rem;white-space:nowrap}
.typy{background:var(--chip);border-radius:10px;padding:.5rem .65rem;margin:.55rem 0 .1rem;font-size:.82rem}
.typy b{display:block;font-size:.78rem;color:var(--muted);margin-bottom:.15rem}
.typy div{margin:.15rem 0}
.typy details.ost{margin-top:.45rem;padding-top:.4rem;border-top:1px solid var(--line);font-weight:650;color:var(--ink)}
.kal{display:flex;gap:.4rem;overflow-x:auto;padding:.2rem 0 .5rem;margin:.6rem 0 .2rem;-webkit-overflow-scrolling:touch}
.kal button{flex:0 0 auto;min-width:3.6rem;display:flex;flex-direction:column;align-items:center;gap:.05rem;
border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:12px;padding:.4rem .5rem;
font:inherit;cursor:pointer}
.kal button .dn{font-size:.72rem;color:var(--muted);text-transform:uppercase}
.kal button .dd{font-weight:700;font-size:1rem}
.kal button .ile{font-size:.7rem;color:var(--star);white-space:nowrap}
.kal button.akt{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.liga{background:var(--card);border:1px solid var(--line);border-radius:14px;margin:.55rem 0;padding:0 .8rem}
.liga>summary{display:flex;justify-content:space-between;align-items:center;gap:.5rem;padding:.75rem 0;
margin:0;color:var(--ink);font-size:1rem;font-weight:650;list-style:none}
.liga>summary::-webkit-details-marker{display:none}
.liga>summary::after{content:"▾";color:var(--muted);margin-left:.3rem}
.liga[open]>summary::after{content:"▴"}
.liga>summary span:first-child{white-space:nowrap}
.liga>summary .lic{margin-left:auto;font-size:.72rem;font-weight:500;color:var(--muted);white-space:nowrap}
.liga .card .chip{display:none}
.liga[open]{padding-bottom:.6rem}
.liga .card{margin:.5rem 0}
.liga.pusta{display:flex;justify-content:space-between;padding:.75rem .8rem;color:var(--muted)}
.liga.pusta .lic{font-size:.75rem}
.kafle{display:flex;flex-direction:column;gap:.45rem;margin:.6rem 0 .4rem}
.kafel{display:flex;flex-direction:row;flex-wrap:wrap;align-items:baseline;column-gap:.7rem;row-gap:.1rem;text-align:left;
font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-left:4px solid #2e9d5a;
border-radius:14px;padding:.6rem .8rem;cursor:pointer;min-width:0;width:100%}
.kafel .kn{font-weight:700;font-size:1rem}
.kafel .ile{color:var(--star);font-weight:700;font-size:1.2rem;line-height:1.2}
.kafel .km,.kafel .kd{font-size:.76rem;color:var(--muted)}
.kafel .kd{color:var(--star)}
.kafel.akt{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.kafel.pusty{cursor:default;opacity:.55;padding:.35rem .8rem;border-left-color:var(--line)}
.kafel.pusty .kn{font-size:.9rem}
.kafel.pusty.idz{cursor:pointer;opacity:.75}
.kafel.sport{border-left-color:#3b7dd8}
.kafel.sport.kosz{border-left-color:#e07a1f}
.kafel.sport.mlb{border-left-color:#7b5ea7}
.kafel.sport.nfl{border-left-color:#8d5a2b}
.kafel.ulubione{border-left-color:var(--accent)}
.kafel.akt{border-left-color:var(--accent)}
.kafle>div.kraj{margin:-.1rem 0 .4rem}
.ulub{margin-left:auto;border:0;background:none;font:inherit;font-size:1.3rem;line-height:1;color:var(--muted);
cursor:pointer;padding:.1rem .25rem;min-width:2rem}
.badge+.ulub{margin-left:.3rem}
.ulub.on{color:var(--accent)}
.kafel.ulubione .ile{color:var(--accent)}
.kafel.ulubione .ile.zero{color:var(--muted)}
div.kraj[hidden]{display:none}
.kal button.minal{background:var(--chip)}
.kal button.minal .ile{color:var(--muted)}
.wyn{font-size:.72rem;font-weight:700;white-space:nowrap;border-radius:6px;padding:0 .35rem}
.wyn.ok,.ok{color:#1d7a35}
.wyn.zle,.zle{color:var(--accent)}
.wyn.ok{background:var(--ziel)}
.wyn.zle{background:#fbe1e1}
@media (prefers-color-scheme:dark){.wyn.ok,.ok{color:#7bd88f}.wyn.zle{background:#4a1f22}}
.rez{display:inline-block;margin-left:.3rem;padding:0 .45rem;border-radius:8px;background:var(--chip);font-weight:700}
.rez.czeka{font-size:.72rem;font-weight:600;color:var(--muted)}
.kafel .kw{font-size:.72rem;color:var(--muted)}
.podsum.minal{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:.5rem .7rem}
.spr-n{font-weight:700;font-size:.9rem;margin:.55rem 0 .15rem}
ul.spr{margin:0 0 .3rem;padding-left:1.1rem;font-size:.85rem}
ul.spr li{margin:.2rem 0}
.uw{color:var(--accent)}
section.dzien[hidden]{display:none}
.predykcja{border:2px solid var(--accent);border-radius:14px;padding:.8rem .9rem;margin:1.6rem 0 .6rem;
background:var(--card)}
.predykcja b{display:block;color:var(--accent);font-size:.8rem;text-transform:uppercase;letter-spacing:.04em}
details.predykcja>summary{display:block;list-style:none;color:inherit;font-size:inherit;font-weight:inherit;margin:0;
position:relative;padding-right:1.4rem}
details.predykcja>summary::-webkit-details-marker{display:none}
details.predykcja>summary::after{content:"▾";position:absolute;right:0;top:0;color:var(--muted);font-size:1rem}
details.predykcja[open]>summary::after{content:"▴"}
details.predykcja>summary .pt+.pt{margin-top:.15rem}
.predykcja .pm{font-weight:650;margin:.3rem 0 .15rem}
.predykcja .pt{font-weight:650;font-size:1.05rem}
.predykcja .pw{font-size:.8rem;color:var(--muted);margin-top:.3rem}
.predykcja .lista{margin-top:.7rem;padding-top:.6rem;border-top:1px solid var(--line)}
.predykcja .lista b{display:inline;margin-right:.4rem}
.predykcja ol{margin:.35rem 0 0;padding-left:1.3rem;font-size:.86rem}
.predykcja ol li{margin:.3rem 0}
.predykcja ol li.pierwszy{font-weight:650}
details>summary{cursor:pointer;color:var(--accent);font-size:.88rem;font-weight:600;margin-top:.5rem;
list-style-position:outside;padding:.15rem 0}
details details>summary{color:var(--ink);font-weight:550;margin-top:.7rem}
details[open]>summary{margin-bottom:.35rem}
.podsum{font-size:.82rem;color:var(--muted);margin:.2rem 0 .3rem}
table{width:100%;border-collapse:collapse;font-size:.82rem;font-variant-numeric:tabular-nums}
th{text-align:left;font-weight:600;color:var(--muted);border-bottom:1px solid var(--line);padding:.2rem .3rem}
td{padding:.2rem .3rem;border-bottom:1px solid var(--line)}
tbody tr:nth-child(even){background:var(--zebra)}
td.c{text-align:center}
tr.g td{color:var(--accent);font-weight:650}
tr.teraz td{background:var(--ziel)}
tr.dawniej td{background:var(--nieb)}
.lg{display:inline-block;border-radius:6px;padding:0 .4rem;margin:.1rem .3rem .1rem 0;font-size:.75rem}
.lg.teraz{background:var(--ziel)}
.lg.dawniej{background:var(--nieb)}
details.seria>summary{color:inherit;font-size:inherit;font-weight:inherit;margin:0}
details.seria>summary{list-style:none}
details.seria>summary::-webkit-details-marker{display:none}
details.seria>summary::after{content:" ▾";color:var(--muted);font-weight:400}
details.seria[open]>summary::after{content:" ▴"}
details.seria .opis{font-size:.8rem;color:var(--muted);margin:.35rem 0 .3rem;font-weight:400}
details.fakt>summary::after,details.fakt[open]>summary::after{content:none}
details.fakt .wfakt{margin-left:-1.1rem}
@media (max-width:420px){td,th{padding:.2rem .18rem}}
details.fakt .pokaz{font-size:.72rem;font-weight:600;color:var(--accent);white-space:nowrap}
details.fakt .pokaz::after{content:" ▾"}
details.fakt[open] .pokaz::after{content:" ▴"}
details.fakt[open]{margin-bottom:.5rem}
li.mocny details.fakt table,li.mocny details.fakt .opis,li.mocny details.fakt .legenda{font-weight:400}
tr.x td{color:var(--muted)}
sup{color:var(--muted)}
.legenda{font-size:.75rem;color:var(--muted);margin:.25rem 0 0}
.empty{color:var(--muted)}
.dane{font-size:.85rem}
.dane li{margin:.35rem 0}
footer{margin-top:2rem;font-size:.8rem;color:var(--muted)}
details.tab .tabn{font-size:.78rem;color:var(--muted);margin:.1rem 0 .35rem}
table.por{table-layout:fixed}
table.por th{color:var(--muted);font-weight:500}
table.por thead th{color:var(--ink);font-weight:650;text-align:center}
table.por td{text-align:center}
table.por th:first-child{width:27%}
table.por td{white-space:nowrap}
.f{display:inline-block;min-width:1rem;margin:0 1px;border-radius:3px;font-size:.68rem;font-weight:700;color:#fff;
text-align:center;line-height:1.35}
.f.W{background:#2e9d5a}
.f.R{background:#9a9a9a}
.f.P{background:#c0392b}
"""

e = html.escape


def _znak(r):
    return "1" if r.hgoal > r.vgoal else ("X" if r.hgoal == r.vgoal else "2")


def _data_kom(r):
    """Data meczu; znak ° przy wynikach spoza archiwum engsoccerdata."""
    zrodlo = getattr(r, "zrodlo", "archiwum")
    return fmt(r.Date) + ("" if zrodlo == "archiwum" else "<sup>°</sup>")


def _legenda(df):
    if "zrodlo" not in df or not (df.zrodlo != "archiwum").any():
        return ""
    zrodla = ", ".join(sorted(set(df.zrodlo[df.zrodlo != "archiwum"])))
    return f'<p class="legenda">° wynik z {e(zrodla)}; pozostałe z archiwum engsoccerdata.</p>'


def _tabela_u_gospodarza(df, znaczniki=None):
    """Mecze jednej pary u tego samego gospodarza: data, wynik, 1X2 (2 = wygrana gości – wyróżniona), poziom.
    znaczniki: {indeks wiersza: klasa} – podświetlenie serii ("teraz" / "dawniej")."""
    w = []
    for r in df.itertuples():
        z = _znak(r)
        kl = ("g" if z == "2" else ("x" if z == "X" else "")) + " " + (znaczniki or {}).get(r.Index, "")
        w.append(f'<tr class="{kl.strip()}"><td>{_data_kom(r)}</td>'
                 f'<td class="c">{r.hgoal}:{r.vgoal}</td><td class="c">{z}</td><td class="c">{_ou(r)}</td>'
                 f'<td class="c">{r.tier}</td></tr>')
    return ('<table><thead><tr><th>Data</th><th>Wynik</th><th>1X2</th><th>2.5</th><th>Poz.</th></tr></thead>'
            f'<tbody>{"".join(w)}</tbody></table>' + _legenda(df))


def _ou(r):
    return "pow." if r.hgoal + r.vgoal >= 3 else "pon."


def _bilans(df, h, v, zakres=""):
    z = [_znak(r) for r in df.itertuples()]
    return (f'<p class="podsum">{mecze(len(z))} od {df.Date.min().year} r.{" (" + e(zakres) + ")" if zakres else ""} · '
            f'wygrane {e(h)}: {z.count("1")} · remisy: {z.count("X")} · wygrane {e(v)}: {z.count("2")}</p>')


def _tabela_pary(df, h, znaczniki=None):
    """Wszystkie mecze pary (u siebie i na wyjeździe): data, gdzie, wynik, W/R/P z perspektywy h."""
    w = []
    for r in df.itertuples():
        dom = r.home == h
        g, s = (r.hgoal, r.vgoal) if dom else (r.vgoal, r.hgoal)
        wyn = "W" if g > s else ("R" if g == s else "P")
        kl = ("g" if wyn == "P" else ("x" if wyn == "R" else "")) + " " + (znaczniki or {}).get(r.Index, "")
        w.append(f'<tr class="{kl.strip()}"><td>{_data_kom(r)}</td>'
                 f'<td>{"u siebie" if dom else "wyjazd"}</td><td class="c">{r.hgoal}:{r.vgoal}</td>'
                 f'<td class="c">{wyn}</td><td class="c">{_ou(r)}</td><td class="c">{r.tier}</td></tr>')
    return ('<table><thead><tr><th>Data</th><th>Gdzie</th><th>Wynik</th><th>W/R/P</th><th>2.5</th><th>Poz.</th>'
            f'</tr></thead><tbody>{"".join(w)}</tbody></table>' + _legenda(df))


def _najdluzsza(p, uklad):
    """Najdłuższa obecna seria ze smaczków pary w danym układzie ("u" – mecze u gospodarza, "h2h" – wszystkie)."""
    ff = [f for f in p.fakty if f.typ and f.regula and f.regula.split(":")[0] == uklad]
    return max(ff, key=lambda f: (f.n, f.waga)) if ff else None


def _teraz(df_od_najnowszego, f):
    """Znaczniki „teraz” dla meczów obecnej serii f (ostatnie f.n meczów)."""
    return {i: "teraz" for i in df_od_najnowszego.index[:f.n]} if f is not None else {}


def _znaczniki(teraz, wczesniejsze):
    """Zielone – obecna seria, niebieskie – mecze wcześniejszych serii pary (poza obecną)."""
    z = dict(teraz)
    for s in wczesniejsze:
        for i in s["indeksy"]:
            z.setdefault(i, "dawniej")
    return z


def _spis_wczesniejszych(wczesniejsze):
    if not wczesniejsze:
        return '<div class="opis">Wcześniej nie było serii między tymi drużynami (od progu smaczka).</div>'
    lata = lambda s: f"{s['od'].year}–{s['do'].year}" if s["od"].year != s["do"].year else f"{s['od'].year}"
    return ('<span class="lg dawniej">wcześniejsze serie między drużynami</span>'
            f'<div class="opis">Wcześniejsze serie: {e("; ".join(lata(s) + ": " + s["tekst"] for s in wczesniejsze))}.</div>')


def _legenda_serii(f, gdzie=""):
    if f is None:
        return ""
    return (f'<p class="legenda"><span class="lg teraz">obecna seria – {mecze(f.n)}</span>{e(gdzie)}'
            f'{e(f.tekst)}</p>')


def _wyniki_html(p):
    """Rozwijany podgląd meczów pary, z których wynikają smaczki. Mecze najdłuższej obecnej serii są zaznaczone
    na zielono: w tabeli meczów u gospodarza – seria „u gospodarza”, we wszystkich meczach pary – seria
    „u siebie i na wyjeździe”."""
    if not p.wyniki:
        return ""
    u, rew = p.wyniki["u_gosp"], p.wyniki["rewanze"]
    zakres = _opis_zakresu(p)
    s_u, s_h2h = _najdluzsza(p, "u"), _najdluzsza(p, "h2h")
    czesci = []
    if len(u):
        tytul = f"Pokaż wyniki: {mecze(len(u))} u {p.h}"
        wcz = p.wczesniejsze("u")
        czesci.append(_bilans(u, p.h, p.v, zakres) + _legenda_serii(s_u, " ")
                      + _tabela_u_gospodarza(u, _znaczniki(_teraz(u, s_u), wcz))
                      + (f'<div class="legenda">{_spis_wczesniejszych(wcz)}</div>' if wcz else ""))
        if s_h2h is not None and s_u is None and len(rew):
            czesci.append('<p class="legenda">Seria ze smaczka obejmuje mecze u siebie i na wyjeździe – jest zaznaczona '
                          'w tabeli „Wszystkie mecze pary” niżej.</p>')
    else:
        tytul = "Pokaż wyniki"
        czesci.append(f'<p class="podsum">{e(_ostatni_txt(Pozycja(None, "", p.h, p.v, [], zakres=p.zakres)))}.</p>'
                      if zakres else f'<p class="podsum">{e(p.v)} nie grał jeszcze ligowo u {e(p.h)}.</p>')
    if len(rew):
        czesci.append(f"<details><summary>Rewanże: {mecze(len(rew))} u {e(p.v)}</summary>"
                      f"{_bilans(rew, p.v, p.h, zakres)}{_tabela_u_gospodarza(rew)}</details>")
    if len(rew) and len(u):
        razem = pd.concat([u, rew]).sort_values("Date", ascending=False, kind="stable")
        z = [("W" if (r.hgoal > r.vgoal) == (r.home == p.h) and r.hgoal != r.vgoal else
              ("R" if r.hgoal == r.vgoal else "P")) for r in razem.itertuples()]
        otwarta = " open" if s_h2h is not None and s_u is None else ""
        czesci.append(f"<details{otwarta}><summary>Wszystkie mecze pary: {mecze(len(razem))}, u siebie i na wyjeździe"
                      f"</summary>"
                      f'<p class="podsum">{e(p.h)} – wygrane: {z.count("W")} · remisy: {z.count("R")} · '
                      f'porażki: {z.count("P")} (W/R/P z perspektywy {e(p.h)}'
                      f'{"; " + e(zakres) if zakres else ""})</p>{_legenda_serii(s_h2h, " ")}'
                      f'{_tabela_pary(razem, p.h, _znaczniki(_teraz(razem, s_h2h), p.wczesniejsze("h2h")))}'
                      + (f'<div class="legenda">{_spis_wczesniejszych(p.wczesniejsze("h2h"))}</div>'
                         if p.wczesniejsze("h2h") else "") + '</details>')
    return f'<details class="wyniki"><summary>{e(tytul)}</summary>{"".join(czesci)}</details>'


def seria_html(p, t, z_opisem=True):
    """Mecze pary, z których wynika typ t (TypWspolny z regułą serii): obecna seria na zielono, wcześniejsze serie
    między drużynami (każdego rodzaju, które spełniały próg smaczka) na niebiesko; od najnowszego meczu.
    z_opisem=False – bez powtórzenia tekstu smaczka (gdy jest już nad tabelą)."""
    if not p.wyniki or not t.regula:
        return ""
    uklad, rodzaj = t.regula.split(":")
    df = p.mecze_ukladu(uklad)
    if df is None or not len(df):
        return ""
    wynik = tuple(int(x) for x in t.typ[1:].split(":")) if rodzaj == "S" else None
    etykiety, _ = przebieg_serii(df, p.h, rodzaj, wynik)
    teraz = {i: "teraz" for i, et in zip(df.index, etykiety) if et == "teraz"}
    wcz = p.wczesniejsze(uklad)
    znaczniki = _znaczniki(teraz, wcz)
    gdzie = f"mecze u {p.h} z {p.v}" if uklad == "u" else f"wszystkie mecze {p.h} z {p.v} (u siebie i na wyjeździe)"
    if _opis_zakresu(p):
        gdzie += f" – {_opis_zakresu(p)}"
    legenda = f'<span class="lg teraz">obecna seria – {mecze(len(teraz))}</span>' + _spis_wczesniejszych(wcz)
    nowe = df.iloc[::-1]
    tabela = _tabela_u_gospodarza(nowe, znaczniki) if uklad == "u" else _tabela_pary(nowe, p.h, znaczniki)
    opis = f'<div class="opis">{e(t.fakt.tekst) + " " if t.fakt and z_opisem else ""}Pokazane: {e(gdzie)}.</div>'
    return opis + legenda + tabela


def wszedl(p, typ):
    """Rozegrany mecz: czy typ wszedł (seria utrzymała się); None – mecz jeszcze nie rozegrany albo brak typu."""
    if p.rezultat is None or not typ:
        return None
    return trafiony(p.rezultat[0], p.rezultat[1], typ)


def _znak_serii(p, typ):
    w = wszedl(p, typ)
    if w is None:
        return ""
    return ' <span class="wyn ok">✔ utrzymała się</span>' if w else ' <span class="wyn zle">✘ padła</span>'


def _znak_typu(p, typ):
    w = wszedl(p, typ)
    if w is None:
        return ""
    return ' <span class="wyn ok">✔ trafiony</span>' if w else ' <span class="wyn zle">✘ nietrafiony</span>'


def werdykt(p):
    """Przy wyniku meczu: czy typ meczu (najdłuższa seria) siadł – „✔ siadło” / „✘ padło”; brak wyniku – ""."""
    w = wszedl(p, p.ostateczny.typ) if p.ostateczny is not None else None
    if w is None:
        return ""
    return ' <span class="wyn ok">✔ siadło</span>' if w else ' <span class="wyn zle">✘ padło</span>'


def bilans_serii(pozycje):
    """(serie, które się utrzymały, serie, które padły) w rozegranych meczach."""
    ok = zle = 0
    for p in pozycje:
        for f in p.fakty:
            w = wszedl(p, f.typ)
            if w is not None:
                ok, zle = ok + w, zle + (not w)
    return ok, zle


def _typ_faktu(f):
    """Seria jednego smaczka jako TypWspolny (do tabeli serii)."""
    return TypWspolny(rynek_typu(f.typ), f.typ, [f.typ], f.waga, f.n, regula=f.regula, fakt=f)


def _fakt_html(p, f):
    """Smaczek; jeśli to seria – po kliknięciu tabela jej meczów (obecna seria zielona, wcześniejsze niebieskie)."""
    klasa = "mocny" if f.waga >= C.PROG_DNIA else ""
    tag = f' <span class="tag">{e(_krotko(f.typ))}</span>' if f.typ else ""
    tabela = seria_html(p, _typ_faktu(f), z_opisem=False) if f.typ and f.regula else ""
    znak = _znak_serii(p, f.typ)
    if not tabela:
        return f'<li class="{klasa}">{e(f.tekst)}{tag}{znak}</li>'
    return (f'<li class="{klasa}"><details class="seria fakt"><summary>{e(f.tekst)}{tag}{znak} '
            f'<span class="pokaz">mecze serii</span></summary><div class="wfakt">{tabela}</div></details></li>')


# (kraj, nazwa ligi) -> kod ligi (klucz tabeli w panelu „📊 Tabela i statystyki”)
KOD_LIGI = {(kraj, n[0]): kod for kraj, k in C.KRAJE.items() for kod, n in k.ligi.items()}


def _karta(p, skut=None):
    gw = '<span class="badge">★ długa historia</span>' if p.dluga_historia else ""
    godz = f"{p.data:%H:%M}" if p.data and (p.data.hour, p.data.minute) != (0, 0) else ""
    fakty = "".join(_fakt_html(p, f) for f in p.fakty[:C.MAKS_FAKTOW])
    typy = "".join(f"<div>{e(typ_tekst(t, p, skut))}{_znak_typu(p, t.typ)}</div>" for t in p.wspolne)
    ost = ostateczny_tekst(p, skut)
    if ost:
        typy += (f'<details class="seria ost"><summary>{e(ost)}{_znak_typu(p, p.ostateczny.typ)}</summary>'
                 f'{seria_html(p, p.ostateczny)}</details>')
    if typy:
        fakty_html_typy = f'<div class="typy"><b>Typ meczu</b>{typy}</div>'
    else:
        fakty_html_typy = ""
    klasa = "card star" if p.dluga_historia else ("card" if p.fakty else "card plain")
    # ♡ ulubione (lista tylko w telefonie, ULUBIONE_JS); identyfikator meczu: dzień|gospodarz|gość
    ul, serce = "", ""
    if p.dzien:
        ul = f' data-ul="{e(f"{p.dzien.isoformat()}|{p.h}|{p.v}")}" data-g="{godz}"'
        serce = '<button type="button" class="ulub" aria-pressed="false" aria-label="Dodaj do ulubionych">♡</button>'
    return (f'<div class="{klasa}"{ul}>'
            f'<div class="top"><span class="chip">{e(p.liga)}</span><span>{godz}</span>{gw}{serce}</div>'
            f'<div class="teams">{e(p.h)} – {e(p.v)}'
            + (f' <span class="rez">{p.rezultat[0]}:{p.rezultat[1]}</span>{werdykt(p)}' if p.rezultat else "")
            + (' <span class="rez czeka">⏳ czeka na wynik</span>' if p.czeka else "") + '</div>'
            f'<div class="last">{e(_ostatni_txt(p))}</div>'
            + (f"<ul>{fakty}</ul>" if fakty else "") + fakty_html_typy + _wyniki_html(p)
            + (TB.html(KOD_LIGI[(p.kraj, p.liga)]) if (p.kraj, p.liga) in KOD_LIGI else "") + "</div>")


def _tys(n):
    return f"{n:,}".replace(",", "\u00a0")


def _mecze_tys(n):
    return f"{_tys(n)} {mecze(n).split(' ', 1)[1]}"


def _dane_html(info):
    """Rozwijana sekcja: skąd są dane i jak są kompletne."""
    pobrano = f" (pobrano {info['pobrano']:%d.%m.%Y %H:%M})" if info.get("pobrano") else ""
    li = []
    if info.get("zrodlo_biezace"):
        li.append(f"<b>Najbliższe mecze:</b> {e(info['zrodlo_terminarza'])}{pobrano}. Godziny w czasie polskim.")
    kraje = info.get("kraje") or []
    if len(kraje) > 1:
        return _dane_html_kraje(info, li, pobrano)
    li.append(f"<b>Historia:</b> {_mecze_tys(info['liczba'])} ligowych z 4 najwyższych poziomów, "
              f"od {fmt(info['pierwszy'])} do {fmt(info['koniec'])}:")
    for nazwa, (n, od, do, sezony) in info["zrodla"].items():
        if nazwa == "archiwum":
            li.append(f"archiwum engsoccerdata (github.com/jalapic/engsoccerdata): {_mecze_tys(n)}, "
                      f"{fmt(od)} – {fmt(do)}.")
        else:
            li.append(f"{e(nazwa)}: {_mecze_tys(n)}, sezony {_sezony(sezony)} (ostatni wynik {fmt(do)}).")
    if info.get("uzupelnione"):
        li.append(f"Archiwum nie ma sezonu {_sezony(info['uzupelnione'])} – uzupełniony z {e(info['zrodlo_biezace'])}.")
    li.append("Kompletność: archiwum ma wszystkie sezony ligowe od 1888/89 (od 1892 dwie ligi, od 1920 trzy, "
              "od 1958 cztery). Przerwy to lata wojen (1915–1919, 1939–1946), kiedy ligi nie grano. Niepełne z przyczyn "
              "historycznych: 2019/20 w League One i Two (sezon przerwany przez COVID-19), 1961/62 (wycofanie "
              "Accrington Stanley), 1919/20 (wykluczenie Leeds City), 1931/32 (wycofanie Wigan Borough), "
              "1973/74 (jeden nierozegrany mecz). Baraże i puchary nie są uwzględnione.")
    li.append("Kontrola: w sezonach 1993/94, 2000/01, 2010/11 i 2020/21–2024/25 wyniki i daty z archiwum zgadzają się "
              "z football-data.co.uk (1 różnica na ok. 16 tys. meczów: Bristol Rovers – Barnet 26.03.1994).")
    li += _stan_lig_html(info)
    li += _skutecznosc_html(info)
    li += [S.dane_html(w) for w in info.get("sporty") or []]
    return ('<details class="dane"><summary>Skąd dane i czy są kompletne</summary><ul>'
            + "".join(f"<li>{x}</li>" for x in li) + "</ul></details>")


def _stan_lig_html(info):
    out = []
    for k in info.get("kraje") or []:
        czesci = []
        for st in k["ligi"]:
            if st.koniec is None:
                continue
            c = f"{e(st.nazwa)} do {fmt(st.koniec)}" + (f" (+{_tys(st.dopisane)} ze źródła bieżącego)" if st.dopisane else "")
            if st.ostrzezenie:
                c += f' – <span class="uw">{e(st.ostrzezenie)}</span>'
            czesci.append(c)
        if czesci:
            out.append(f"<b>Stan danych – {e(k['nazwa'])}:</b> " + "; ".join(czesci) + ".")
    return out


def _dane_html_kraje(info, li, pobrano):
    """Sekcja „Skąd dane” dla kilku krajów: zakres i kompletność każdego kraju, stan lig, skuteczność."""
    li.append(f"<b>Historia:</b> {_mecze_tys(info['liczba'])} ligowych z {len(info['kraje'])} krajów "
              "(archiwum engsoccerdata, github.com/jalapic/engsoccerdata, do maja–czerwca 2025, potem "
              f"{e(info.get('zrodlo_biezace') or 'brak danych bieżących')}). Smaczek „nigdy” tylko tam, gdzie archiwum "
              "ma całą historię rozgrywek; przy wycinku historii: „w żadnym z N meczów … (dane od X)”.")
    for k in info["kraje"]:
        kr = C.KRAJE[k["kraj"]]
        z = k["zakres"]
        poziomy = ", ".join(st.nazwa for st in k["ligi"])
        uz = f" Uzupełniony sezon {_sezony(k['uzupelnione'])} (brak w archiwum)." if k.get("uzupelnione") else ""
        li.append(f"<b>{e(k['nazwa'])}</b> ({e(poziomy)}): {_mecze_tys(k['liczba'])}, {fmt(k['pierwszy'])} – "
                  f"{fmt(k['koniec'])}; {'pełna historia' if kr.pelna else 'wycinek historii'}: {e(kr.uwagi)}."
                  + (f" W smaczkach: „{e(z.w)}”." if z.w else "") + uz)
    li += _stan_lig_html(info)
    li += _skutecznosc_html(info, " (test na 4 ligach angielskich)")
    li += [S.dane_html(w) for w in info.get("sporty") or []]
    return ('<details class="dane"><summary>Skąd dane i czy są kompletne</summary><ul>'
            + "".join(f"<li>{x}</li>" for x in li) + "</ul></details>")


def _skutecznosc_html(info, gdzie=""):
    li = []
    skut = info.get("skutecznosc")
    if skut and skut.get("wspolny_1X2"):
        b = {t: x for t, x in skut["bazowe"].items() if x.get("zwrot") is not None}
        g = skut.get("ostateczny_z_kursem") or skut["wspolny_1X2"]
        li.append(f"<b>Typ meczu:</b> część wspólna typów ze wszystkich serii pary (zakłada, że serie potrwają), osobno "
                  f"dla 1X2, goli i „obie strzelą”; ostateczny typ – rynek z najdłuższą serią, przy równej długości z najwyższym kursem. Sprawdzone na "
                  f"{_mecze_tys(skut['meczow'])} z sezonów {skut['okres']}{gdzie} ze średnimi kursami rynkowymi: ostateczny "
                  f"typ trafiał w {g['trafione'] * 100:.0f}% i dawał zwrot {_procent(g['zwrot'])} na postawioną "
                  "złotówkę; "
                  f"obstawianie wszystkich meczów na ślepo: od {_procent(max(x['zwrot'] for x in b.values()))} "
                  f"do {_procent(min(x['zwrot'] for x in b.values()))}. Bukmacherzy znają te serie – to nie są typy "
                  "z przewagą nad kursem.")
    return li


def _predykcja_html(pr, skut, tytul="Ostateczna predykcja dnia", typy=None):
    """Ramka predykcji dnia; typy – lista wszystkich typów dnia [(Pozycja, TypWspolny)] pod spodem."""
    nag, typ, why, hist = predykcja_tekst(pr, skut)
    lista = ""
    if typy:
        lista = ('<div class="lista"><b>Wszystkie typy dnia</b><span class="pw">od najdłuższej serii</span><ol>'
                 + "".join(f'<li class="{"pierwszy" if i == 0 else ""}"><details class="seria"><summary>'
                           + (f'<span class="tag">{e(p.liga)}</span> ' if p.liga else "")
                           + f'{e(typ_linia(p, t))}'
                           + (f' · {p.rezultat[0]}:{p.rezultat[1]}{_znak_typu(p, t.typ)}' if p.rezultat else "")
                           + f'</summary>{seria_html(p, t)}</details></li>'
                           for i, (p, t) in enumerate(typy)) + "</ol></div>")
    p, t, _ = pr
    wynik = (f'<div class="pt">Wynik: {p.rezultat[0]}:{p.rezultat[1]}{_znak_typu(p, t.typ)}</div>'
             if p.rezultat else "")
    # zwijana: zwinięta pokazuje mecz, typ i wynik; po rozwinięciu uzasadnienie, historia i wszystkie typy dnia
    return (f'<details class="predykcja"><summary><b>{e(tytul)}</b><div class="pm">{e(nag)}</div>'
            f'<div class="pt">{e(typ)}</div>{wynik}</summary><div class="pw">{e(why)}</div>'
            + (f'<div class="pw">{e(hist)}</div>' if hist else "") + lista + "</details>")


def _liga_html(nazwa, mecze_ligi, skut, otwarta=False):
    """Rozwijana zakładka ligi: tylko mecze z seriami, od najciekawszego. Bez serii – sam dopisek.
    otwarta – rozwinięta od razu (kraj z jedną ligą)."""
    ze = sorted([p for p in mecze_ligi if p.ma_serie], key=lambda p: -p.waga)
    if not ze:
        opis = "brak smaczków" if mecze_ligi else "brak meczów"
        return f'<div class="liga pusta"><span>{e(nazwa)}</span><span class="lic">{opis}</span></div>'
    gw = sum(1 for p in ze if p.dluga_historia)
    licznik = odmiana(len(ze), "mecz ze smaczkiem", "mecze ze smaczkami", "meczów ze smaczkami") \
        + (f" · ★{gw}" if gw else "")
    if any(p.rezultat for p in ze):
        ok, zle = bilans_serii(ze)
        licznik += f" · ✔{ok} ✘{zle}"
    return (f'<details class="liga"{" open" if otwarta else ""}><summary><span>{e(nazwa)}</span>'
            f'<span class="lic">{e(licznik)}</span>'
            f'</summary>{"".join(_karta(p, skut) for p in ze)}{_tabela_ligi(ze[0])}</details>')


def _tabela_ligi(p):
    kod = KOD_LIGI.get((p.kraj, p.liga))
    return TB.html(kod, "📊 Tabela ligi") if kod else ""


def _kafel_wyniki(mecze_kraju):
    """Na kafelku minionego dnia: ile serii się utrzymało, a ile padło (i ile meczów czeka na wynik)."""
    czeka = sum(1 for p in mecze_kraju if p.czeka and p.ma_serie)
    if not any(p.rezultat for p in mecze_kraju) and not czeka:
        return ""
    ok, zle = bilans_serii([p for p in mecze_kraju if p.ma_serie])
    tekst = f'<span class="ok">✔ {ok}</span> <span class="zle">✘ {zle}</span> serii' if (ok or zle) else ""
    if czeka:
        tekst += (" · " if tekst else "") + f"⏳ {czeka}"
    return f'<span class="kw">{tekst}</span>'


def _kafle_html(dnia, info, skut, sporty=(), dzien=None, minal=False):
    """Kafelki krajów dnia (★ = liczba meczów ze smaczkami); kliknięcie kafelka pokazuje ligi kraju.
    sporty – inne sporty (sporty.Wynik: hokej NHL, koszykówka NBA): pod krajami pasek każdego sportu z meczami dnia."""
    kafle, kraje = [], []
    for k, ligi in grupy(dnia, info, puste_ligi=True):
        mecze_kraju = [p for _, m in ligi for p in m]
        ze = sum(1 for p in mecze_kraju if p.ma_serie)
        kod = e(k["kraj"] or "inne")
        if not mecze_kraju:
            kafle.append(f'<button type="button" class="kafel pusty" data-k="{kod}" disabled>'
                         f'<span class="kn">{e(k["nazwa"])}</span><span class="km">brak meczów</span></button>')
            kraje.append("")
            continue
        dlugie = sum(1 for p in mecze_kraju if p.dluga_historia)
        kafle.append(f'<button type="button" class="kafel" data-k="{kod}" aria-expanded="false">'
                     f'<span class="kn">{e(k["nazwa"])}</span><span class="ile">★ {ze}</span>'
                     f'<span class="km">{odmiana(ze, "smaczek", "smaczki", "smaczków").split(" ", 1)[1]} · '
                     f'{mecze(len(mecze_kraju))}</span>'
                     + (f'<span class="kd">{dlugie} z długą historią</span>' if dlugie else "")
                     + _kafel_wyniki(mecze_kraju) + "</button>")
        jedna = len(ligi) == 1
        kraje.append(f'<div class="kraj" data-k="{kod}" hidden>'
                     + "".join(_liga_html(n, m, skut, otwarta=jedna) for n, m in ligi) + "</div>")
    for w in sporty:
        k, panel = S.kafel(w, dzien, minal)  # sport bez meczów tego dnia – szary pasek z najbliższym dniem
        kafle.append(k)
        kraje.append(panel)
    inne_ze = any(p.fakty for w in sporty for p in w.dnia(dzien))
    if any(p.ma_serie for p in dnia) or inne_ze:  # ♥ Ulubione: mecze dnia oznaczone ♡ (wypełnia ULUBIONE_JS)
        kafle.insert(0, '<button type="button" class="kafel ulubione" data-k="ulubione" aria-expanded="false">'
                        '<span class="kn">Ulubione</span><span class="ile zero">♥ 0</span>'
                        '<span class="km">dodaj ♡ przy meczu</span></button>')
        kraje.insert(0, '<div class="kraj" data-k="ulubione" hidden><div class="ul-lista"></div>'
                        '<p class="empty ul-pusto">Brak ulubionych tego dnia – dotknij ♡ przy meczu w lidze, '
                        'a mecz pojawi się tutaj. Tu też go usuniesz (♥). Lista jest zapisana tylko w tym telefonie.</p>'
                        '</div>')
    # paski jeden pod drugim; panel kraju/sportu otwiera się tuż pod klikniętym paskiem
    return '<div class="kafle">' + "".join(k + p for k, p in zip(kafle, kraje)) + "</div>"


def _podsumowanie_dnia(dnia, pr, sporty_linie=()):
    """Miniony dzień: ile serii się utrzymało / padło, ile ostatecznych typów weszło, czy weszła predykcja dnia;
    sporty_linie – to samo dla hokeja i NBA (sporty.linia_dnia), każdy sport w osobnej linii."""
    if not dnia:
        return ('<p class="podsum minal">Jak sprawdziły się smaczki:<br>' + "<br>".join(sporty_linie)
                + '<br>Które serie przetrwały, a które padły – po kliknięciu paska sportu.</p>')
    ok, zle = bilans_serii(dnia)
    ost = [wszedl(p, p.ostateczny.typ) for p in dnia if p.ostateczny is not None]
    ost = [w for w in ost if w is not None]
    czeka = sum(1 for p in dnia if p.czeka and p.ma_serie)
    czesci = [f'serie: <span class="ok">✔ utrzymało się {ok}</span> · <span class="zle">✘ padło {zle}</span>'] \
        if (ok or zle or not czeka) else []
    if czeka:
        czesci.append(f"⏳ {mecze(czeka)} czeka na wynik (football-data.co.uk dopisuje wyniki z opóźnieniem kilku dni)")
    if ost:
        czesci.append(f"ostateczne typy: trafione {sum(ost)} z {len(ost)}")
    if pr:
        w = wszedl(pr[0], pr[1].typ)
        if w is not None:
            czesci.append("predykcja dnia: " + ('<span class="ok">✔ trafiona</span>' if w
                                                 else '<span class="zle">✘ nietrafiona</span>'))
    pilka = ("Rozegrane – " if (ok or zle) else "") + " · ".join(czesci)
    if sporty_linie:
        pilka = "⚽ Piłka: " + pilka + "<br>" + "<br>".join(sporty_linie) + "<br>Szczegóły po kliknięciu kafelka"
    return '<p class="podsum minal">' + pilka + '. Smaczki i typy tak, jak wyglądały rano w dniu meczu.</p>'



def raport_html(pozycje, info, dzis, od, do):
    """Strona: kalendarz dni u góry; po wybraniu dnia kafelki krajów (★ = liczba meczów ze smaczkami),
    po kliknięciu kafelka rozwijane zakładki lig kraju; na dole ostateczna predykcja dnia."""
    skut = info.get("skutecznosc")
    sporty = info.get("sporty") or []
    wiele = len(_kraje(info)) > 1
    tabele = dict(info.get("tabele") or {}, **{w.sport.kod: w.tabela for w in sporty if w.tabela})
    dni = sorted({p.dzien for p in pozycje if p.dzien}.union(*(w.dni for w in sporty)))
    przyciski, panele = [], []
    for dzien in dni:
        dnia = [p for p in pozycje if p.dzien == dzien]
        hdnia = [p for w in sporty for p in w.dnia(dzien) if p.fakty]  # mecze innych sportów ze smaczkami
        gw = sum(1 for p in dnia if p.dluga_historia) + sum(1 for p in hdnia if p.dluga_historia)
        iso = dzien.isoformat()
        minal = dzien < dzis
        if minal:  # miniony dzień: ile serii się utrzymało, a ile padło (⏳ – mecze czekające na wynik)
            ok, zle = bilans_serii(dnia)
            hok, hzle = S.bilans(hdnia)
            ok, zle = ok + hok, zle + hzle
            czeka = sum(1 for p in dnia if p.czeka and p.ma_serie) + sum(1 for p in hdnia if p.czeka)
            ile = " ".join(x for x in [f"✔{ok} ✘{zle}" if (ok or zle or not czeka) else "",
                                       f"⏳{czeka}" if czeka else ""] if x)
        else:
            ile = "★ " + str(gw) if gw else str(sum(1 for p in dnia if p.ma_serie) + len(hdnia)) + " sm."
        klasa_dnia = ' class="minal"' if minal else ""
        przyciski.append(
            f'<button type="button" data-d="{iso}"{klasa_dnia}><span class="dn">'
            f'{"dziś" if dzien == dzis else DNI_KROTKO[dzien.weekday()]}</span>'
            f'<span class="dd">{dzien.day}.{dzien.month:02d}</span>'
            f'<span class="ile">{ile}</span></button>')
        tresc = _kafle_html(dnia, info, skut, sporty, dzien, minal)
        pr = predykcja(dnia)
        linie = [x for x in (S.linia_dnia(w, dzien) for w in sporty) if x] if minal else []
        podsum = _podsumowanie_dnia(dnia, pr, linie) if minal and (dnia or linie) else ""
        bez_pr = '<p class="empty">Brak serii – brak ostatecznej predykcji tego dnia.</p>' if dnia else ""
        panele.append(f'<section class="dzien" data-d="{iso}"><h2>{e(naglowek_dnia(dzien, dzis))}</h2>'
                      + podsum + tresc
                      + (_predykcja_html(pr, skut, typy=typy_dnia(dnia)) if pr else bez_pr)
                      + "</section>")
    bez_daty = [p for p in pozycje if not p.dzien]
    if bez_daty:
        panele.append('<section class="bezdaty"><h2>Mecze bez daty</h2>'
                      + "".join(_karta(p, skut) for p in sorted(bez_daty, key=lambda p: -p.waga)) + "</section>")
    if not pozycje and not dni:
        panele.append(f'<p class="empty">Brak meczów {"włączonych lig" if wiele else "4 lig angielskich"} '
                      f'{od:%d.%m} – {do:%d.%m.%Y}.</p>')
    kalendarz = f'<nav class="kal">{"".join(przyciski)}</nav>' if przyciski else ""
    if pozycje and not any(p.rezultat is None and not p.czeka for p in pozycje) and not any(d >= dzis for w in sporty for d in w.dni):
        kalendarz = ('<p class="empty">W terminarzu football-data.co.uk nie ma na razie meczów włączonych lig na '
                     'najbliższe dni (np. przerwa na mecze reprezentacji) – pojawią się, gdy źródło je doda. '
                     'Niżej minione dni.</p>' + kalendarz)
    ostrz = "".join(f'<div class="warn">{e(o)}</div>' for o in ostrzezenia(info))
    teraz = dt.datetime.now().strftime("%d.%m.%Y %H:%M")
    return f"""<!doctype html>
<html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Smaczki meczowe</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>⚽</text></svg>">
<style>{CSS}</style></head>
<body><main>
<h1>Smaczki meczowe</h1>
<p class="sub">{_podtytul(info)}</p>
{_odswiez_html(teraz)}
{ostrz}
{kalendarz}
{"".join(panele)}
<footer>{e(_podsumowanie([p for p in pozycje if p.rezultat is None]))}<br>
Minione dni: mecze, których wyniki są już w football-data.co.uk (dopisuje je z opóźnieniem kilku dni) –
przy smaczkach ✔ seria utrzymała się, ✘ seria padła; przy wyniku meczu ✔ siadło / ✘ padło – typ meczu
(z najdłuższej serii) trafiony albo nie.<br>★ = smaczek z długą historią (waga ≥ {C.PROG_DNIA}).
Tylko mecze ligowe; „u drużyny X” = mecze, w których X był gospodarzem.
W tabelach 1X2: 1 = wygrana gospodarza, X = remis, 2 = wygrana gości (wyróżniona).
{_dane_html(info)}
Wygenerowano {teraz}.</footer>
</main>
<script>{ODSWIEZ_JS}</script>
<script>{ULUBIONE_JS}</script>
<script>var TABELE = {TB.js(tabele)};</script>
<script>{TABELE_JS}</script>
<script>
(function () {{
  var przyciski = document.querySelectorAll(".kal button");
  var panele = document.querySelectorAll("section.dzien");
  var dzien = null, kraj = "";
  function zapisz() {{
    try {{ history.replaceState(null, "", "#" + dzien + (kraj ? "/" + kraj : "")); }} catch (e) {{}}
  }}
  function kafel(s, k) {{  // jeden otwarty kraj w dniu; ponowne kliknięcie zamyka
    s.querySelectorAll(".kafel").forEach(function (b) {{
      var on = b.getAttribute("data-k") === k;
      b.classList.toggle("akt", on); b.setAttribute("aria-expanded", on ? "true" : "false");
    }});
    s.querySelectorAll("div.kraj").forEach(function (p) {{ p.hidden = p.getAttribute("data-k") !== k; }});
  }}
  function pokaz(d, k) {{
    dzien = d;
    panele.forEach(function (s) {{
      var ten = s.getAttribute("data-d") === d;
      s.hidden = !ten;
      if (ten) {{
        var b = k && s.querySelector('.kafel[data-k="' + k + '"]:not([disabled])');
        kraj = b ? k : "";
        kafel(s, kraj);
      }}
    }});
    przyciski.forEach(function (b) {{ b.classList.toggle("akt", b.getAttribute("data-d") === d); }});
    zapisz();
  }}
  document.querySelectorAll(".kafel").forEach(function (b) {{
    b.addEventListener("click", function () {{
      var k = b.getAttribute("data-k"), idz = b.getAttribute("data-idz");
      if (idz) {{ pokaz(idz, k); window.scrollTo(0, 0); return; }}  // sport bez meczów – najbliższy dzień z meczami
      kraj = kraj === k ? "" : k;
      kafel(b.closest("section"), kraj);
      zapisz();
    }});
  }});
  if (!przyciski.length) return;
  // „dziś” według daty w telefonie: strona może być wygenerowana wczoraj (odświeżenie na GitHubie bywa opóźnione)
  var DN = ["nd", "pn", "wt", "śr", "czw", "pt", "sob"];
  var DNI = ["niedziela", "poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota"];
  var MIES = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września",
              "października", "listopada", "grudnia"];
  function iso(t) {{ return t.getFullYear() + "-" + ("0" + (t.getMonth() + 1)).slice(-2) + "-" + ("0" + t.getDate()).slice(-2); }}
  var t0 = new Date(), dzis = iso(t0);
  var jutro = iso(new Date(t0.getFullYear(), t0.getMonth(), t0.getDate() + 1));
  var wczoraj = iso(new Date(t0.getFullYear(), t0.getMonth(), t0.getDate() - 1));
  function data(d) {{ var p = d.split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); }}
  przyciski.forEach(function (b) {{
    var d = b.getAttribute("data-d"), dn = b.querySelector(".dn");
    if (d < dzis) b.classList.add("minal");
    if (dn) dn.textContent = d === dzis ? "dziś" : DN[data(d).getDay()];
  }});
  panele.forEach(function (s) {{
    var d = s.getAttribute("data-d"), h2 = s.querySelector("h2"), t = data(d);
    var nazwa = DNI[t.getDay()] + " " + t.getDate() + " " + MIES[t.getMonth()];
    var rel = d === dzis ? "Dziś · " : d === jutro ? "Jutro · " : d === wczoraj ? "Wczoraj · " : "";
    if (h2) h2.textContent = rel ? rel + nazwa : nazwa.charAt(0).toUpperCase() + nazwa.slice(1);
  }});
  przyciski.forEach(function (b) {{ b.addEventListener("click", function () {{ pokaz(b.getAttribute("data-d"), kraj); }}); }});
  var h = location.hash.slice(1).split("/"), dni = Array.prototype.map.call(przyciski, function (b) {{ return b.getAttribute("data-d"); }});
  var dalej = dni.filter(function (d) {{ return d >= dzis; }});
  var start = dalej.length ? dalej[0] : dni[dni.length - 1];
  pokaz(dni.indexOf(h[0]) >= 0 ? h[0] : start, h[1] || "");
}})();
</script>
</body></html>
"""


# Panel „📊 Tabela i statystyki” w karcie meczu (tabele.py): treść z TABELE dopisywana przy pierwszym otwarciu –
# porównanie obu drużyn (miejsce, punkty, bilans, bramki, u siebie / na wyjeździe, forma) i cała tabela ligi.
TABELE_JS = r"""
(function () {
  if (typeof TABELE === "undefined") return;
  document.querySelectorAll("details.tab").forEach(function (d) { if (!TABELE[d.getAttribute("data-t")]) d.remove(); });
  var ZN = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"};
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return ZN[c]; }); }
  var FORMA = " Forma – 5 ostatnich meczów, najnowszy z prawej.";
  var LEG = {
    pilka: "W-R-P – wygrane, remisy, porażki. Kolejność: punkty, różnica bramek, bramki (bez punktów odjętych karnie)." + FORMA,
    nhl: "W – wygrane (także po dogrywce i karnych, 2 pkt), P – porażki w 60 min, PD – porażki po dogrywce lub karnych " +
         "(1 pkt; w formie „D”). Cała liga razem, bez podziału na konferencje." + FORMA,
    proc: "W-P – wygrane, porażki (R – remisy, jeśli były); % – odsetek wygranych (według niego kolejność), ± – różnica " +
          "zdobytych i straconych. Cała liga razem, bez podziału na konferencje i dywizje." + FORMA
  };
  function panel(d) {
    var t = TABELE[d.getAttribute("data-t")], k = d.closest(".card");  // bez karty: tabela pod ligą
    var ul = ((k && k.getAttribute("data-ul")) || "").split("|"), h = ul[1], v = ul[2];
    var rem = t.r !== "proc" || t.w.some(function (w) { return w[2] > 0; });
    var poz = {};
    t.w.forEach(function (w, i) { poz[w[0]] = i; });
    function m(w) { return w[1] + w[2] + w[3]; }
    function pkt(w) { return t.r === "pilka" ? 3 * w[1] + w[2] : 2 * w[1] + w[2]; }
    function proc(w) { var n = m(w); return n ? ((w[1] + w[2] / 2) / n).toFixed(3).replace(/^0/, "") : "–"; }
    function wart(w) { return t.r === "proc" ? proc(w) : pkt(w); }
    function kol(W, R, P) { return t.r === "pilka" ? [W, R, P] : rem ? [W, P, R] : [W, P]; }
    var nag = t.r === "pilka" ? "W-R-P" : t.r === "nhl" ? "W-P-PD" : rem ? "W-P-R" : "W-P";
    function forma(f) {
      return f.split("").map(function (l) {
        return '<span class="f ' + l + '">' + (t.r === "nhl" && l === "R" ? "D" : l) + "</span>";
      }).join("");
    }
    function dwie(f) {
      return [h, v].map(function (n) { return "<td>" + (n in poz ? f(t.w[poz[n]], poz[n]) : "–") + "</td>"; }).join("");
    }
    var wiersze = [
      ["Miejsce", function (w, i) { return (i + 1) + ". z " + t.w.length; }],
      [t.r === "proc" ? "% wygranych" : "Punkty", wart],
      ["Mecze", m],
      [nag, function (w) { return kol(w[1], w[2], w[3]).join("-"); }],
      [t.g, function (w) { return w[4] + ":" + w[5]; }],
      ["U siebie", function (w) { return kol(w[6], w[7], w[8]).join("-"); }],
      ["Wyjazdy", function (w) { return kol(w[9], w[10], w[11]).join("-"); }],
      ["Forma", function (w) { return forma(w[12]); }]
    ];
    var s = '<div class="tabn">' + esc(t.n) + " " + esc(t.s) + (t.po ? " · po meczach do " + esc(t.po) : "") + "</div>";
    if (h) s += '<table class="por"><thead><tr><th></th><th>' + esc(h) + "</th><th>" + esc(v) + "</th></tr></thead><tbody>" +
      wiersze.map(function (r) { return "<tr><th>" + esc(r[0]) + "</th>" + dwie(r[1]) + "</tr>"; }).join("") +
      "</tbody></table>";
    var gl = (t.r === "pilka" ? ["W", "R", "P"] : t.r === "nhl" ? ["W", "P", "PD"] : rem ? ["W", "P", "R"] : ["W", "P"])
      .concat([t.r === "proc" ? "±" : t.g, t.r === "proc" ? "%" : "Pkt"]);
    s += (h ? '<details class="cala"><summary>Cała tabela (' + t.w.length + ")</summary>" : "") + "<table><thead><tr><th>#</th>" +
      '<th>Drużyna</th><th class="c">M</th>' + gl.map(function (x) { return '<th class="c">' + esc(x) + "</th>"; }).join("") +
      "</tr></thead><tbody>" + t.w.map(function (w, i) {
        var r = w[4] - w[5];
        var gole = t.r === "proc" ? (r > 0 ? "+" : "") + r : w[4] + ":" + w[5];
        return "<tr" + (w[0] === h || w[0] === v ? ' class="g"' : "") + "><td>" + (i + 1) + "</td><td>" + esc(w[0]) +
          "</td>" + [m(w)].concat(kol(w[1], w[2], w[3]), [gole, wart(w)]).map(function (x) {
            return '<td class="c">' + x + "</td>";
          }).join("") + "</tr>";
      }).join("") + "</tbody></table>" + (h ? "</details>" : "");
    d.querySelector(".tabw").innerHTML = s + '<p class="legenda">' + LEG[t.r] + "</p>";
    d.setAttribute("data-ok", "1");
  }
  // toggle nie bubbluje – nasłuch w fazie przechwytywania obejmuje też kopie kart w „♥ Ulubione”
  document.addEventListener("toggle", function (ev) {
    var d = ev.target;
    if (d.matches && d.matches("details.tab") && d.open && !d.getAttribute("data-ok")) panel(d);
  }, true);
})();
"""

# Ulubione: ♡ przy meczu dodaje go do listy (localStorage „smaczki_ulubione”, tylko w tym telefonie), kafelek
# „♥ Ulubione” w dniu pokazuje kopie oznaczonych kart (według godziny); ♥ w karcie – usunięcie. Wpisy sprzed 30 dni
# są usuwane przy otwarciu strony.
ULUBIONE_JS = r"""
(function () {
  var KL = "smaczki_ulubione";
  function wczytaj() {
    try { var a = JSON.parse(localStorage.getItem(KL) || "[]"); return Array.isArray(a) ? a : []; } catch (x) { return []; }
  }
  function zapisz() { try { localStorage.setItem(KL, JSON.stringify(ul)); } catch (x) {} }
  var t = new Date(); t.setDate(t.getDate() - 30);
  var granica = t.getFullYear() + "-" + ("0" + (t.getMonth() + 1)).slice(-2) + "-" + ("0" + t.getDate()).slice(-2);
  var ul = wczytaj().filter(function (id) { return typeof id === "string" && id.slice(0, 10) >= granica; });
  zapisz();
  function jest(id) { return ul.indexOf(id) >= 0; }
  function odmiana(n) { return n === 1 ? "mecz" : (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20)) ? "mecze" : "meczów"; }
  function odswiez() {
    document.querySelectorAll("section.dzien").forEach(function (s) {
      var panel = s.querySelector('div.kraj[data-k="ulubione"]');
      if (!panel) return;
      var lista = panel.querySelector(".ul-lista"), pusto = panel.querySelector(".ul-pusto");
      var karty = [];
      s.querySelectorAll("div.kraj .card[data-ul]").forEach(function (c, i) {
        if (!panel.contains(c) && jest(c.getAttribute("data-ul"))) karty.push({ c: c, i: i, g: c.getAttribute("data-g") || "99:99" });
      });
      karty.sort(function (a, b) { return a.g < b.g ? -1 : a.g > b.g ? 1 : a.i - b.i; });
      while (lista.firstChild) lista.removeChild(lista.firstChild);
      karty.forEach(function (k) { lista.appendChild(k.c.cloneNode(true)); });
      pusto.hidden = karty.length > 0;
      var kafel = s.querySelector('.kafel[data-k="ulubione"]');
      if (kafel) {
        var ile = kafel.querySelector(".ile"), km = kafel.querySelector(".km");
        ile.textContent = "♥ " + karty.length;
        ile.classList.toggle("zero", !karty.length);
        km.textContent = karty.length ? odmiana(karty.length) + " w ulubionych" : "dodaj ♡ przy meczu";
      }
    });
    document.querySelectorAll(".card[data-ul] .ulub").forEach(function (b) {
      var on = jest(b.closest(".card").getAttribute("data-ul"));
      b.textContent = on ? "♥" : "♡";
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.setAttribute("aria-label", on ? "Usuń z ulubionych" : "Dodaj do ulubionych");
    });
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest(".ulub") : null;
    if (!b) return;
    ev.preventDefault();
    var id = b.closest(".card").getAttribute("data-ul");
    var i = ul.indexOf(id);
    if (i >= 0) ul.splice(i, 1); else ul.push(id);
    zapisz();
    odswiez();
  });
  odswiez();
})();
"""


def _odswiez_html(teraz):
    """Przycisk „Odśwież”: uruchamia aktualizację strony na GitHubie (workflow_dispatch) kluczem zapisanym tylko w telefonie
    (localStorage; strona jest publiczna, klucz nie). Zaplanowane uruchomienia GitHub często pomija albo opóźnia o godziny."""
    return f"""<div class="odsw"><button type="button" id="odsw" hidden>⟳ Odśwież</button>
<span id="odsw-st">strona z {e(teraz)}</span><button type="button" class="lnk" id="odsw-ust" hidden>klucz</button></div>
<div class="odsw-klucz" id="odsw-klucz" hidden>
<p id="odsw-pow"></p>
<p>Przycisk uruchamia aktualizację strony na GitHubie. Potrzebny jest do tego klucz GitHub zapisany tylko w tym telefonie
(strona jest publiczna, klucz nie).</p>
<input type="password" id="odsw-tok" placeholder="github_pat_…" autocomplete="off" spellcheck="false">
<div class="rzad"><button type="button" id="odsw-zap">Zapisz i odśwież</button>
<button type="button" class="lnk" id="odsw-usun">Usuń zapisany klucz</button>
<button type="button" class="lnk" id="odsw-zamk">Zamknij</button></div>
<details><summary>Jak zrobić klucz (raz)</summary>
1. github.com → Settings → Developer settings → Personal access tokens → <b>Fine-grained tokens</b> → Generate new token.<br>
2. Repository access: <b>Only select repositories</b> → wybierz repo ze smaczkami.<br>
3. Permissions → Repository → <b>Actions: Read and write</b>. Expiration: np. 1 rok.<br>
4. Skopiuj klucz (github_pat_…) i wklej wyżej.<br>
Albo dopisz repo ze smaczkami i uprawnienie Actions do klucza, którego używa MOJE – wtedy przycisk weźmie go sam.
</details></div>"""


# surowy napis (r"""): \. w wyrażeniu regularnym JS
ODSWIEZ_JS = r"""
(function () {
  var KL = "smaczki_gh", przycisk = document.getElementById("odsw"), st = document.getElementById("odsw-st");
  var panel = document.getElementById("odsw-klucz"), pole = document.getElementById("odsw-tok");
  var ust = document.getElementById("odsw-ust");
  var m = location.hostname.match(/^([^.]+)\.github\.io$/), repo = m && location.pathname.split("/")[1];
  if (!przycisk || !repo) return;   // podgląd z pliku: przycisku nie ma
  przycisk.hidden = false; ust.hidden = false;
  var API = "https://api.github.com/repos/" + m[1] + "/" + repo + "/actions";
  function lsGet(k) { try { return localStorage.getItem(k) || ""; } catch (x) { return ""; } }
  function lsSet(k, v) { try { if (v) localStorage.setItem(k, v); else localStorage.removeItem(k); } catch (x) {} }
  function kluczMoje() { try { return (JSON.parse(lsGet("moje_v1_gh") || "{}") || {}).tok || ""; } catch (x) { return ""; } }
  function nagl(t) { return { Authorization: "Bearer " + t, Accept: "application/vnd.github+json" }; }
  function pisz(t) { st.textContent = t; }
  function pokazPanel(powod) {
    document.getElementById("odsw-pow").textContent = powod || "";
    panel.hidden = false; pole.value = ""; przycisk.disabled = false;
  }
  function czekaj(t, t0) {
    var koniec = t0 + 15 * 60000;
    (function krok() {
      if (Date.now() > koniec) { przycisk.disabled = false; pisz("Aktualizacja trwa dłużej niż zwykle – zajrzyj później."); return; }
      fetch(API + "/runs?event=workflow_dispatch&per_page=5", { headers: nagl(t), cache: "no-store" })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          var run = (d.workflow_runs || []).filter(function (x) { return Date.parse(x.created_at) >= t0 - 60000; }).pop();
          if (!run) pisz("Aktualizacja czeka na start…");
          else if (run.status !== "completed") pisz(run.status === "in_progress" ? "Liczę smaczki… (zwykle 1–2 min)" : "Aktualizacja w kolejce…");
          else if (run.conclusion === "success") {
            pisz("Gotowe – wczytuję nową stronę…");
            setTimeout(function () { location.replace(location.pathname + "?t=" + Date.now() + location.hash); }, 8000);
            return;
          } else {
            przycisk.disabled = false; pisz("Aktualizacja nie powiodła się – ");
            var a = document.createElement("a"); a.href = run.html_url; a.textContent = "szczegóły"; st.appendChild(a);
            return;
          }
          setTimeout(krok, 10000);
        })
        .catch(function () { setTimeout(krok, 15000); });
    })();
  }
  function uruchom(t, zrodlo) {
    przycisk.disabled = true; panel.hidden = true; pisz("Uruchamiam aktualizację…");
    var t0 = Date.now();
    fetch(API + "/workflows/smaczki.yml/dispatches", { method: "POST", headers: nagl(t), body: JSON.stringify({ ref: "main" }) })
      .then(function (r) {
        if (r.status === 204) { pisz("Aktualizacja ruszyła…"); czekaj(t, t0); return; }
        if (r.status === 401 || r.status === 403 || r.status === 404) {
          pisz("");
          pokazPanel(zrodlo === "moje" ? "Klucz z MOJE nie ma uprawnień do aktualizacji smaczków – wklej klucz do smaczków albo dopisz je w GitHubie."
                                       : "Klucz nie działa (wygasł albo nie ma uprawnień Actions) – wklej nowy.");
          return;
        }
        przycisk.disabled = false; pisz("GitHub odpowiedział " + r.status + " – spróbuj za chwilę.");
      })
      .catch(function () { przycisk.disabled = false; pisz("Brak połączenia z GitHubem – spróbuj za chwilę."); });
  }
  przycisk.addEventListener("click", function () {
    var t = lsGet(KL);
    if (t) return uruchom(t, "wlasny");
    t = kluczMoje();
    if (t) return uruchom(t, "moje");
    pokazPanel("");
  });
  document.getElementById("odsw-zap").addEventListener("click", function () {
    var t = pole.value.trim();
    if (!t) { pole.focus(); return; }
    lsSet(KL, t); uruchom(t, "wlasny");
  });
  document.getElementById("odsw-usun").addEventListener("click", function () {
    lsSet(KL, ""); pole.value = ""; document.getElementById("odsw-pow").textContent = "Zapisany klucz usunięty z tego telefonu.";
  });
  document.getElementById("odsw-zamk").addEventListener("click", function () { panel.hidden = true; });
  ust.addEventListener("click", function () { if (panel.hidden) pokazPanel(lsGet(KL) ? "Klucz jest zapisany w tym telefonie." : ""); else panel.hidden = true; });
})();
"""


def _podtytul(info):
    kraje = _kraje(info)
    if len(kraje) > 1:
        inne = "".join(f" · {w.sport.ikona} {w.sport.nazwa.lower()} {w.sport.liga}"
                       for w in info.get("sporty") or [] if w.pozycje)  # sporty w sezonie
        return (" · ".join(e(k["nazwa"]) for k in kraje) + inne + f"<br>historia ligowa do {fmt(info['koniec'])} "
                "(zakres danych różny w krajach – na dole) · terminarz na kolejne dni pojawia się kilka dni wcześniej")
    return ("Premier League · Championship · League One · League Two<br>"
            f"historia ligowa od 1888 do {fmt(info['koniec'])} · terminarz na kolejne dni pojawia się kilka dni wcześniej")


# ---------- powiadomienie ----------

def powiadomienie(pozycje, dzien):
    """(tytuł, treść) dla meczów danego dnia z długą historią albo None."""
    wybrane = sorted([p for p in pozycje if p.dzien == dzien and p.dluga_historia], key=lambda p: -p.waga)
    if not wybrane:
        return None
    tytul = f"Smaczki {DNI_KROTKO[dzien.weekday()]} {dzien:%d.%m}: {mecze(len(wybrane))} z długą historią"
    linie = []
    for p in wybrane:
        godz = f"{p.data:%H:%M} " if p.data and (p.data.hour, p.data.minute) != (0, 0) else ""
        f = p.fakty[0]
        t = p.ostateczny
        typ = ""
        if t:
            k = kurs_typu(p.kursy, t.typ)
            typ = f" → typ: {_krotko(t.typ)}" + (f" ({k:.2f})" if k else "")
        linie.append(f"{godz}{p.h} – {p.v}: {f.tekst}{typ}")
    pr = predykcja(pozycje, dzien)
    if pr:
        p, t, _ = pr
        k = kurs_typu(p.kursy, t.typ)
        linie.append(f"Ostateczna predykcja dnia: {p.h} – {p.v}: {_krotko(t.typ)}" + (f" ({k:.2f})" if k else ""))
    return tytul, "\n".join(linie)
