# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations
import hashlib
import json
import re
import time
import unicodedata
import zlib


MIN_ANTWORT, MAX_ANTWORT = 20, 4000


FORMAT = "3"


MAX_FRAGE = 200


MAX_WOERTER = 20


AB_STUFE = 8.0


_FUELL = frozenset("""hat haben hatte hatten der die das den dem des ein eine einer eines einen einem ist sind war waren es gibt
bitte mal denn eigentlich ungefaehr zirka circa ca etwa so von in im am kannst koenntest du sag sage sagen weisst
wie wieviel
is are were be been the a an of to do does did please""".split())
_EN_FRAGE = frozenset("who what when where which how why".split())


_ZEIT = frozenset("""heute morgen gestern uebermorgen jetzt aktuell aktuelle aktuellen derzeit momentan gerade neueste neuesten neuester
letzte letzten letzter naechste naechsten kommende kommenden diese dieses diesen dieser woche wochenende monat jahr wetter news nachrichten
schlagzeilen live preis preise kurs kurse uhr uhrzeit datum spiel spiele tabelle ergebnis ergebnisse stand
today tomorrow yesterday tonight now current currently latest recent recently newest next last upcoming this week weekend month year weather
headlines price prices rate rates time date game games match score scores result results standings""".split())


_PERSON = frozenset("""ich mein meine meinen meinem meiner meines mich mir wir unser unsere unseren unserem uns dein deine deinen deinem dich dir
i me my mine we our ours us you your yours""".split())


_NIE = _ZEIT | _PERSON


_WANDEL = ("kost", "preis", "gebuehr", "maut", "vignett", "tarif", "ticket", "eintritt", "pflicht", "erlaubt", "verbot", "straf", "bussgeld",
           "frist", "tempolimit", "hoechstgeschwindigkeit", "vorgeschrieb", "gesetz", "mindestalter", "pickerl")


_GESUNDHEIT = ("befund", "arztbrief", "entlassungsbrief", "ambulanzbrief", "laborwert", "blutbild", "diagnos", "anamnese", "histolog",
               "patholog", "sonogra", "roentgenbild", "roentgenbefund", "roentgenaufnahme", "tomogra", "medikament", "ultraschall", "biops")
_GESUNDHEIT_EN = frozenset("diagnosis diagnoses biopsy biopsies radiology mri ct medication medications discharge xray ultrasound".split())


def gesundheit(woerter) -> bool:
    return (any(s in x for x in woerter for s in _GESUNDHEIT) or any(x.startswith("mrt") for x in woerter)
            or any(x in _GESUNDHEIT_EN for x in woerter) or any(x == "x" and y == "ray" for x, y in zip(woerter, woerter[1:])))


_WANDEL_EN = frozenset("""cost costs price prices fee fees toll tolls fare fares tariff tariffs ticket tickets admission mandatory required allowed
legal illegal banned ban law laws rule rules penalty penalties fine fines deadline deadlines limit limits minimum""".split())


def wandelt_sich(woerter) -> bool:
    return any((x.startswith(s) if s == "kost" else s in x) for x in woerter for s in _WANDEL) or any(x in _WANDEL_EN for x in woerter)


_GLEICH = {"einwohnerzahl": "einwohner", "bewohner": "einwohner", "einwohnern": "einwohner", "groesse": "gross", "groess": "gross",
          "hoehe": "hoch", "laenge": "lang", "tiefe": "tief", "breite": "breit", "alter": "alt", "gewicht": "schwer"}


_WEISS_NICHT = re.compile(r"wei(ß|ss) ich (noch )?nicht|keine (gesicherten |verlässlichen )?(informationen|angaben)|nicht (sicher )?sagen|kann ich nicht beantworten"
                          r"|\bI (?:do not|don't|don’t) (?:yet )?know\b|\bI (?:can't|can’t|cannot) (?:say|tell|answer)\b|\bnothing reliable\b"
                          r"|nichts Passendes gefunden", re.I)


def _woerter(text: str) -> list[str]:
    t = unicodedata.normalize("NFKC", str(text or "")).lower()
    t = t.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    t = re.sub(r"\bwie\s+viele?\b", "wieviel", t)
    t = re.sub(r"\bwieviele\b", "wieviel", t)
    return re.findall(r"[a-z0-9]+", t)


_VERGLEICH = frozenset(("als", "oder", "vs", "versus"))


def frage_taugt(nachrichten, *, frisch: bool = False, skill=None, zuhause=None) -> str:
    if frisch or skill or zuhause or not isinstance(nachrichten, list) or len(nachrichten) != 1:
        return ""
    n = nachrichten[0]
    if not isinstance(n, dict) or n.get("role") != "user" or not isinstance(n.get("content"), str):
        return ""
    text = n["content"].strip()
    if not text or len(text) > MAX_FRAGE:
        return ""
    w = _woerter(text)
    if not w or len(w) > MAX_WOERTER or any(x in _NIE for x in w) or wandelt_sich(w) or gesundheit(w):
        return ""
    if any(x in _VERGLEICH for x in w):
        return ""
    return kern_aus(w)


