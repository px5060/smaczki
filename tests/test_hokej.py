"""Hokej (NHL): pobieranie sezonu z API, cache, serie par i kafelek „🏒 Hokej” na stronie."""
import contextlib
import datetime as dt
import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

import pandas as pd

from smaczki import config as C
from smaczki import data_loader as dl
from smaczki import hokej as H
from smaczki.cli import main

COL, SJS, ANA = 21, 28, 24  # identyfikatory drużyn w API (franczyzy 27, 29, 32)


def _gra(i, data, dom, gosc, hg=None, gg=None, koniec="REG", sezon=2025, typ=2):
    druz = {COL: ("Colorado", "Avalanche"), SJS: ("San Jose", "Sharks"), ANA: ("Anaheim", "Ducks")}
    t = lambda tid, wynik: {"id": tid, "abbrev": "X", "placeName": {"default": druz[tid][0]},
                            "commonName": {"default": druz[tid][1]}, **({"score": wynik} if wynik is not None else {})}
    return {"id": i, "season": sezon * 10000 + sezon + 1, "gameType": typ, "startTimeUTC": f"{data}T02:00:00Z",
            "gameState": "OFF" if hg is not None else "FUT", "homeTeam": t(dom, hg), "awayTeam": t(gosc, gg),
            "gameOutcome": {"lastPeriodType": koniec} if hg is not None else None}


def _api(gry_wg_dnia, start="2025-10-07", koniec="2026-04-16"):
    """Udawane API: /schedule/<data> -> tydzień od tej daty z meczami z gry_wg_dnia."""
    def pobierz(url):
        d = dt.date.fromisoformat(url.rsplit("/", 1)[1])
        tydz = [{"date": (d + dt.timedelta(days=i)).isoformat(),
                 "games": gry_wg_dnia.get((d + dt.timedelta(days=i)).isoformat(), [])} for i in range(7)]
        return json.dumps({"regularSeasonStartDate": start, "regularSeasonEndDate": koniec, "gameWeek": tydz}).encode()
    return pobierz


def _wiersz(i, data, dom, gosc, hg, gg, koniec="REG", sezon=2025, stan="OFF"):
    nazwy = {COL: "Colorado Avalanche", SJS: "San Jose Sharks", ANA: "Anaheim Ducks"}
    return {"id": i, "sezon": sezon, "data": data, "start": f"{data}T02:00:00Z", "stan": stan, "dom_id": dom,
            "gosc_id": gosc, "dom": nazwy[dom], "gosc": nazwy[gosc], "dom_gole": hg, "gosc_gole": gg, "koniec": koniec}


class TestPobieranie(unittest.TestCase):
    def test_sezon_z_api_tylko_sezon_zasadniczy(self):
        gry = {"2025-10-08": [_gra(1, "2025-10-08", COL, SJS, 4, 2), _gra(9, "2025-10-08", COL, ANA, 1, 0, typ=1)],
               "2025-10-20": [_gra(2, "2025-10-20", SJS, COL, 3, 3 + 1, "OT")],
               "2026-04-10": [_gra(3, "2026-04-10", ANA, COL)]}
        w = H.pobierz_sezon(2025, _api(gry))
        self.assertEqual([x["id"] for x in w], [1, 2, 3])  # mecz przedsezonowy (gameType 1) pominięty
        self.assertEqual((w[0]["dom"], w[0]["gosc"], w[0]["dom_gole"], w[0]["koniec"]),
                         ("Colorado Avalanche", "San Jose Sharks", 4, "REG"))
        self.assertEqual((w[2]["stan"], w[2]["dom_gole"]), ("FUT", ""))
        self.assertEqual(H.pobierz_sezon(2004, _api({}, "2005-10-05", "2006-04-18")), [])  # lockout 2004/05

    def test_cache_zakonczonych_sezonow(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "nhl"))
            for rok in range(C.HOKEJ_OD, 2025):
                H._zapisz_sezon(os.path.join(tmp, "nhl", f"sezon_{rok}.csv"), [])
            H._zapisz_sezon(os.path.join(tmp, "nhl", "sezon_2023.csv"),
                            [_wiersz(5, "2024-01-10", COL, SJS, 2, 1, sezon=2023)])
            wywolania = []

            def pobierz(url):
                wywolania.append(url)
                return _api({"2025-10-08": [_gra(1, "2025-10-08", COL, SJS, 4, 2)]})(url)

            w = H.wczytaj(tmp, dt.date(2025, 12, 1), pobierz)
            # z cache: wszystko do 2023/24; z API: poprzedni sezon bez pliku (2024) i bieżący (2025)
            self.assertTrue({x.split("/")[-1][:4] for x in wywolania} >= {"2025", "2026"})
            self.assertFalse(any(x.endswith("/2024-01-20") for x in wywolania))  # 2023/24 tylko z cache
            self.assertEqual([x["id"] for x in w], ["5", 1])
            self.assertTrue(os.path.exists(os.path.join(tmp, "nhl", "sezon_2025.csv")))


