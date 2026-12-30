"""Baseball (MLB): odpowiedź API, pamięć sezonów, serie par i pasek „⚾ Baseball · MLB” (poza sezonem – bez paska)."""
import datetime as dt
import json
import tempfile
import unittest
from unittest import mock

from smaczki import config as C
from smaczki import mlb as B
from smaczki import report as R


def _gra(pk, data, dom, gosc, hp=None, ap=None, st="F", czas="23:05:00Z", nazwy=None):
    nazwy = nazwy or {}
    return {"gamePk": pk, "gameDate": f"{data}T{czas}", "officialDate": data, "season": data[:4],
            "status": {"codedGameState": st},
            "teams": {"home": {"team": {"id": dom, "name": nazwy.get(dom, f"T{dom}")}, "score": hp},
                      "away": {"team": {"id": gosc, "name": nazwy.get(gosc, f"T{gosc}")}, "score": ap}}}


def _odp(gry):
    return {"dates": [{"date": g["officialDate"], "games": [g]} for g in gry]}


class TestApi(unittest.TestCase):
    def test_przelozone_odwolane(self):
        m = B.mecze_sezonu(_odp([
            _gra(1, "2026-05-01", 112, 115, None, None, st="D"),        # przełożony …
            _gra(1, "2026-05-02", 112, 115, 5, 3),                       # … i rozegrany dzień później
            _gra(2, "2026-05-03", 112, 115, None, None, st="D"),        # przełożony bez nowego terminu
            _gra(3, "2026-05-04", 112, 115, None, None, st="C"),        # odwołany
            _gra(4, "2026-05-05", 115, 112, None, None, st="S")]))      # zaplanowany
        self.assertEqual([(x["id"], x["data"], x["dom_pkt"]) for x in m], [(1, "2026-05-02", 5), (4, "2026-05-05", None)])

    def test_pamiec_sezonow(self):
        zapytania = []

        def pobierz(url, timeout=60):
            rok = int(url.split("season=")[1][:4])
            zapytania.append(rok)
            return json.dumps(_odp([_gra(rok, f"{rok}-06-01", 112, 115, 4, 2)] if rok < 2026 else
                                   [_gra(9, "2026-06-01", 112, 115, None, None, st="S")])).encode()

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(C, "MLB_OD", 2024):
            teraz = dt.datetime(2026, 5, 30, 12)
            self.assertEqual(len(B.wczytaj(tmp, teraz, pobierz)), 3)
            self.assertEqual(zapytania, [2024, 2025, 2026])
            zapytania.clear()
            B.wczytaj(tmp, teraz + dt.timedelta(minutes=10), pobierz)
            self.assertEqual(zapytania, [])                      # wszystko świeże
            B.wczytaj(tmp, teraz + dt.timedelta(hours=1), pobierz)
            self.assertEqual(zapytania, [2026])                  # tylko bieżący sezon (mecz za 2 dni); zakończone – nigdy


class TestSerieIStrona(unittest.TestCase):
    def _wynik(self, od, do):
        nazwy = {112: "Chicago Cubs", 115: "Colorado Rockies"}
        gry = [_gra(i, f"{2019 + i}-06-0{1 + j}", 112, 115, 6, 2, nazwy=nazwy) for i in range(4) for j in range(2)]
        gry.append(_gra(99, "2026-06-15", 112, 115, None, None, st="S", nazwy=nazwy))
        wiersze = []
        for g in gry:  # każdy mecz osobno (jak z kolejnych sezonów API)
            g = dict(g, gamePk=g["gamePk"] * 10 + int(g["officialDate"][-1]))
            wiersze += B.mecze_sezonu(_odp([g]))
        return B.policz(B.mecze_z_wierszy(wiersze), od, do)

    def test_seria_i_pasek(self):
        w = self._wynik(dt.date(2026, 6, 10), dt.date(2026, 6, 20))
        p = w.pozycje[0]
        self.assertIn("Chicago Cubs wygrał z Colorado Rockies 8 razy z rzędu, u siebie i na wyjeździe (od 2019 r.)",
                      [f.tekst for f in p.fakty])
        self.assertEqual((p.ostateczny.typ, p.mecz.start), ("1", dt.datetime(2026, 6, 16, 1, 5)))  # 23:05 UTC
        strona = R._kafle_html([], {"kraje": []}, None, [w], dt.date(2026, 6, 15), False)
        self.assertIn('class="kafel sport mlb" data-k="mlb"', strona)
        self.assertIn("⚾ Baseball · MLB", strona)

    def test_poza_sezonem_szary_pasek(self):
        w = self._wynik(dt.date(2026, 12, 23), dt.date(2027, 1, 5))
        self.assertEqual(w.pozycje, [])
        strona = R._kafle_html([], {"kraje": []}, None, [w], dt.date(2026, 12, 30), False)
        self.assertIn('class="kafel sport mlb pusty" data-k="mlb" disabled', strona)
        self.assertIn("przerwa między sezonami (ostatni mecz 02.06.2022)", strona)


if __name__ == "__main__":
    unittest.main()