def kern_aus(w: list[str]) -> str:
    englisch = bool(w) and w[0] in _EN_FRAGE
    kern = sorted({_GLEICH.get(x, x) for x in w if x not in _FUELL and not (englisch and x == "was")})
    return " ".join(kern) if len(kern) >= 2 else ""


def schluessel(vereinfacht: str) -> bytes:
    return hashlib.sha256(f"kiplatz-antwortspeicher/{FORMAT}/{vereinfacht}".encode("utf-8")).digest()


_ZWEI_NAMEN = re.compile(r"[A-ZÄÖÜ][a-zäöüß]+[\s-]+[A-ZÄÖÜ][a-zäöüß]+")


def speicher_freigabe(nachrichten, *, skill=None) -> tuple[str, str]:
    kern = frage_taugt(nachrichten, skill=skill)
    if not kern:
        return "", ""
    text = str(nachrichten[0].get("content", ""))
    rest = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
    if _ZWEI_NAMEN.search(rest):
        return "", ""
    return schluessel(kern).hex(), kern


def kennung(schl: bytes) -> str:
    return hashlib.sha256(b"kiplatz-antwortspeicher-id/" + schl).hexdigest()[:20]


def _stufe(name) -> float:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*b\b", str(name or "").lower())
    return float(m.group(1).replace(",", ".")) if m else 0.0


WOERTLICH_WOERTER = 10


FREI_ARTEN = ("seite", "ortswissen", "berichtigung", "dokument", "pass", "berechnet", "abgefragt")


def _fremd(q) -> bool:
    return isinstance(q, dict) and (q.get("art") not in FREI_ARTEN or bool(q.get("privat")))


SPEICHER_FELDER = ("gemacht", "modell", "fassung", "bau", "stand", "woertlich", "skill", "wortstuecke", "dauer_s", "kleineres_modell")
_PRUEF_ZAHLEN = ("rot", "gelb", "gruen", "widersprueche", "unbestimmt")
_QUELLE_FELDER = ("nummer", "art", "titel", "adresse", "kennung")


def lieferschein_fuer_speicher(lieferschein) -> dict:
    ls = lieferschein if isinstance(lieferschein, dict) else {}
    out = {k: ls[k] for k in SPEICHER_FELDER if k in ls}
    pr = ls.get("pruefung")
    if isinstance(pr, dict):
        out["pruefung"] = {k: pr[k] for k in _PRUEF_ZAHLEN if k in pr}
    quellen = [{k: q[k] for k in _QUELLE_FELDER if k in q} for q in (ls.get("quellen_liste") or [])
               if isinstance(q, dict) and not q.get("privat")]
    if isinstance(ls.get("quellen_liste"), list):
        out["quellen_liste"] = quellen
        out["quellen"] = " ".join(f"Nachgeschaut: {q.get('titel') or q.get('adresse') or ''}"
                                  + (f" ({q['adresse']})" if q.get("adresse") and q.get("titel") else "") + "." for q in quellen if q.get("titel") or q.get("adresse"))
    return out


def speicher_vermerk(lieferschein, *, angelegt, von, kennung) -> dict:
    ls = dict(lieferschein) if isinstance(lieferschein, dict) else {}
    a = float(angelegt or 0)
    ls["aus_speicher"] = {"erarbeitet": time.strftime("%Y-%m-%d", time.localtime(a)) if a else "", "von": str(von or "")[:80]}
    ls["speicher_id"] = str(kennung or "")
    ls["dauer_s"] = 0.0
    if isinstance(ls.get("stand"), dict):
        ls["stand"] = {**ls["stand"], "aus_gedaechtnis": True, "aus_speicher": True}
    return ls


def lieferschein_ohne_fremdtext(lieferschein) -> dict:
    ls = dict(lieferschein) if isinstance(lieferschein, dict) else {}
    if isinstance(ls.get("quellen_liste"), list):
        ls["quellen_liste"] = [{k: v for k, v in q.items() if k != "text"} if _fremd(q) else q for q in ls["quellen_liste"]]
    return ls


_NAME_GLIED = r"(?:(?:die|der|das|the)\s+)?[A-ZÄÖÜ][\wäöüß.'-]*(?:\s+[A-ZÄÖÜ][\wäöüß.'-]*){0,2}"
_NAMEN_AUFZAEHLUNG = re.compile(rf"(?<![\wäöüß]){_NAME_GLIED}(?:\s*,\s*{_NAME_GLIED}){{1,}}\s*,?\s+(?:und|sowie|oder|and|or)\s+{_NAME_GLIED}"
                                rf"(?![\wäöüß])")
_NAMEN_LISTE = re.compile(rf"(?m)(?:^[ \t]*(?:[-–•*]|\d{{1,2}}[.)])[ \t]*{_NAME_GLIED}[ \t]*[,;.]?[ \t]*$\n?){{3,}}")


def wortliste(text: str) -> list[str]:
    t = _NAMEN_AUFZAEHLUNG.sub(" ", _NAMEN_LISTE.sub(" ", str(text or "")))
    return [w for w in re.findall(r"[0-9a-zäöüß]+", t.lower()) if not w.isdigit()]


