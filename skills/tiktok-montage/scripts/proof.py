"""Proofreading gate for everything that appears on screen (subtitles, hook, headers, cards, stamps, labels).
usage: python3 proof.py --plan plan.json [--text text.txt] [--glossary glossary.json]
Exit code 1 if any ERROR; WARNINGs need a human (me) to read and decide. Never render before this is clean.
Needs: pip install pymorphy3 pymorphy3-dicts-ru"""
import sys, re, json, os, argparse
import pymorphy3

ap = argparse.ArgumentParser()
ap.add_argument("--plan"); ap.add_argument("--text"); ap.add_argument("--glossary")
a = ap.parse_args()
here = os.path.dirname(os.path.abspath(__file__))
G = json.load(open(a.glossary or os.path.join(here, "..", "references", "glossary.json"), encoding="utf-8"))
morph = pymorphy3.MorphAnalyzer()
WORD = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:[-–][A-Za-zА-Яа-яЁё]+)*")
errors, warns = [], []
E = lambda where, msg: errors.append(f"ERROR   [{where}] {msg}")
W = lambda where, msg: warns.append(f"WARNING [{where}] {msg}")

# ---------- collect strings
items = []   # (where, text)
if a.text:
    for i, para in enumerate(open(a.text, encoding="utf-8").read().split("\n")):
        if para.strip(): items.append((f"text:{i + 1}", para.strip()))
if a.plan:
    p = json.load(open(a.plan, encoding="utf-8"))
    for t in p.get("texts", []): items.append(("hook/text", " ".join(l[0] for l in t["lines"])))
    for h in p.get("headers", []): items.append(("header", f'{h["l1"]} {h["l2"]}'))
    for c in p.get("cards", []):
        if c.get("text"): items.append(("card", c["text"].replace("\n", " ")))
        if c.get("caption"): items.append(("card caption", c["caption"]))
    for s in p.get("stamps", []): items.append(("stamp/label", s["text"]))
    if p.get("brand"): items.append(("brand", p["brand"]["text"]))
    if not a.text and p.get("subtitles"):
        items.append(("subtitles", " ".join(w[2] for w in p["subtitles"]["words"])))

names = {k.lower(): v for k, v in G["names"].items()}
abbr = {x.lower(): x for x in G["abbreviations"]}
known = {w.lower() for w in G["known_words"]} | {t.lower() for t in G["titles"]} | {w.lower() for w in names.values()}
titles_lc = {t.lower(): t for t in G["titles"]}

for where, text in items:
    # --- typography / punctuation
    if '"' in text or "“" in text or "”" in text: E(where, "straight/English quotes: use «ёлочки»")
    if text.count("«") != text.count("»"): E(where, f"unbalanced «»: {text[:60]}")
    if re.search(r"\s[,.;:!?]", text): E(where, f"space before punctuation: …{re.search(r'.{15}\s[,.;:!?]', text).group(0) if re.search(r'.{15}\s[,.;:!?]', text) else text[:40]}")
    if re.search(r"[,;:!?][А-Яа-яЁё]", text): E(where, "no space after punctuation")
    if "  " in text: E(where, "double space")
    if re.search(r"\s-\s", text): W(where, "hyphen with spaces: use the dash «—»")
    if re.search(r"\d-\d", text): W(where, "number range with hyphen: use en dash «300–400»")
    if re.search(r"\d%", text): W(where, "write «100 %» with a (non-breaking) space")
    if re.search(r"\b(\w+)\s+\1\b", text, re.I) and not re.search(r"чуть-чуть|ну,? ну|нет,? нет", text, re.I):
        W(where, f"repeated word: {re.search(r'\b(\w+)\s+\1\b', text, re.I).group(0)}")
    # missing commas (heuristics: review, do not trust blindly)
    for m in re.finditer(r"(?<![,—–:(«\-])\s(который|которая|которое|которые|которого|которому|которым|которой|которых|потому что|чтобы)\b", text, re.I):
        pre = text[:m.start()].split()[-1:] or [""]
        if m.group(1).lower() == "чтобы" and pre[0].lower() in ("для", "а", "и"): continue
        W(where, f"comma before «{m.group(1)}»? …{text[max(0, m.start() - 25):m.end() + 12]}…")
    for m in re.finditer(r"(?<![,—–:(«\-])\s(а|но|зато|однако)\s", text):
        pre = text[:m.start()].split()[-1:] or [""]
        if text[:m.start()].strip() and not re.search(r"[.!?…]\s*$", text[:m.start()]) and pre[0].lower() not in ("и", "ну", "да"):
            W(where, f"comma before «{m.group(1)}»? …{text[max(0, m.start() - 25):m.end() + 12]}…")
    # --- sentence starts and titles
    if where.startswith("text") or where == "subtitles":   # running text only; labels/captions/headers are lowercase on purpose
        for m in re.finditer(r"(?:^|[.!?…]\s+)([а-яё])", text):
            E(where, f"sentence starts with a small letter: …{text[m.start():m.start() + 25]}")
    for m in re.finditer(r"«([^»]+)»", text):
        inner = m.group(1)
        if inner[0].islower() and inner.lower() not in known: E(where, f"title/name in «» starts with a small letter: «{inner}»")
        if inner.lower() in titles_lc and inner != titles_lc[inner.lower()]: E(where, f"title spelling: «{inner}» -> «{titles_lc[inner.lower()]}»")
    # --- word level
    for m in WORD.finditer(text):
        w = m.group(0); lw = w.lower()
        stem_hit = next((v for k, v in names.items() if lw.startswith(k)), None)
        if stem_hit and not w[0].isupper(): E(where, f"proper name with a small letter: «{w}» (should start with a capital: {stem_hit})")
        if stem_hit and w[0].isupper() and lw.startswith(stem_hit.lower()[:5]) is False: pass
        if lw in abbr and w != abbr[lw] and w.upper() != w: E(where, f"abbreviation spelling: «{w}» -> «{abbr[lw]}»")
        if lw in ("егэ", "огэ", "мгу", "фипи") and w != w.upper(): E(where, f"abbreviation must be capitals: «{w}»")
        if re.fullmatch(r"(егэ|огэ|мгу)ш\w*", lw) and not w[:3].isupper(): E(where, f"abbreviation prefix must be capitals: «{w}»")
        for yo, no_yo in G["yo_words"].items():
            if lw == no_yo and yo != no_yo: W(where, f"«{w}»: should it be «{yo}» (ё)? (ignore if it is the other word)")
        if any(ch.isdigit() for ch in w) or w.isupper() and len(w) <= 6: continue
        if lw in known or stem_hit: continue
        parts = re.split(r"[-–]", lw)
        if all(morph.word_is_known(x) or x in known for x in parts): continue
        if lw.startswith(("пантеон", "литфак")): continue
        sug = morph.parse(w)[0].normal_form
        E(where, f"unknown word «{w}» (typo? name? add to glossary known_words if it is correct) [{sug}]")

print("\n".join(errors)); print("\n".join(warns))
print(f"\nproofreading: {len(items)} strings, {len(errors)} error(s), {len(warns)} warning(s)")
sys.exit(1 if errors else 0)
