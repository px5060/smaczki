"""Koszykówka (NBA): strony Basketball-Reference, pamięć miesięcy, serie par i pasek „🏀 Koszykówka · NBA”."""
import contextlib
import datetime as dt
import io
import os
import tempfile
import unittest
from unittest import mock

import pandas as pd

from smaczki import config as C
from smaczki import data_loader as dl
from smaczki import kosz as K
from smaczki.cli import main


def _wiersz(data, gosc, gpkt, dom, dpkt, czas="7:30p", ot="", uwagi=""):
    d = dt.date.fromisoformat(data)
    return (f'<tr ><th scope="row" class="left " data-stat="date_game" ><a href="#">{d:%a, %b} {d.day}, {d.year}</a></th>'
            f'<td data-stat="game_start_time" >{czas}</td><td data-stat="visitor_team_name" ><a>{gosc}</a></td>'
            f'<td data-stat="visitor_pts" >{gpkt}</td><td data-stat="home_team_name" ><a>{dom}</a></td>'
            f'<td data-stat="home_pts" >{dpkt}</td><td data-stat="box_score_text" ></td>'
            f'<td data-stat="overtimes" >{ot}</td><td data-stat="game_remarks" >{uwagi}</td></tr>')


def _strona(wiersze, rok=2027, miesiace=("october", "november", "december")):
    linki = "".join(f'<a href="/leagues/NBA_{rok}_games-{m}.html">{m}</a>' for m in miesiace)
    return (f'<html>{linki}<table id="schedule"><thead><tr><th data-stat="date_game">Date</th></tr></thead><tbody>'
            + "".join(wiersze) + "</tbody></table></html>").encode()


class TestStronyBR(unittest.TestCase):
    def test_miesiac_i_koniec_sezonu(self):
        w, koniec = K.parsuj_miesiac(_strona([
            _wiersz("2026-04-12", "Washington Wizards", 98, "Cleveland Cavaliers", 120, czas="1:00p"),
            _wiersz("2026-04-12", "Utah Jazz", 101, "Sacramento Kings", 99, ot="OT"),
            _wiersz("2026-04-15", "Miami Heat", 100, "Chicago Bulls", 90, uwagi="Play-In Game"),
            _wiersz("2026-04-20", "Miami Heat", 100, "Boston Celtics", 90)]).decode(), 2025)
        self.assertTrue(koniec)                                    # od play-in: już nie sezon zasadniczy
        self.assertEqual(len(w), 2)
        self.assertEqual((w[0]["dom"], w[0]["gosc"], w[0]["dom_pkt"], w[0]["start"]),
                         ("Cavaliers", "Wizards", "120", "2026-04-12T19:00"))  # 13:00 czasu wschodniego = 19:00 w Polsce
        self.assertEqual(w[1]["koniec"], "OT")
        w, koniec = K.parsuj_miesiac(_strona([_wiersz("2016-04-13", "Utah Jazz", 1, "Los Angeles Lakers", 2),
                                             "<tr class='thead'><th colspan='12'>Playoffs</th></tr>",
                                             _wiersz("2016-04-16", "Utah Jazz", 1, "Los Angeles Lakers", 2)]).decode(),
                                     2015)
        self.assertEqual((len(w), koniec), (1, True))             # starsze sezony: wiersz „Playoffs”
        self.assertEqual(K.miesiace_sezonu(_strona([]).decode(), 2027), ["october", "november", "december"])
        self.assertEqual(K.miesiace_sezonu(_strona([], 2020, ("october-2019", "march", "july")).decode(), 2020),
                         ["october-2019", "march", "july"])
        self.assertEqual(K._zakres("october-2019", 2019), (dt.date(2019, 10, 1), dt.date(2019, 10, 31)))
        w, _ = K.parsuj_miesiac(_strona([
            _wiersz("2023-12-07", "Indiana Pacers", 128, "Milwaukee Bucks", 119, uwagi="In-Season Tournament"),
            _wiersz("2023-12-07", "Los Angeles Lakers", 133, "New Orleans Pelicans", 89, uwagi="In-Season Tournament"),
            _wiersz("2023-12-09", "Indiana Pacers", 109, "Los Angeles Lakers", 123, uwagi="In-Season Tournament"),
            _wiersz("2023-12-11", "Utah Jazz", 1, "Sacramento Kings", 2)]).decode(), 2023)
        self.assertEqual([x["data"] for x in w], ["2023-12-07", "2023-12-07", "2023-12-11"])  # bez finału pucharu
        with self.assertRaises(ValueError):
            K.parsuj_miesiac(_strona([_wiersz("2026-11-01", "Las Vegas Aces", 1, "Utah Jazz", 2)]).decode(), 2026)

    def test_pamiec_miesiecy(self):
        strony = {"": _strona([]),
                  "-october": _strona([_wiersz("2026-10-22", "Washington Wizards", 98, "Cleveland Cavaliers", 120)]),
                  "-november": _strona([_wiersz("2026-11-03", "Brooklyn Nets", 98, "New York Knicks", 110)]),
                  "-december": _strona([_wiersz("2026-12-27", "Brooklyn Nets", "", "New York Knicks", "")])}
        pobrane = []

        def pobierz(url, timeout=60):
            m = url.split("_games")[1].replace(".html", "")
            pobrane.append(m)
            return strony[m]

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(C, "KOSZ_PRZERWA_S", 0):
            teraz = dt.datetime(2026, 12, 27, 12, 0)
            w = K.wczytaj_sezon(tmp, 2026, teraz, pobierz)
            self.assertEqual([x["data"] for x in w], ["2026-10-22", "2026-11-03", "2026-12-27"])
            self.assertEqual(pobrane, ["", "-october", "-november", "-december"])
            pobrane.clear()
            K.wczytaj_sezon(tmp, 2026, teraz + dt.timedelta(minutes=10), pobierz)
            self.assertEqual(pobrane, [])                        # wszystko świeże
            K.wczytaj_sezon(tmp, 2026, teraz + dt.timedelta(hours=2), pobierz)
            self.assertEqual(pobrane, ["-december"])             # tylko bieżący miesiąc; zakończone – nigdy