def woertlich(antwort: str, quelle: str, n: int = WOERTLICH_WOERTER) -> bool:
    a = wortliste(antwort)
    q = wortliste(quelle)
    if len(a) < n or len(q) < n:
        return False
    stuecke = {tuple(q[i:i + n]) for i in range(len(q) - n + 1)}
    return any(tuple(a[i:i + n]) in stuecke for i in range(len(a) - n + 1))


_NACHGEBESSERT = re.compile(r"gestrichen|neu geantwortet|nicht ausgegeben|kein Rest|fehlte der Anfang|von jemand anderem", re.I)


def nachgebessert(lieferschein) -> bool:
    ls = lieferschein if isinstance(lieferschein, dict) else {}
    notizen = ls.get("belege") if isinstance(ls.get("belege"), list) else []
    return any(_NACHGEBESSERT.search(str(n)) for n in notizen)


MINDEST_BAU = "2026-10-26k"


def vor_mindest_bau(lieferschein) -> bool:
    ls = lieferschein if isinstance(lieferschein, dict) else {}
    return str(ls.get("bau") or "") < MINDEST_BAU


MERKMALE = frozenset(("alle", "de", "en", "suche", "ohne_suche", "zahl", "quelle:seite", "quelle:suche", "quelle:ortswissen", "quelle:berechnet",
                      "quelle:abgefragt", "quelle:berichtigung", "quelle:wikipedia", "quelle:stelle"))