class TestSerie(unittest.TestCase):
    def test_trafiony(self):
        self.assertTrue(H.trafiony("X", 3, 2, "OT"))      # dogrywka = remis po 60 min
        self.assertTrue(H.trafiony("W1", 3, 2, "SO"))     # zwycięzca meczu licząc karne
        self.assertFalse(H.trafiony("1", 3, 2, "OT"))
        self.assertTrue(H.trafiony("X2", 1, 1, "REG"))    # dawny remis
        self.assertTrue(H.trafiony("O5.5", 4, 2, "REG"))
        self.assertTrue(H.trafiony("U5.5", 3, 2, "REG"))

    def test_seria_gospodarza_i_typ_meczu(self):
        wiersze = [_wiersz(i, f"20{18 + i}-11-0{1 + i % 2}", COL, SJS, 4, 1, sezon=2018 + i) for i in range(7)]
        wiersze += [_wiersz(20 + i, f"20{18 + i}-12-01", SJS, COL, 2, 3, "OT", sezon=2018 + i) for i in range(7)]
        wiersze += [_wiersz(99, "2025-11-20", COL, SJS, "", "", sezon=2025, stan="FUT")]
        gry = H.mecze_z_wierszy(wiersze)
        h = H.policz(gry, dt.date(2025, 11, 20), dt.date(2025, 11, 20))
        p = h.pozycje[0]
        teksty = [f.tekst for f in p.fakty]
        self.assertIn("Colorado Avalanche wygrał u siebie z San Jose Sharks 7 razy z rzędu w 60 min (od 2018 r.)",
                      teksty)
        self.assertIn("Colorado Avalanche wygrał z San Jose Sharks 14 razy z rzędu, licząc dogrywki i karne "
                      "(u siebie i na wyjeździe, od 2018 r.)", teksty)
        # ta sama drużyna i układ: tylko najmocniejsza seria (bez osobnego „nie przegrał” i „licząc dogrywki” u siebie)
        self.assertEqual(sum(1 for f in p.fakty if f.uklad == "u" and f.typ in ("1", "W1", "1X")), 1)
        self.assertEqual(p.ostateczny.typ, "W1")          # najdłuższa seria: 14 wygranych z dogrywkami
        self.assertTrue(p.dluga_historia)
        self.assertEqual([o.data.isoformat() for o in p.ostatnie][:2], ["2024-12-01", "2024-11-01"])


