#!/usr/bin/env bash
# Czekanie na nowy terminarz football-data.co.uk i na wyniki NHL/NBA (workflow „Czekanie na terminarz”).
# Co CO_ILE sekund: data pliku fixtures.csv (nagłówek Last-Modified) porównana z ostatnią udaną albo trwającą
# aktualizacją strony („Smaczki dnia”). Terminarz nowszy niż strona -> uruchomienie „Smaczki dnia”.
# Wyniki NHL/NBA: strona zapisuje stan.json z meczami ze smaczkami, które czekają na wynik; gdy źródło już go ma
# (.github/wyniki.py), też uruchamia „Smaczki dnia” – rano widać, które serie przetrwały, a które padły.
# Koniec: gdy dzisiejszy terminarz jest już na stronie i nic nie czeka na wynik, po KONIEC_UTC albo – przed limitem
# 6 h zadania GitHuba – przekazanie czekania nowemu uruchomieniu tego workflow.
# Zmienne: GH_TOKEN, REPO, REF, URL, STAN, KONIEC_UTC, CO_ILE; NA_SUCHO=1 – tylko wypisuje, nic nie uruchamia (test).
set -u

start=$(date +%s)
koniec=$(date -u -d "today ${KONIEC_UTC:-18:00}" +%s)
limit=$((start + ${LIMIT_MIN:-330} * 60))
dzis=$(date -u +%F)

uruchom() {  # $1 = plik workflow
  if [ "${NA_SUCHO:-0}" = 1 ]; then echo "  [na sucho] uruchomiłbym $1"; return 0; fi
  gh api -X POST "repos/$REPO/actions/workflows/$1/dispatches" -f ref="$REF"
}

while :; do
  lm=$(curl -sSIL -m 30 "$URL" | tr -d '\r' | grep -i '^last-modified:' | tail -1 | cut -d' ' -f2-)
  ost=$(gh api "repos/$REPO/actions/workflows/smaczki.yml/runs?per_page=20" \
        --jq '[.workflow_runs[] | select(.conclusion != "failure" and .conclusion != "cancelled")][0].created_at // ""' \
        2>/dev/null) || ost=""
  lm_s=$(date -u -d "$lm" +%s 2>/dev/null) || lm_s=""
  ost_s=$(date -u -d "$ost" +%s 2>/dev/null) || ost_s=""
  terminarz=0   # 1 – dzisiejszy terminarz jest na stronie albo właśnie się liczy
  uruchomiono=0
  if [ -z "$lm" ] || [ -z "$lm_s" ] || [ -z "$ost" ] || [ -z "$ost_s" ]; then
    echo "$(date -u +%H:%M) brak daty terminarza ('$lm') albo listy aktualizacji ('$ost') – sprawdzę ponownie."
  else
    swiezy=1
    if [ "$lm_s" -gt "$ost_s" ]; then
      echo "$(date -u +%H:%M) terminarz z $lm, strona z $ost – uruchamiam „Smaczki dnia”."
      if uruchom smaczki.yml; then uruchomiono=1
      else swiezy=0; echo "  nie udało się uruchomić – spróbuję przy następnym sprawdzeniu."; fi
    fi
    if [ "$swiezy" = 1 ] && [ "$(date -u -d "$lm" +%F)" = "$dzis" ]; then
      terminarz=1
      echo "$(date -u +%H:%M) dzisiejszy terminarz ($lm) jest na stronie albo właśnie się liczy."
    else
      echo "$(date -u +%H:%M) czekam na dzisiejszy terminarz (ostatni z $lm)."
    fi
  fi
  # wyniki NHL/NBA: 0 – źródło ma nowe wyniki, 1 – mecze jeszcze czekają, 2 – nic nie czeka
  wyniki=2
  if [ -n "${STAN:-}" ]; then
    python3 "$(dirname "$0")/wyniki.py" "$STAN"; wyniki=$?
  fi
  if [ "$wyniki" = 0 ] && [ "$uruchomiono" = 0 ]; then
    # strona i stan.json zmieniają się kilka minut po uruchomieniu – nie uruchamiamy drugi raz zaraz po pierwszym
    if [ -n "$ost_s" ] && [ $(( $(date +%s) - ost_s )) -lt 1200 ]; then
      echo "  aktualizacja strony ruszyła przed chwilą ($ost) – sprawdzę ponownie."
    else
      echo "  uruchamiam „Smaczki dnia” z nowymi wynikami."
      uruchom smaczki.yml || echo "  nie udało się uruchomić – spróbuję przy następnym sprawdzeniu."
    fi
  fi
  if [ "$terminarz" = 1 ] && [ "$wyniki" = 2 ]; then
    echo "Terminarz jest na stronie i nic nie czeka na wynik – koniec czekania."
    exit 0
  fi
  teraz=$(date +%s)
  if [ "$teraz" -ge "$koniec" ]; then
    echo "Po ${KONIEC_UTC:-18:00} UTC – koniec czekania na dziś."
    exit 0
  fi
  if [ "$teraz" -ge "$limit" ]; then
    echo "Limit czasu zadania – przekazuję czekanie nowemu uruchomieniu."
    uruchom terminarz.yml || echo "  nie udało się – czekanie wznowi następny termin harmonogramu."
    exit 0
  fi
  # następne sprawdzenie za CO_ILE s, ale nie później niż limit czasu albo godzina końca
  nast=$((teraz + ${CO_ILE:-1800}))
  [ "$nast" -gt "$limit" ] && nast=$limit
  [ "$nast" -gt "$koniec" ] && nast=$koniec
  sleep $((nast > teraz ? nast - teraz : 1))
done