ERNEUERT: tuple[tuple[str, frozenset, str], ...] = (
    ("2026-10-27c", frozenset(), "Vorab-Fragen der Community: Antworten entstehen auf demselben Weg wie für Mitglieder, nichts zu verwerfen"),
    ("2026-10-27d", frozenset(), "Namensprüfung ohne Teilwort-Treffer („Ambrosi“ ist nicht „Ambros“), Hinweis auf Namensvettern: gespeicherte "
     "Antworten bestanden die Prüfung schon, eine über die falsche Person nimmt „Daumen runter“ heraus; nichts zu verwerfen"),
    ("2026-10-27e", frozenset(), "Eine Quelle steht nur noch unter einer Antwort, wenn ihr Titel oder ihre Adresse den Gegenstand nennt (wissen.quelle_passt); die gespeicherten Antworten stimmten in der Stichprobe in der Sache, sie laufen in 7 bis 30 Tagen ab und die Vorab-Liste erneuert sie, nichts zu verwerfen"),
    ("2026-10-27g", frozenset(), "nur die Mitgliederliste des Admins in app_web; der Antwortweg ist unverändert, nichts zu verwerfen"),
    ("2026-10-27i", frozenset(), "nur das Konto im Fensterzustand von app_web (Kontomenü); der Antwortweg ist unverändert, nichts zu verwerfen"),
    ("2026-10-27k", frozenset(), "Admin im Fenster nur mit Konto, Abmelden auch im Browser (app_web); der Antwortweg ist unverändert, nichts zu verwerfen"),
    ("2026-10-28a", frozenset(), "Suche liest den ersten Treffer der Suchmaschine immer, „seit wann“ zählt nicht als Wort der Sache (nachschauen, wissen); "
     "gespeichert wird keine „weiß ich nicht“-Antwort, die gespeicherten bestanden die Belegprüfung, nichts zu verwerfen"),
    ("2026-10-28b", frozenset(), "Jahresprüfung (belege.jahre_anderswo) zählt die Wörter der Frage nicht mit, ein belegtes ganzes Datum gilt; sie streicht weniger, gespeicherte Antworten bestanden die strengere Prüfung, nichts zu verwerfen"),
    ("2026-10-28c", frozenset(), "nur das Konto (Konto wechseln im Programm, app_web.konto_wechseln); am Antwortweg ändert sich nichts, nichts zu verwerfen"),
    ("2026-10-28d", frozenset(), "Konten am PC mit eigenen Fächern (app_web._fach_wechseln, konto_zu); am Antwortweg ändert sich nichts, nichts zu verwerfen"),
    ("2026-10-29a", frozenset(), "nur das Fenster (neu_laden statt location.reload) und die Rückkehr nach der Anmeldung; am Antwortweg ändert sich nichts, nichts zu verwerfen"),
    ("2026-10-29b", frozenset(), "nur Chat-Zeilen der Welt übersetzen (antwortsprache.chatzeile_uebersetzen, app_web._chatzeile_uebersetzen); am Antwortweg ändert sich nichts, nichts zu verwerfen"),
    ("2026-10-29c", frozenset({"ohne_suche"}), "Namen, die nur über einen gekürzten Stamm bekannt sind („Glanegger Spitze“) oder sich nicht zerlegen "
     "lassen („Zelmkogel“), holen die Suche (namenpruefung); Antworten ohne Suche können solche Namen erfunden haben, sie gehen; der Blauwal-Satz "
     "und Regelantworten mit gewöhnlichen Hauptwörtern fallen nicht mehr, das macht keine gespeicherte Antwort falsch"),
    ("2026-10-29d", frozenset(), "Maßfragen auch englisch, mit Temperatur und Alter, die Stelle mit der Zahl bleibt beim Modell, Dreisatz aus der Frage "
     "gilt (wissen._MASSE, belege.dreisatz_werte); dadurch fallen weniger richtige Zahlen, gespeichert ist keine „weiß ich nicht“-Antwort, nichts zu verwerfen"),
    ("2026-10-29e", frozenset(), "Prüfrunde bereinigt (Schattenrichter heraus, Suchbremse je Faden, Update wartet auf Arbeit, KI-Start nach dem Update); "
     "der Einspruch und damit jede Antwort für Mitglieder bleibt gleich, nichts zu verwerfen"),
    ("2026-10-29f", frozenset(), "nur der Start der ersten Prüfrunde nach dem Update (app_web._neuer_bau_pruefen); am Antwortweg ändert sich nichts, "
     "nichts zu verwerfen"),
    ("2026-11-02a", frozenset({"suche"}), "Die Suche liest nur Seiten, die den Gegenstand der Frage tragen (nachschauen.kernwoerter, auch in "
     "späteren Runden mit den Wörtern des Modells), und das Modell antwortet nur aus Quellen zur gefragten Sache; Antworten aus der Suche "
     "können aus einer fremden Seite stammen (Enshrouded → Lagerverwaltungs-Software), sie gehen"),
    ("2026-11-02b", frozenset({"suche"}), "Wissensfragen nach Zahl oder Datum suchen vor der ersten Fassung (app_web.zahl_wissensfrage), der Themenfilter "
     "kennt zusammengesetzte Wörter (nachschauen._traegt), „nichts Passendes gefunden“ gilt als „weiß ich nicht“; Antworten aus der Suche seit 02a "
     "können genau diesen Satz als Antwort tragen, sie gehen (wenige, seit dem Morgen des 02.11.)"),
    ("2026-11-02c", frozenset({"ohne_suche"}), "Fragen nach dem Neuesten („neuestes Buch“, „latest“) suchen immer (nachschauen._JETZT_PRAKTISCH), "
     "„Nachgeschaut:“ am Anfang einer Antwort fällt (app_web.ohne_auszuege); Antworten ohne Suche können ein erfundenes Neuestes tragen "
     "(Fitzek → „Die letzte Stunde“), sie gehen"),
    ("2026-11-02d", frozenset({"ohne_suche"}), "Jede Frage, die Quellen braucht, wird geerdet (app_web.erdung_noetig: Wissen der Community oder Suche vor "
     "der ersten Fassung, Zahlen, Daten und Namen nur aus den Auszügen); das Modell entscheidet nie mehr „KEINE“. Antworten ohne Suche können "
     "Zahlen, Daten und Namen aus dem Gedächtnis des Modells tragen, sie gehen; gesuchte Antworten waren schon geerdet und bleiben"),
    ("2026-11-02e", frozenset({"suche"}), "Eine Folgefrage sucht wieder mit den Wörtern des Modells aus dem ganzen Gespräch, nie nebenher mit der Regel "
     "und ohne angehängte Regel-Anfrage (app_web._suche_nebenher, _suchrunde); Suchantworten auf Folgefragen seit 02d können ein anderes Thema "
     "tragen („Arten“ nach den Bäumen → Kryptowährungen), sie gehen"),
    ("2026-11-03b", frozenset(), "ki_laufzeit misst nur das Schreibtempo des Chat-Modells für die Meldung „kann gerade nicht gut“ an den Server; "
     "Wortlaut und Quellen einer Antwort ändern sich nicht, nichts zu verwerfen"),
    ("2026-11-19a", frozenset(), "Ende-zu-Ende: Fragen und Antworten reisen verschlossen, das fragende Gerät "
     "prüft Unterschrift und Platzordnung selbst, eine Krisenfrage verlässt das Gerät nicht; wie eine Antwort entsteht, ändert sich nicht, "
     "nichts zu verwerfen"),
    ("2026-11-21a", frozenset(), "Eingefügter Text wie ein Anhang, 1500 Wortstücke für Aufträge zu einem Text, Zusammenfassung auf Wunsch, "
     "Befund-Regel nur bei Fragen zu einem Befund: ein eingefügter Text kommt nie in den Speicher (über 200 Zeichen), allgemeine Wissensfragen "
     "antworten wie bisher; nichts zu verwerfen"),
    ("2026-11-21b", frozenset(), "Abkürzungen eines Befunds aus einer Liste, Schwere nie vom Modell, Beruhigung gestrichen: nur Fragen zu einem "
     "Befund, die nicht in den Speicher kommen (ich/mein, über 200 Zeichen); nichts zu verwerfen"),
    ("2026-11-21c", frozenset(), "Beruhigung neben dem Verweis auf den Arzt gestrichen; Fragen zu Befund, Diagnose oder Medikament nutzen den "
     "Speicher gar nicht mehr (frage_taugt), auch ältere Antworten dazu werden nie mehr ausgeliefert; nichts zu verwerfen"),
    ("2026-11-22a", frozenset({"ohne_suche"}), "Ohne Bewertungsmodell galten Fundstellen zu einem anderen Thema als Abdeckung (Brutto und Netto mit "
     "Biodiesel, „10 Bundesländer“ aus dem Gedächtnis, weil eine Visa-Berichtigung „deckte“); Antworten ohne Suche von vorher können daraus "
     "stammen und werden verworfen, Antworten mit Suche bleiben"),
    ("2026-11-22b", frozenset({"ohne_suche"}), "Mit Bewertungsmodell kamen schwach bewertete Stellen zu einem anderen Thema ans Modell "
     "(Brutto und Netto mit Biodiesel, Nachmessung nach 22a); Antworten ohne Suche von vorher werden verworfen"),
    ("2026-11-22c", frozenset({"ohne_suche"}), "Begriffsfragen nur mit Stellen über den Begriff, eine hoch bewertete fremde Stelle deckt die Frage nicht mehr "
     "(Staatsbürgerschaft ohne Suche, „Bundesamt für Justiz“); Antworten ohne Suche von vorher werden verworfen"),
    ("2026-11-22d", frozenset({"suche"}), "Tabellenzeilen tragen ihre Beschriftung, die Stellen einer gelesenen Seite werden auch nach Wortanfängen gewählt, "
     "mit Bewertungsmodell bewertet es bis zu 30 gelesene Stellen statt 12 (Ausgehzeit „nur in Begleitung“ aus der Kärnten-Zeile, Staatsbürgerschaft "
     "„fünf Jahre“); Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22e", frozenset({"suche", "zahl"}), "Tabellenwerte in derselben Zeile wie ihre Beschriftung (Familienbeihilfe „148 Euro“ statt 171,80), "
     "Länderregeln nicht als Regel für ganz Österreich (Ausgehzeit „bis 24 Uhr“), Fragen ohne Land nach Österreich (Reisepass „unter 24 Jahren 6 Jahre“); "
     "Antworten mit Suche oder mit einer Zahl von vorher werden verworfen"),
    ("2026-11-22f", frozenset({"suche"}), "Kochen und Haushalt sind kein Wetter, ein unbekannter Wetter-Ort sucht im Internet, abweichende Bundesländer nur mit "
     "dem Wert aus ihrer eigenen Zeile; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22g", frozenset({"ohne_suche"}), "Begriffsfragen („Was ist ein Kollektivvertrag?“) werden geerdet statt aus dem Gedächtnis beantwortet (zweimal ein "
     "falscher Satz); Antworten ohne Suche von vorher werden verworfen"),
    ("2026-11-22h", frozenset({"suche"}), "„Wie lange muss man … für eine Pension“ sucht mit „Voraussetzungen“, Pension und Rente im österreichischen Wörterbuch "
     "(vorher deutsche Sicht: „Pension ist für Beamte“); Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22i", frozenset({"ohne_suche"}), "Begriffsfragen zu Abkürzungen („Was ist eine E-Card?“ → „Identitätskarte vom Bundesamt für Justiz“) werden geerdet; "
     "Antworten ohne Suche von vorher werden verworfen"),
    ("2026-11-22j", frozenset({"suche"}), "Weltweit statt österreichisch: Fragen ohne Land suchten seit 22e auf Österreich zugeschnitten; "
     "Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22k", frozenset(), "Die Sprache gilt für das ganze Gespräch („United Kingdom“ auf die englische Rückfrage bleibt englisch); gespeicherte "
     "Antworten betrifft das nicht, nichts zu verwerfen"),
    ("2026-11-22l", frozenset({"suche"}), "Fragen ohne Land mit einem Wort, das nur ein Land kennt („Kindergeld“), nennen das Land; Zeitzonen und "
     "Temperatur-Rechenweg rechnet das Programm; Amtsfragen suchen ohne vermuteten Namen („Olaf Scholz“); Antworten mit Suche von vorher "
     "werden verworfen"),
    ("2026-11-22m", frozenset({"suche"}), "Regelfragen suchen ohne veraltetes Jahr des Modells („Spain 2024“), Städte wie Dubai nennen das Land; "
     "Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22n", frozenset({"suche"}), "Tabellen ab drei Spalten tragen Tabelle und Spalte je Zelle (Pendlerpauschale klein/groß), Schätzseiten "
     "gekennzeichnet, angehängte Widerspruchssätze gestrichen; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22o", frozenset({"suche"}), "Zahl der Frage findet ihre Tabellenzeile („30 km“ → „20 bis 40 km“), Beträge mit Tabellenname, „heute "
     "geschlossen“ gegen den Wochentag geprüft; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22p", frozenset(), "„heute geschlossen“ auch mit „6:00 PM“ im Satz geprüft; nur die Prüfung nach der Antwort, nichts zu verwerfen"),
    ("2026-11-22q", frozenset(), "Schattenbetrieb der Sinnprüfung nur in Prüfrunden, Antworten unverändert; nichts zu verwerfen"),
    ("2026-11-22r", frozenset({"suche"}), "Gebühren einer Behörde und amtliche Zahlen lesen die amtliche Stelle zuerst (Schengen-Visum 90 €), "
     "Zählerseiten als Schätzung; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22s", frozenset({"suche"}), "Gebühren und amtliche Zahlen suchen ein zweites Mal auf der amtlichen Domain (site:europa.eu, gov.uk, Statistikamt), Feiertage mit Namen; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22t", frozenset({"suche"}), "„Es gibt noch keine Angaben“ sucht weiter wie „weiß ich nicht“ (Mindestpension), wortgleiche Wiederholungen fallen; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22u", frozenset({"suche"}), "Beträge staatlicher Leistungen (Mindestpension, Familienbeihilfe, state pension) suchen ein zweites Mal auf der amtlichen Domain; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22v", frozenset({"suche"}), "Die Suche auf der amtlichen Domain nimmt die Wörter der Frage statt der Modellanfrage (Mindestpension fand nichts); Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22w", frozenset({"suche"}), "„Wie hoch“ vor einem Wort für Geld (Pension, Beihilfe, Lohn) wählt die Stellen mit Betrag statt mit Metern; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22x", frozenset({"suche"}), "Die Suche auf der amtlichen Domain bleibt, wenn die Wörter der Person zuerst gesucht werden (ESTA, Familienbeihilfe); Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22y", frozenset({"suche"}), "Uhrzeit auch bei „right now“, „What is the time“ gerechnet statt gesucht; das Land für die amtliche Domain auch aus dem Ort (Graz); Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-22z", frozenset({"suche"}), "Jede gelesene Seite bringt zuerst ihre beste Stelle, eine lange Seite verdrängt die anderen nicht mehr (Bundeskanzler); Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-23a", frozenset({"ohne_suche"}), "Schulaufgaben (Zahlenrätsel mit Rest, Tiere und Beine, Reihenfolge, Fehler suchen) rechnet das Programm; Antworten ohne Suche von vorher werden verworfen (der Speicher am Server hatte am 23.11. 0 gültige)"),
    ("2026-11-23b", frozenset({"ohne_suche"}), "Textaufgaben (Wechselgeld, Stückpreis, je Tag/Woche aufs Jahr, doppelt so viele, Summe aus zwei Zahlen) rechnet das Programm; Antworten ohne Suche von vorher werden verworfen"),
    ("2026-11-23c", frozenset(), "Späte Antwort des ersten PCs gilt, solange kein anderer die Frage hat; die KI wechselt vor einer Frage auf die frei gewordene Grafikkarte; nur der Weg, nichts zu verwerfen"),
    ("2026-11-23d", frozenset({"suche"}), "Textaufgaben mit Tagen („An wie vielen Tagen“, „Tage alt“) gelten als Rechnung und suchen keine Vornamen; „alle zwei Tage vom … bis …“ rechnet das Programm; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-23e", frozenset({"suche"}), "Kündigungsfrist nach § 20 Angestelltengesetz rechnet das Programm (nach 6 Dienstjahren 3 Monate); Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-23f", frozenset({"ohne_suche"}), "Kalenderwissen (Wochen im Jahr, Tage im Schaltjahr), „Rechne geschickt“ mit 9, 19 … 99 und „Kann das stimmen?“ beim Altersvergleich rechnet das Programm; Antworten ohne Suche von vorher werden verworfen"),
    ("2026-11-23g", frozenset({"suche"}), "Aufzählungen von Namen (die neun Bundesländer) gelten nicht mehr als wörtlich übernommen und werden nicht mehr gestrichen; „ein Drittel davon“ ist eine Rechenaufgabe; Antworten mit Suche von vorher werden verworfen"),
    ("2026-11-23h", frozenset(), "Lücken in Briefen und Nachrichten werden Striche zum Ausfüllen statt zu verschwinden; nur der Weg, nichts zu verwerfen"),
    ("2026-11-23i", frozenset(), "Auch lange Lücken in eckigen Klammern gehen nicht mehr hinaus; nur der Weg, nichts zu verwerfen"),
    ("2026-11-24a", frozenset({"text:(?i)\\d{1,2}[:.]\\d{2}.*\\b(?:kommt|fährt)\\b|\\b(?:kommt|fährt)\\b.*\\d{1,2}[:.]\\d{2}|die nächste zahl ist|zahlenfolge"}), "Abfahrt plus Fahrzeit und Zahlenfolgen rechnet das Programm; Antworten mit und ohne Suche von vorher werden verworfen; seit 24e nur Antworten über Abfahrt und Ankunft oder Zahlenfolgen"),
    ("2026-11-24b", frozenset({"text:(?i)rechteck|quadrat(?!meter|kilometer|zentimeter|millimeter)"}), "Umfang und Fläche von Rechteck und Quadrat rechnet das Programm; Antworten mit und ohne Suche von vorher werden verworfen; seit 24e nur Antworten mit Umfang oder Fläche"),
    ("2026-11-24c", frozenset({"text:(?i)luftlinie"}), "Die Luftlinie zwischen zwei Orten rechnet das Gerät aus OpenStreetMap; Antworten mit Suche von vorher werden verworfen; seit 24e nur Antworten mit Luftlinie"),
    ("2026-11-24d", frozenset({"text:(?i)römisch|roemisch"}), "Römische Zahlen in allen üblichen Frageformen rechnet das Programm, mit Aufschlüsselung; Antworten mit Suche von vorher werden verworfen; seit 24e nur Antworten mit römischen Zahlen"),
    ("2026-11-24e", frozenset(), "Feinere Auswahl beim Verwerfen („text:“-Merkmal) und die Wache sieht den Fortschritt beim Laden; am Antwortweg ändert sich nichts, nichts zu verwerfen"),
    ("2026-11-24f", frozenset(), "Nur die Vermittlung: ein kleines Modell wartet nicht mehr auf einen PC, der die Frage nicht öffnen kann; nichts zu verwerfen"),
    ("2026-11-24g", frozenset(), "Nur das Laden der Wikipedia-Kopie und die Wache; am Antwortweg ändert sich nichts, nichts zu verwerfen"),
    ("2026-11-24h", frozenset(), "Keine Wikipedia-Kopie mehr auf den Geräten; keine Antwort las darin, nichts zu verwerfen"),
    ("2026-11-24i", frozenset(), "Nur die Vorab-Liste am Dienst (veraltete Entwürfe gehen weg); am Antwortweg ändert sich nichts, nichts zu verwerfen"),
    ("2026-11-24j", frozenset(), "Nur der Neustart nach dem Update und ein Meldetext; am Antwortweg ändert sich nichts, nichts zu verwerfen"),
    ("2026-12-03a", frozenset(), "Nur der Vermerk „aus dem Antwort-Speicher“ unter einer gespeicherten Antwort; der Text bleibt, nichts zu verwerfen"),
    ("2026-12-03b", frozenset(), "Nur die Bauwerkzeuge der Handy-App (sichere Paketversionen); am Antwortweg ändert sich nichts, nichts zu verwerfen"),
)

