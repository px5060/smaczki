"""Futbol amerykański (NFL): archiwum FiveThirtyEight, nflverse z kursami, serie, zwrot i pasek „🏈 … · NFL”."""
import datetime as dt
import unittest

from smaczki import nfl as N
from smaczki import report as R
from smaczki import sporty as S

ARCH = ("date,season,neutral,playoff,team1,team2,elo1,elo2,elo_prob1,score1,score2,result1\n"
        "1975-10-05,1975,0,0,OAK,SD,1,1,0.5,6,0,1\n"      # Oakland -> Las Vegas Raiders, San Diego -> LA Chargers
        "1947-10-05,1947,0,0,CLE,BCL,1,1,0.5,28,0,1\n"    # AAFC – pomijamy
        "1948-10-05,1948,0,0,CHI,GB,1,1,0.5,7,6,1\n"
        "1976-01-04,1975,0,1,OAK,SD,1,1,0.5,6,0,1\n"      # play-off – pomijamy
        "1925-10-05,1925,0,0,PTB,CHI,1,1,0.5,0,7,0\n"     # drużyna, której już nie ma
        "2000-10-05,2000,0,0,OAK,SD,1,1,0.5,6,0,1\n")     # od 1999 – z nflverse

POLA = ("game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location,"
        "result,total,overtime,away_moneyline,home_moneyline")


def _nv(wiersze):
    return POLA + "\n" + "\n".join(wiersze) + "\n"


class TestDane(unittest.TestCase):
    def test_kurs(self):
        self.assertEqual((N.kurs("-150"), N.kurs("130"), N.kurs(""), N.kurs("NA")), (1.667, 2.3, "", ""))

    def test_archiwum(self):
        w = N.archiwum(ARCH)
        self.assertEqual([(x["data"], x["dom"], x["gosc"]) for x in w], [("1975-10-05", "LV", "LAC"),
                                                                         ("1948-10-05", "CHI", "GB")])

    def test_nflverse(self):
        w = N.nflverse(_nv([
            "2005_01_SD_OAK,2005,REG,1,2005-09-11,Sunday,16:15,SD,20,OAK,23,Home,3,43,1,,",
            "2026_17_DEN_NE,2026,REG,17,2027-01-03,Sunday,20:20,DEN,,NE,,Home,,,,-142,120",
            "2026_19_X_Y,2026,WC,19,2027-01-16,Saturday,16:30,DEN,,NE,,Home,,,,,"]))
        self.assertEqual(len(w), 2)                                         # bez play-offów
        self.assertEqual((w[0]["dom"], w[0]["gosc"], w[0]["koniec"]), ("LV", "LAC", "OT"))
        m = N.mecze_z_wierszy(w)[1]
        self.assertEqual((m.h, m.v, m.wynik, m.kursy), ("New England Patriots", "Denver Broncos", None,
                                                       {"1": 2.2, "2": 1.704}))
        self.assertEqual(m.start, dt.datetime(2027, 1, 4, 2, 20))           # 20:20 czasu wschodniego = 2:20 w Polsce


class TestSerie(unittest.TestCase):
    def _gry(self):
        w = [f"{2010 + i}_X_DAL_NYG{i},{2010 + i},REG,1,{2010 + i}-10-0{1 + i % 5},Sunday,13:00,NYG,10,DAL,20,"
             f"Home,10,30,0,200,-250" for i in range(9)]                    # Dallas wygrywa u siebie po kursie 1.40
        w.append("2026_17_NYG_DAL,2026,REG,17,2027-01-03,Sunday,13:00,NYG,,DAL,,Home,,,,180,-220")
        return N.mecze_z_wierszy(N.nflverse(_nv(w)))

    def test_seria_kurs_zwrot(self):
        gry = self._gry()
        w = N.policz(gry, dt.date(2027, 1, 3), dt.date(2027, 1, 3))
        p = w.pozycje[0]
        self.assertIn("Dallas Cowboys wygrał z New York Giants 9 razy z rzędu, u siebie i na wyjeździe (od 2010 r.)",
                      [f.tekst for f in p.fakty])
        karta = S.karta(p)
        self.assertIn("wygra Dallas Cowboys (licząc dogrywkę) · kurs 1.46", karta)  # kurs na typ meczu
        # zwrot na historii: typ (Dallas) trafiał zawsze po kursie 1.40
        w2 = N.policz(gry, dt.date(2027, 1, 1), dt.date(2027, 1, 5))
        n, zysk, od = w2.zwrot
        self.assertAlmostEqual(zysk / n, 0.4, places=3)
        self.assertIn("dała zwrot +40,0%", S.dane_html(w2))

    def test_pasek(self):
        w = N.policz(self._gry(), dt.date(2027, 1, 1), dt.date(2027, 1, 5))
        strona = R._kafle_html([], {"kraje": []}, None, [w], dt.date(2027, 1, 3), False)
        self.assertIn('class="kafel sport nfl" data-k="nfl"', strona)
        self.assertIn("🏈 Futbol amerykański · NFL", strona)
        # dzień bez meczów NFL: szary pasek odsyła do najbliższego dnia z meczami (kliknięcie – przejście)
        pusty = R._kafle_html([], {"kraje": []}, None, [w], dt.date(2027, 1, 1), False)
        self.assertIn('data-k="nfl" data-idz="2027-01-03"', pusty)
        self.assertIn("brak meczów tego dnia · najbliższe: nd 03.01 ›", pusty)


if __name__ == "__main__":
    unittest.main()