class TestSerieNBA(unittest.TestCase):
    def test_seria_i_typ(self):
        w = [{"sezon": 2018 + i, "data": f"{2019 + i}-01-10", "start": "", "dom": "Cavaliers", "gosc": "Wizards",
              "dom_pkt": "110", "gosc_pkt": "100", "koniec": ""} for i in range(7)]
        w += [{"sezon": 2018 + i, "data": f"{2019 + i}-02-10", "start": "", "dom": "Wizards", "gosc": "Cavaliers",
               "dom_pkt": "100", "gosc_pkt": "104", "koniec": "OT"} for i in range(7)]
        w += [{"sezon": 2018 + i, "data": f"{2019 + i}-03-10", "start": "", "dom": "Knicks", "gosc": "Nets",
               "dom_pkt": "100", "gosc_pkt": "90" if i % 2 else "120", "koniec": ""} for i in range(7)]
        w.append({"sezon": 2026, "data": "2026-12-27", "start": "2026-12-28T00:00", "dom": "Cavaliers",
                  "gosc": "Wizards", "dom_pkt": "", "gosc_pkt": "", "koniec": ""})
        h = K.policz(K.mecze_z_wierszy(w), dt.date(2026, 12, 27), dt.date(2026, 12, 27))
        p = h.pozycje[0]
        self.assertIn("Cleveland Cavaliers wygrał z Washington Wizards 14 razy z rzędu, u siebie i na wyjeździe "
                      "(od 2019 r.)", [f.tekst for f in p.fakty])
        self.assertEqual(p.ostateczny.typ, "1")
        self.assertTrue(K.trafiony("2", 99, 101))


class TestStrona(unittest.TestCase):
    def test_pasek_nba(self):
        w = [{"sezon": 2018 + i, "data": f"{2019 + i}-01-10", "start": "", "dom": "Cavaliers", "gosc": "Wizards",
              "dom_pkt": "110", "gosc_pkt": "100", "koniec": ""} for i in range(8)]
        w.append({"sezon": 2026, "data": "2026-11-06", "start": "2026-11-07T01:00", "dom": "Cavaliers",
                  "gosc": "Wizards", "dom_pkt": "", "gosc_pkt": "", "koniec": ""})
        nba = K.policz(K.mecze_z_wierszy(w), dt.date(2026, 10, 30), dt.date(2026, 11, 12))
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "england.csv"), "w", encoding="utf-8") as f:
                f.write("Date,Season,home,visitor,hgoal,vgoal,tier\n2024-10-10,2024,Luton Town,Sheffield United,1,0,2\n")
            dl._TERMINARZ.clear()
            wyniki = pd.DataFrame([{"Date": pd.Timestamp("2026-09-01"), "Season": 2026, "home": "Luton",
                                    "visitor": "Sheffield Utd", "hgoal": 1, "vgoal": 1, "tier": 2}])
            term = [dl.Mecz(dt.datetime(2026, 11, 6, 20, 45), "Championship", "Luton", "Sheffield Utd")]
            html = os.path.join(tmp, "index.html")
            typowe = pd.DataFrame(columns=["1", "X", "2", "O", "B"], dtype=float)
            with mock.patch.object(dl, "fd_dane", return_value=(wyniki, term)), \
                    mock.patch("smaczki.rules.stawki_sezonow", return_value=typowe), \
                    mock.patch.object(K, "zbierz", return_value=nba), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                main(["dzis", "--dzis", "2026-11-06", "--kosz", "--zrodlo", "fd", "--dane", tmp, "--html", html,
                      "--raport", os.path.join(tmp, "r.txt")])
            with open(html, encoding="utf-8") as f:
                strona = f.read()
        self.assertIn('class="kafel sport kosz" data-k="kosz"', strona)
        self.assertIn("🏀 Koszykówka · NBA", strona)
        self.assertIn("Cleveland Cavaliers wygrał z Washington Wizards 8 razy z rzędu", strona)
        self.assertIn("sob 01:00", strona)                         # pt w USA, po północy czasu polskiego
        self.assertIn("Koszykówka (NBA):", strona)                 # pozycja w „Skąd dane”
        self.assertNotIn('data-k="hokej"', strona)                 # hokej nie był wymuszony


if __name__ == "__main__":
    unittest.main()