_EN_WORT = frozenset("the is are was were and of in to with for which who that this from by on it its has have".split())
_DE_WORT = frozenset("der die das ist sind war und von in zu mit für den dem des ein eine einer wurde hat haben im auf".split())


def sprache_der_antwort(text) -> str:
    w = re.findall(r"[a-zäöüß]+", str(text or "").lower())
    return "en" if sum(x in _EN_WORT for x in w) > sum(x in _DE_WORT for x in w) else "de"


def merkmale(lieferschein, text=None) -> frozenset:
    ls = lieferschein if isinstance(lieferschein, dict) else {}
    st = ls.get("stand") if isinstance(ls.get("stand"), dict) else {}
    arten = {str(q.get("art") or "") for q in (ls.get("quellen_liste") or []) if isinstance(q, dict)}
    gesucht = st.get("art") == "suche" or str(ls.get("gemacht") or "").startswith("nachgeschaut") or "suche" in arten
    m = {"alle", sprache_der_antwort(text), "suche" if gesucht else "ohne_suche"} | {f"quelle:{a}" for a in arten if a}
    if re.search(r"\d", str(text or "")):
        m.add("zahl")
    return frozenset(m)


TEXT_MERKMAL = "text:"


def merkmal_gueltig(x: str) -> bool:
    if x in MERKMALE:
        return True
    if not (isinstance(x, str) and x.startswith(TEXT_MERKMAL) and len(x) > len(TEXT_MERKMAL)):
        return False
    try:
        re.compile(x[len(TEXT_MERKMAL):])
    except re.error:
        return False
    return True


