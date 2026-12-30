"""Panel „📊 Tabela i statystyki”: tabele lig z naszych danych (piłka, NHL, NBA/MLB/NFL) i ich miejsce na stronie."""
import datetime as dt
import unittest

import pandas as pd

from smaczki import hokej as H
from smaczki import report as R
from smaczki import sporty as S
from smaczki import tabele as T
from smaczki.data_loader import StanLigi


class TestWiersze(unittest.TestCase):
    def test_pilka(self):
        w = T.wiersze([("A", "B", 2, 0, ""), ("B", "C", 1, 1, ""), ("C", "A", 3, 1, ""), ("A", "B", 1, 1, "")], "pilka")
        # A: W, P, R = 4 pkt, 4:4; C: R, W = 4 pkt, 4:2 -> C wyżej (różnica bramek); B: P, R, R = 2 pkt
        self.assertEqual([x[0] for x in w], ["C", "A", "B"])
        self.assertEqual(w[1], ["A", 1, 1, 1, 4, 4, 2, 0, 0, 1, 1, 1, "WPR"][:1] + [1, 1, 1, 4, 4, 1, 1, 0, 0, 0, 1, "WPR"])

    def test_nhl(self):
        w = T.wiersze([("A", "B", 3, 2, "OT"), ("B", "A", 4, 1, "REG"), ("C", "B", 2, 1, "SO")], "nhl")
        b = next(x for x in w if x[0] == "B")
        self.assertEqual(b[1:4], [1, 2, 0])          # W 1, PD 2 (po dogrywce i karnych), P 0 -> 4 pkt
        self.assertEqual([x[0] for x in w], ["B", "C", "A"])  # B 4 pkt; C i A po 2 pkt – C mniej meczów
        self.assertEqual(b[12], "RWR")

    def test_proc_i_forma(self):
        mecze = [("A", "B", 100, 90, "")] * 7 + [("B", "A", 100, 90, "")]
        w = T.wiersze(mecze, "proc")
        self.assertEqual(([x[0] for x in w], w[0][12]), (["A", "B"], "WWWWP"))


class TestTabele(unittest.TestCase):
    def test_pilka_biezacy_sezon(self):
        hist = pd.DataFrame({"Date": pd.to_datetime(["2025-05-01", "2026-08-20", "2026-08-27", "2026-08-27"]),
                             "Season": [2024, 2026, 2026, 2026], "home": ["X", "A", "B", "Y"],
                             "visitor": ["Y", "B", "A", "Z"], "hgoal": [5, 1, 0, 2], "vgoal": [0, 0, 0, 2],
                             "tier": [1, 1, 1, 2]})

        class Dane:
            pass
        d = Dane()
        d.hist, d.ligi = hist, [StanLigi("E0", "Premier League", 1)]
        t = T.pilka([d])["E0"]
        self.assertEqual((t["n"], t["s"], t["po"], t["r"]), ("Premier League", "2026/27", "27.08.2026", "pilka"))
        self.assertEqual([x[0] for x in t["w"]], ["A", "B"])  # bez sezonu 2024 i bez 2. ligi

    def test_nhl_na_stronie(self):
        gry = [S.Mecz(dt.date(2026, 10, d), None, 2026, "CAR", "PIT", "Carolina Hurricanes", "Pittsburgh Penguins",
                      (4, 1, "REG"), str(d)) for d in range(1, 6)]
        gry.append(S.Mecz(dt.date(2026, 11, 4), None, 2026, "CAR", "PIT", "Carolina Hurricanes",
                          "Pittsburgh Penguins", None, "9"))
        w = S.policz(H.SPORT, gry, dt.date(2026, 11, 4), dt.date(2026, 11, 4))
        self.assertEqual((w.tabela["s"], w.tabela["r"], w.tabela["w"][0][:4]),
                         ("2026/27", "nhl", ["Carolina Hurricanes", 5, 0, 0]))
        karta = S.karta(w.pozycje[0])
        self.assertIn('<details class="tab" data-t="hokej"><summary>📊 Tabela i statystyki</summary>', karta)
        _, panel = S.kafel(w, dt.date(2026, 11, 4), False)
        self.assertIn("📊 Tabela ligi", panel)
        self.assertIn('details.tab', R.TABELE_JS)  # skrypt panelu (cała strona – test_hokej)

    def test_js_bezpieczny(self):
        self.assertNotIn("</script>", T.js({"x": {"n": "</script><b>"}}))


if __name__ == "__main__":
    unittest.main()