class TestStrona(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        with open(os.path.join(self.tmp, "england.csv"), "w", encoding="utf-8") as f:
            f.write("Date,Season,home,visitor,hgoal,vgoal,tier\n2024-10-10,2024,Luton Town,Sheffield United,1,0,2\n")
        dl._TERMINARZ.clear()

    def tearDown(self):
        self._tmp.cleanup()

    def test_kafelek_hokej(self):
        wiersze = [_wiersz(i, f"20{18 + i}-11-01", COL, SJS, 4, 1, sezon=2018 + i) for i in range(7)]
        wiersze += [_wiersz(52, "2026-11-04", COL, SJS, "", "", sezon=2026, stan="FUT"),  # rozegrany, bez wyniku
                    _wiersz(50, "2026-11-05", COL, SJS, 5, 2, sezon=2026),
                    _wiersz(51, "2026-11-06", ANA, SJS, "", "", sezon=2026, stan="FUT")]
        hokej = H.policz(H.mecze_z_wierszy(wiersze), dt.date(2026, 10, 30), dt.date(2026, 11, 12))
        wyniki = pd.DataFrame([{"Date": pd.Timestamp("2026-09-01"), "Season": 2026, "home": "Luton",
                                "visitor": "Sheffield Utd", "hgoal": 1, "vgoal": 1, "tier": 2}])
        term = [dl.Mecz(dt.datetime(2026, 11, 6, 20, 45), "Championship", "Luton", "Sheffield Utd")]
        html = os.path.join(self.tmp, "index.html")
        html2 = os.path.join(self.tmp, "bez", "index.html")
        typowe = pd.DataFrame(columns=["1", "X", "2", "O", "B"], dtype=float)
        with mock.patch.object(dl, "fd_dane", return_value=(wyniki, term)), \
                mock.patch("smaczki.rules.stawki_sezonow", return_value=typowe), \
                mock.patch.object(H, "zbierz", return_value=hokej) as zbierz, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            main(["dzis", "--dzis", "2026-11-06", "--hokej", "--zrodlo", "fd", "--dane", self.tmp, "--html", html,
                  "--raport", os.path.join(self.tmp, "r.txt")])
            main(["dzis", "--dzis", "2026-11-06", "--zrodlo", "fd", "--dane", self.tmp, "--html", html2,
                  "--raport", os.path.join(self.tmp, "r.txt")])
        self.assertEqual(zbierz.call_count, 1)            # udawana data bez --hokej – bez pobierania NHL
        with open(html, encoding="utf-8") as f:
            strona = f.read()
        self.assertIn('class="kafel sport hokej" data-k="hokej"', strona)
        self.assertIn('<div class="kraj" data-k="hokej" hidden>', strona)
        self.assertIn("Colorado Avalanche wygrał z San Jose Sharks 7 razy z rzędu w 60 min", strona)
        self.assertIn('data-ul="2026-11-05|Colorado Avalanche|San Jose Sharks"', strona)  # ♡ ulubione także w hokeju
        self.assertIn('<span class="rez">5:2</span> <span class="wyn ok">✔ siadło</span>', strona)  # wynik i werdykt
        self.assertIn("✔ utrzymała się", strona)
        self.assertIn("brak smaczków (1 mecz)", strona)                              # 6.11: mecz NHL bez serii
        self.assertIn("Hokej (NHL):", strona)                                        # pozycja w „Skąd dane”
        # miniony dzień: które serie przetrwały, a które padły (nad kafelkami i w panelu hokeja)
        self.assertIn('🏒 NHL: serie <span class="ok">✔ utrzymało się 1</span>', strona)
        self.assertIn('<p class="spr-n ok">✔ Przetrwały (1)</p>', strona)
        self.assertIn("<b>Colorado Avalanche – San Jose Sharks 5:2</b><br>Colorado Avalanche wygrał z San Jose Sharks "
                      "7 razy z rzędu w 60 min, u siebie i na wyjeździe (od 2018 r.) → "
                      '<span class="ok">trwa, teraz 8</span>', strona)
        self.assertIn("⏳ Czekają na wynik: Colorado Avalanche – San Jose Sharks.", strona)  # 4.11
        # 📊 tabele: NHL (sezon 2026/27: jeden mecz z wynikiem) i Championship z terminarza piłkarskiego
        tabele = json.loads(re.search(r"var TABELE = (\{.*?\});</script>", strona).group(1))
        self.assertEqual(tabele["hokej"]["w"][0][:4], ["Colorado Avalanche", 1, 0, 0])
        self.assertEqual(tabele["E1"]["w"][0][:4], ["Luton Town", 0, 1, 0])  # nazwy z archiwum, jak w kartach
        self.assertIn('<details class="tab" data-t="hokej"><summary>📊 Tabela i statystyki</summary>', strona)
        with open(os.path.join(self.tmp, "stan.json"), encoding="utf-8") as f:     # dla „Czekanie na terminarz”
            self.assertEqual([(m["sport"], m["data"], m["id"]) for m in json.load(f)["czekaja"]],
                             [("hokej", "2026-11-04", "52")])
        with open(html2, encoding="utf-8") as f:
            self.assertNotIn('data-k="hokej"', f.read())


if __name__ == "__main__":
    unittest.main()