def _betrifft(betrifft: frozenset, m: frozenset, text) -> bool:
    muster = [x[len(TEXT_MERKMAL):] for x in betrifft if x.startswith(TEXT_MERKMAL)]
    return bool((betrifft - {x for x in betrifft if x.startswith(TEXT_MERKMAL)}) & m) or any(
        re.search(rx, str(text or "")) for rx in muster)


def erneuert_von(lieferschein, text=None) -> str:
    ls = lieferschein if isinstance(lieferschein, dict) else {}
    bau = str(ls.get("bau") or "")
    m = None
    for b, betrifft, _grund in ERNEUERT:
        if bau < b and betrifft:
            m = merkmale(ls, text) if m is None else m
            if _betrifft(betrifft, m, text):
                return b
    return ""


_SCHLUSS_ANGEBOT = re.compile(
    r"^(?:"
    r"(?:gibt es|hast du|haben sie)\b[^?]*\b(?:noch|sonst|weitere)\b[^?]*\?"
    r"|(?:möchtest|willst|brauchst) du\b[^?]*\b(?:noch|mehr|weitere|genauer|details?)\b[^?]*\?"
    r"|(?:kann|darf) ich (?:dir |ihnen )?(?:noch|sonst|weiter)\b[^?]*\?"
    r"|(?:lass mich wissen|sag (?:mir )?bescheid|frag (?:gern|ruhig))\b[^.!?]*[.!?]"
    r"|(?:is there|do you have|have you got)\b[^?]*\b(?:else|other|more|further)\b[^?]*\?"
    r"|(?:would|do) you (?:like|want)\b[^?]*\b(?:more|else|further|details?)\b[^?]*\?"
    r"|(?:can|may) i (?:help|assist)\b[^?]*\belse\b[^?]*\?"
    r"|anything else\b[^?]*\?"
    r"|(?:let me know|feel free to ask)\b[^.!?]*[.!?]"
    r")$", re.I)
_SATZ_GRENZE = re.compile(r"(?<=[.!?])\s+")


def ohne_schlussangebot(text: str) -> str:
    if not isinstance(text, str):
        return text
    absaetze = text.rstrip().split("\n")
    saetze = _SATZ_GRENZE.split(absaetze[-1].strip())
    if not _SCHLUSS_ANGEBOT.match(saetze[-1].strip()):
        return text
    rest = " ".join(saetze[:-1]).strip()
    neu = "\n".join(absaetze[:-1] + ([rest] if rest else [])).rstrip()
    return neu if neu.strip() else text


def _fassungen() -> dict[str, str]:
    from modell_katalog import MODELLE, fassung
    return {m.name: fassung(m.datei) for m in MODELLE.values()}


def fremde_fassung(lieferschein) -> bool:
    ls = lieferschein if isinstance(lieferschein, dict) else {}
    jetzt = _fassungen().get(str(ls.get("modell") or ""))
    return jetzt is not None and str(ls.get("fassung") or "") != jetzt


AUSLIEFERN_STAND = (f"2026-10-20 schlussangebot, 2026-10-26 weiss-nicht-en, {MINDEST_BAU}, fassung "
                    + ",".join(f"{n}={f or 'grund'}" for n, f in sorted(_fassungen().items()))
                    + "".join(f", {b}:{'+'.join(sorted(m))}" for b, m, _g in ERNEUERT if m))


def schlussangebot(text) -> bool:
    return isinstance(text, str) and ohne_schlussangebot(text) != text


def ausliefern_ok(lieferschein, text=None) -> bool:
    return (not nachgebessert(lieferschein) and not vor_mindest_bau(lieferschein) and not erneuert_von(lieferschein, text)
            and not fremde_fassung(lieferschein) and not schlussangebot(text) and not (isinstance(text, str) and _WEISS_NICHT.search(text)))


def antwort_taugt(text: str, lieferschein) -> bool:
    ls = lieferschein if isinstance(lieferschein, dict) else {}
    if not isinstance(text, str) or not MIN_ANTWORT <= len(text.strip()) <= MAX_ANTWORT or _WEISS_NICHT.search(text):
        return False
    if not ausliefern_ok(ls, text):
        return False
    if ls.get("gemacht") not in ("geantwortet", "nachgeschaut und geantwortet") or ls.get("skill") or ls.get("aus_speicher"):
        return False
    if ls.get("woertlich") or any(_fremd(q) and woertlich(text, str(q.get("text") or "")) for q in (ls.get("quellen_liste") or [])):
        return False
    if ls.get("stand") and stand_bis(ls) is None:
        return False
    if _stufe(ls.get("modell")) < AB_STUFE:
        return False
    pr = ls.get("pruefung") if isinstance(ls.get("pruefung"), dict) else {}
    try:
        if int(pr.get("rot", 1)) != 0 or int(pr.get("widersprueche", 1)) != 0 or int(pr.get("gruen", 0)) < 1:
            return False
    except (TypeError, ValueError):
        return False
    return isinstance(ls.get("quellen_liste"), list) and len(ls["quellen_liste"]) > 0


def stand_bis(lieferschein) -> float | None:
    from datetime import datetime, timezone
    st = (lieferschein or {}).get("stand") if isinstance(lieferschein, dict) else None
    if not isinstance(st, dict) or st.get("art") != "suche":
        return None
    try:
        bis = datetime.strptime(str(st.get("gilt_bis", "")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None
    return bis if bis > time.time() else None


VORAB_ART = "vorab"
VORAB_PRUEF_ART = "vorab_pruefen"
VORAB_FRIST_S = 1800


PC_FORMAT = 1


def pc_nummer(schl: bytes) -> str:
    return hashlib.sha256(b"kiplatz-antwort-pc-finden/" + schl).hexdigest()[:32]


def _pc_schluessel(schl: bytes) -> bytes:
    return hashlib.sha256(b"kiplatz-antwort-pc-schluessel/" + schl).digest()


def pc_entpacken(schl: bytes, paket_eintrag, jetzt: float | None = None) -> dict | None:
    import base64
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not isinstance(paket_eintrag, dict):
        return None
    try:
        if float(paket_eintrag.get("bis", 0)) < (time.time() if jetzt is None else jetzt):
            return None
        roh = base64.b64decode(str(paket_eintrag.get("c", "")), validate=True)
        d = json.loads(zlib.decompress(AESGCM(_pc_schluessel(schl)).decrypt(roh[:12], roh[12:], pc_nummer(schl).encode("ascii"))).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(d, dict) or d.get("f") != PC_FORMAT or not isinstance(d.get("text"), str) or not d["text"].strip():
        return None
    return {"text": d["text"], "lieferschein": d.get("lieferschein") if isinstance(d.get("lieferschein"), dict) else {}, "von": str(d.get("von", ""))[:80],
            "angelegt": float(d.get("angelegt") or 0), "kennung": kennung(schl)}
