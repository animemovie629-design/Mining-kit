#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
کاوشگر پیکرهٔ شاهنامه — تأیید، کشف و ثبت موجودیت‌ها بر پایهٔ متن واقعی گنجور.

ورودی پیکره: assets/shahnameh.json (خروجی fetch_shahnameh.py؛ ۴۹٬۶۱۰ بیت).
قالب: [{catId,title,episodes:[{id,title,ganjoorUrl,verses:[{ci,m1,m2}]}]}]

زیرفرمان‌ها
  verify     فهرست نامزدها (کاندید) را با پیکره می‌سنجد: ذکر، شعرها، بیت‌های شاهد
  discover   نام‌های ناشناخته را از الگوهای متنی (پسر/دختر/نام/شاه/شهر/دژ…) می‌یابد
             و «بستهٔ بازبینی» (packet) برای داوری می‌سازد
  recompute  برای شخصیت‌ها/مکان‌های موجودِ بدون ذکر، رویهٔ پیشنهادی می‌سازد و می‌شمارد
  apply      ورودی‌های داوری‌شده را به دادهٔ v2 اضافه می‌کند (ذکرها از پیکره محاسبه می‌شود)

اصل: هیچ ورودی بدون شاهد متنی اضافه نمی‌شود. ذکرها فقط از پیکره می‌آیند، نه از حافظه.
"""
import argparse
import collections
import copy
import json
import os
import re
import sys

# ---------------------------------------------------------------- نرمال‌سازی
_DIAC = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_PUNCT = re.compile(r"[،؛.؟!«»:()\[\]{},٫٬\-–—\"'…]")
_SPACES = re.compile(r"\s+")


def norm(s: str) -> str:
    s = (s or "")
    for a, b in (("ي", "ی"), ("ى", "ی"), ("ك", "ک"), ("ۀ", "ه"), ("ة", "ه"),
                 ("أ", "ا"), ("إ", "ا")):
        s = s.replace(a, b)
    s = s.replace("\u200c", " ").replace("\u200d", "").replace("\ufeff", "")
    s = _DIAC.sub("", s)
    s = _PUNCT.sub(" ", s)
    return _SPACES.sub(" ", s).strip()


def toks(s: str):
    n = norm(s)
    return n.split(" ") if n else []


# ---------------------------------------------------------------- پیکره
class Couplet:
    __slots__ = ("cat_id", "cat_title", "poem_id", "poem_title", "url", "ci",
                 "t1", "t2", "m1", "m2")


def load_corpus(path):
    data = json.load(open(path, encoding="utf-8"))
    out = []
    for st in data:
        for ep in st.get("episodes", []):
            for v in ep.get("verses", []):
                c = Couplet()
                c.cat_id = st.get("catId", 0)
                c.cat_title = st.get("title", "")
                c.poem_id = ep.get("id", 0)
                c.poem_title = ep.get("title", "")
                url = ep.get("ganjoorUrl", "") or ""
                c.url = url.replace("https://ganjoor.net", "")
                c.ci = v.get("ci", 0)
                c.m1, c.m2 = v.get("m1", ""), v.get("m2", "")
                c.t1, c.t2 = toks(c.m1), toks(c.m2)
                out.append(c)
    return out


def load_dictionary(path):
    if not path or not os.path.exists(path):
        return set()
    d = json.load(open(path, encoding="utf-8"))
    return {norm(k) for k in d}


# ---------------------------------------------------------------- تطبیق دقیق توکنی
class Matcher:
    """تطبیق توکن‌دقیق در سطح مصراع. هر موجودیت: بلندترین رویه، بدون هم‌پوشانی."""

    def __init__(self, entities):
        # entities: {id: [surface,...]}
        self.index = collections.defaultdict(list)
        for eid, surfaces in entities.items():
            for s in surfaces:
                t = tuple(toks(s))
                if t:
                    self.index[t[0]].append((t, eid, s))
        for k in self.index:
            self.index[k].sort(key=lambda x: -len(x[0]))

    def scan(self, tokens):
        """-> [(eid, surface_str, start, length)]"""
        hits, covered = [], collections.defaultdict(set)
        for i, tk in enumerate(tokens):
            for t, eid, s in self.index.get(tk, ()):
                if tokens[i:i + len(t)] == list(t):
                    span = set(range(i, i + len(t)))
                    if covered[eid] & span:
                        continue
                    covered[eid] |= span
                    hits.append((eid, s, i, len(t)))
        return hits


def mine(corpus, entities, evidence_n=3):
    m = Matcher(entities)
    res = {e: {"count": 0, "poems": collections.OrderedDict(), "cats": set(),
               "surfaces": collections.Counter(), "evidence": []}
           for e in entities}
    for c in corpus:
        for tokens in (c.t1, c.t2):
            for eid, s, _, _ in m.scan(tokens):
                r = res[eid]
                r["count"] += 1
                r["surfaces"][s] += 1
                r["cats"].add(c.cat_id)
                p = r["poems"].setdefault(c.poem_id, {
                    "catId": c.cat_id, "catTitle": c.cat_title,
                    "poemTitle": c.poem_title, "fullUrl": c.url,
                    "surfaces": collections.Counter()})
                p["surfaces"][s] += 1
                if len(r["evidence"]) < evidence_n and not any(
                        e[1] == c.poem_id and e[2] == c.ci for e in r["evidence"]):
                    r["evidence"].append((c.cat_id, c.poem_id, c.ci, f"{c.m1} / {c.m2}"))
    return res


def mention_rows(entity_id, r):
    rows = []
    for pid, p in r["poems"].items():
        for s, n in p["surfaces"].items():
            rows.append({"entityId": entity_id, "poemId": pid, "catId": p["catId"],
                         "catTitle": p["catTitle"], "poemTitle": p["poemTitle"],
                         "surface": s, "count": n, "fullUrl": p["fullUrl"]})
    return rows


def mention_block(entity_id, r):
    if r["count"] == 0:
        return None
    return {"researchId": entity_id, "mentionCount": r["count"],
            "poemCount": len(r["poems"]), "poemIds": sorted(r["poems"])}


# ---------------------------------------------------------------- کمکی
def word_freq(corpus):
    f = collections.Counter()
    for c in corpus:
        f.update(c.t1)
        f.update(c.t2)
    return f


STOP = set("""
او من تو ما شما ایشان این آن همی همه هر هیچ خود را که چه چون چو کنون اکنون
یکی دو سه چهار پنج بود بود است نیست شد کرد گفت داد آمد رفت باشد باید شود
نام نامش نامی نامور نامدار بزرگ بزرگان نیک نیکو بد پیر جوان کهتر مهتر کوچک
جهان گیتی جهاندار پاک ایران توران روم چین شاه شهر دژ کوه رود دریا دشت مرز بوم
کشور پدر مادر پسر پور دختر برادر خواهر داماد همسر زن شوی مرد کس کسی دل جان تن
سر دست پای روی بخت نیز هم تا بر بر در از به با بی بن بیش کم دیگر هنگام روز شب
خرد دین داد مهر کین جنگ رزم بزم می جام تخت تاج گاه گنج سپاه لشکر اسب تیر تیغ
گرز ساز سخن راز آیین رسم پهلوان سپهدار سالار موبد دبیر وزیر مرزبان خاقان قیصر
دیو ایزد بانو اژدها گرد سپهبد کدخدای نبیره نواده نواسه نیای کی
""".split())

REL = {"پسر", "پور", "دختر", "برادر", "پدر", "مادر", "نبیره", "نواده", "نواسه",
       "خواهر", "داماد", "همسر", "نیای"}
TITLE = {"شاه", "شهریار", "سپهدار", "سالار", "پهلوان", "موبد", "دبیر", "وزیر",
         "مرزبان", "خاقان", "قیصر", "دیو", "ایزد", "بانو", "اژدها", "سپهبد", "گرد"}
PLACE_CUES = {"شهر": "city_region", "دژ": "fortress", "کوه": "mountain",
              "رود": "river_sea", "دریا": "river_sea", "دریای": "river_sea",
              "دشت": "battlefield", "مرز": "city_region", "بوم": "city_region",
              "کشور": "city_region", "بیابان": "city_region", "باره": "fortress"}


def known_tokens(entity_names):
    s = set()
    for n in entity_names:
        s.update(toks(n))
    return s


def discover(corpus, known, dictionary, min_score=3):
    freq = word_freq(corpus)
    per = collections.defaultdict(lambda: {"name": 0, "rel": 0, "title": 0,
                                           "ev": [], "polys": set()})
    pl = collections.defaultdict(lambda: {"n": 0, "types": collections.Counter(),
                                          "ev": [], "polys": set()})

    def ok(t):
        return (len(t) >= 3 and t not in STOP and t not in known
                and not t.isdigit() and re.fullmatch(r"[\u0600-\u06FF]+", t))

    def add(table, t, kind, c):
        d = table[t]
        d[kind] += 1
        d["polys"].add(c.poem_id)
        if len(d["ev"]) < 3:
            d["ev"].append((c.cat_id, c.poem_id, c.ci, f"{c.m1} / {c.m2}"))

    for c in corpus:
        for T in (c.t1, c.t2):
            n = len(T)
            for i, t in enumerate(T):
                nxt = T[i + 1] if i + 1 < n else None
                prv = T[i - 1] if i > 0 else None
                # الگوهای «نام»: نامش X | نام X | نام او X | X نام
                if t in ("نامش", "نامشان") and nxt and ok(nxt):
                    add(per, nxt, "name", c)
                if t == "نام":
                    if nxt and ok(nxt):
                        add(per, nxt, "name", c)
                    if nxt in ("او", "آن", "وی", "این") and i + 2 < n and ok(T[i + 2]):
                        add(per, T[i + 2], "name", c)
                    if prv and ok(prv):
                        add(per, prv, "name", c)
                if t in REL and nxt and ok(nxt):
                    add(per, nxt, "rel", c)
                if t in TITLE and nxt and ok(nxt):
                    add(per, nxt, "title", c)
                if t in PLACE_CUES and nxt and ok(nxt):
                    d = pl[nxt]
                    d["n"] += 1
                    d["types"][PLACE_CUES[t]] += 1
                    d["polys"].add(c.poem_id)
                    if len(d["ev"]) < 3:
                        d["ev"].append((c.cat_id, c.poem_id, c.ci, f"{c.m1} / {c.m2}"))

    persons = []
    for t, d in per.items():
        score = 3 * d["name"] + 2 * d["rel"] + d["title"]
        if score < min_score:
            continue
        persons.append({"token": t, "score": score, "freq": freq[t],
                        "poems": len(d["polys"]), "cues": {k: d[k] for k in ("name", "rel", "title")},
                        "inDictionary": t in dictionary, "evidence": d["ev"]})
    persons.sort(key=lambda x: (-x["score"], -x["freq"]))
    places = []
    for t, d in pl.items():
        if d["n"] < 2:
            continue
        places.append({"token": t, "count": d["n"], "freq": freq[t],
                       "poems": len(d["polys"]),
                       "typeGuess": d["types"].most_common(1)[0][0],
                       "inDictionary": t in dictionary, "evidence": d["ev"]})
    places.sort(key=lambda x: (-x["count"], -x["freq"]))
    return persons, places


def write_packets(persons, places, outdir, size=40):
    os.makedirs(outdir, exist_ok=True)
    items = [("person", p) for p in persons] + [("place", p) for p in places]
    n = 0
    for start in range(0, len(items), size):
        n += 1
        lines = [f"# بستهٔ بازبینی {n:03d}",
                 "",
                 "برای هر ردیف تعیین کنید: شخص/مکان/نه (واژهٔ عام)، شناسه‌ٔ هویت (اگر همان موجودیتِ "
                 "موجود است)، دسته، نقش، و رویه‌های املایی. فقط بر پایهٔ بیت‌های شاهد.",
                 ""]
        for i, (kind, p) in enumerate(items[start:start + size], start + 1):
            if kind == "person":
                head = (f"### {i}. {p['token']} — شخص؟ امتیاز {p['score']}، بسامد {p['freq']}، "
                        f"{p['poems']} شعر، نشانه‌ها {p['cues']}"
                        + (" ⚠ در واژه‌نامه هست" if p["inDictionary"] else ""))
            else:
                head = (f"### {i}. {p['token']} — مکان؟ ({p['typeGuess']}) "
                        f"{p['count']} نشانه، بسامد {p['freq']}، {p['poems']} شعر")
            lines.append(head)
            for cat, pid, ci, txt in p["evidence"]:
                lines.append(f"- [cat {cat} · poem {pid} · ci {ci}] {txt}")
            lines.append("")
        with open(os.path.join(outdir, f"packet_{n:03d}.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    return n


# ---------------------------------------------------------------- recompute (رویهٔ پیشنهادی)
_PAREN = re.compile(r"\(([^)]*)\)")


def suggest_surfaces(name, aliases=()):
    base = _PAREN.sub("", name).strip()
    cands = [base] + [a for a in aliases]
    for inner in _PAREN.findall(name):
        # فقط داخل پرانتزهایی که «نام» باشند، نه توضیح (پسر/دختر/در/همسر …)
        w = toks(inner)
        if w and len(w) <= 2 and not (set(w) & (REL | {"در", "پادشاه", "شاه"})):
            cands.append(inner)
    seen, out = set(), []
    for c in cands:
        k = norm(c)
        if k and k not in seen:
            seen.add(k)
            out.append(c)
    return out


# ---------------------------------------------------------------- فرمان‌ها
def cmd_verify(a):
    corpus = load_corpus(a.corpus)
    dic = load_dictionary(a.dictionary)
    freq = word_freq(corpus)
    cands = json.load(open(a.candidates, encoding="utf-8"))
    cands = cands["candidates"] if isinstance(cands, dict) else cands
    ents = {c["id"]: c["surfaces"] for c in cands}
    res = mine(corpus, ents)
    out = []
    for c in cands:
        r = res[c["id"]]
        single = [s for s in c["surfaces"] if len(toks(s)) == 1]
        amb = any(norm(s) in dic and freq[norm(s)] > 3 * max(r["count"], 1) for s in single)
        out.append({**c, "verified": r["count"] > 0,
                    "mentionCount": r["count"], "poemCount": len(r["poems"]),
                    "poemIds": sorted(r["poems"]), "ambiguousSurface": bool(amb),
                    "evidence": r["evidence"],
                    "surfaceCounts": dict(r["surfaces"])})
    json.dump({"meta": {"corpusCouplets": len(corpus)}, "results": out},
              open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = sum(1 for x in out if x["verified"])
    print(f"verify: {ok}/{len(out)} نامزد در پیکره (از {len(corpus)} بیت) یافت شد → {a.out}")


def cmd_discover(a):
    corpus = load_corpus(a.corpus)
    dic = load_dictionary(a.dictionary)
    data = a.data
    names = []
    for fn, key in (("characters.json", "characters"), ("locations.json", "locations")):
        p = os.path.join(data, fn)
        if os.path.exists(p):
            for e in json.load(open(p, encoding="utf-8"))[key]:
                names.append(e["name"])
                names.extend(e.get("aliases") or [])
    mrows = os.path.join(data, "mentions_by_poem.json")
    if os.path.exists(mrows):
        names.extend(r["surface"] for r in json.load(open(mrows, encoding="utf-8"))["mentions"])
    if a.candidates and os.path.exists(a.candidates):
        cc = json.load(open(a.candidates, encoding="utf-8"))
        for c in (cc["candidates"] if isinstance(cc, dict) else cc):
            names.extend(c["surfaces"])
    persons, places = discover(corpus, known_tokens(names), dic, a.min_score)
    json.dump({"persons": persons, "places": places},
              open(os.path.join(a.outdir, "discover.json") if os.path.isdir(a.outdir) else
                   (os.makedirs(a.outdir, exist_ok=True) or os.path.join(a.outdir, "discover.json")),
                   "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n = write_packets(persons, places, a.outdir)
    print(f"discover: {len(persons)} شخص‌نامزد، {len(places)} مکان‌نامزد → {n} بستهٔ بازبینی در {a.outdir}")


def cmd_recompute(a):
    corpus = load_corpus(a.corpus)
    dic = load_dictionary(a.dictionary)
    freq = word_freq(corpus)
    ents, meta = {}, {}
    seed = {}
    if a.seed and os.path.exists(a.seed):
        seed = {k: v for k, v in json.load(open(a.seed, encoding="utf-8")).items()
                if not k.startswith("_")}
    for fn, key in (("characters.json", "characters"), ("locations.json", "locations")):
        for e in json.load(open(os.path.join(a.data, fn), encoding="utf-8"))[key]:
            mb = e.get("mentions")
            if mb and (mb.get("mentionCount") or 0) > 0 and not a.all:
                continue          # «بلوک ذکر با شمارش صفر» هم نیازمند بازشماری است
            surf = suggest_surfaces(e["name"], e.get("aliases") or [])
            if e["id"] in seed:
                surf = seed[e["id"]]
            ents[e["id"]] = surf
            meta[e["id"]] = (e["name"], key)
    res = mine(corpus, ents)
    rows = []
    for eid, r in res.items():
        single = [s for s in ents[eid] if len(toks(s)) == 1]
        amb = any(norm(s) in dic and freq[norm(s)] > 3 * max(r["count"], 1) for s in single)
        rows.append({"id": eid, "name": meta[eid][0], "kind": meta[eid][1],
                     "suggestedSurfaces": ents[eid], "mentionCount": r["count"],
                     "poemCount": len(r["poems"]), "ambiguousSurface": bool(amb),
                     "evidence": r["evidence"]})
    json.dump(rows, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"recompute: {len(rows)} موجودیت بدون ذکر بررسی شد؛ "
          f"{sum(1 for r in rows if r['mentionCount'])} مورد ذکر یافتند → {a.out}")


def _check_unique(chars, locs):
    ids = [x["id"] for x in chars] + [x["id"] for x in locs]
    dup = [i for i, n in collections.Counter(ids).items() if n > 1]
    if dup:
        raise SystemExit(f"FATAL: شناسهٔ تکراری: {dup}")


def cmd_apply(a):
    corpus = load_corpus(a.corpus)
    src = a.data
    C = json.load(open(os.path.join(src, "characters.json"), encoding="utf-8"))
    L = json.load(open(os.path.join(src, "locations.json"), encoding="utf-8"))
    G = json.load(open(os.path.join(src, "genealogy.json"), encoding="utf-8"))
    M = json.load(open(os.path.join(src, "mentions_by_poem.json"), encoding="utf-8"))
    ad = json.load(open(a.adjudicated, encoding="utf-8"))
    ad = ad["entries"] if isinstance(ad, dict) else ad
    cats = {c["id"] for c in C["meta"]["categories"]}
    ltypes = {t["id"] for t in L["meta"]["types"]}
    chars = {x["id"]: x for x in C["characters"]}
    locs = {x["id"]: x for x in L["locations"]}
    ents = {e["id"]: e["surfaces"] for e in ad if e.get("surfaces")}
    res = mine(corpus, ents)
    members = {m["id"]: (d, m) for d in G["dynasties"] for m in d["members"]}
    added = {"characters": 0, "locations": 0, "mentionsUpdated": 0, "genealogy": 0}
    new_rows = []
    for e in ad:
        eid, kind, op = e["id"], e.get("kind", "character"), e.get("op", "add")
        r = res.get(eid)
        block = mention_block(eid, r) if r else None
        if op == "mentions":
            tgt = chars.get(eid) or locs.get(eid)
            if not tgt:
                raise SystemExit(f"FATAL: {eid} موجود نیست")
            if block:
                tgt["mentions"] = block
                M["mentions"] = [x for x in M["mentions"] if x["entityId"] != eid]
                new_rows.extend(mention_rows(eid, r))
                added["mentionsUpdated"] += 1
            continue
        if kind == "character":
            if eid in chars:
                raise SystemExit(f"FATAL: {eid} پیش‌تر هست (از op=mentions استفاده کنید)")
            if e["category"] not in cats:
                raise SystemExit(f"FATAL: دستهٔ نامعتبر {e['category']} برای {eid}")
            if not e.get("evidence"):
                raise SystemExit(f"FATAL: {eid} بدون بیت شاهد (evidence) پذیرفته نمی‌شود")
            rec = {"id": eid, "name": e["name"], "category": e["category"],
                   "role": e.get("role", ""), "era": e.get("era", ""),
                   "bio": e.get("bio", ""), "sources": ["mine_v3"],
                   "inGenealogy": False, "dynastyIds": [], "mentions": block}
            if e.get("aliases"):
                rec["aliases"] = e["aliases"]
            C["characters"].append(rec)
            chars[eid] = rec
            added["characters"] += 1
        else:
            if eid in locs:
                raise SystemExit(f"FATAL: {eid} پیش‌تر هست")
            if e["type"] not in ltypes:
                raise SystemExit(f"FATAL: نوع مکان نامعتبر {e['type']}")
            rec = {"id": eid, "name": e["name"], "type": e["type"],
                   "lat": e.get("lat"), "lng": e.get("lng"), "era": e.get("era", ""),
                   "description": e.get("description", ""), "source": "mine_v3",
                   "mentions": block}
            L["locations"].append(rec)
            locs[eid] = rec
            added["locations"] += 1
        if r:
            new_rows.extend(mention_rows(eid, r))
        g = e.get("genealogy")
        if g:
            d = next((d for d in G["dynasties"] if d["dynasty_id"] == g["dynasty_id"]), None)
            if d is None:
                raise SystemExit(f"FATAL: دودمان {g['dynasty_id']} نیست")
            m = {"id": eid, "name": e["name"], "role": g.get("role", e.get("role", "")),
                 "father_id": g.get("father_id"), "mother_id": g.get("mother_id"),
                 "spouses": g.get("spouses", []), "children": g.get("children", []),
                 "notes": g.get("notes", "")}
            d["members"].append(m)
            members[eid] = (d, m)
            chars[eid]["inGenealogy"] = True
            chars[eid]["dynastyIds"] = [g["dynasty_id"]]
            added["genealogy"] += 1
    # پیوند دوسویهٔ والد↔فرزند و همسر↔همسر
    for eid, (d, m) in list(members.items()):
        for pk in ("father_id", "mother_id"):
            p = m.get(pk)
            if p and p in members and eid not in members[p][1]["children"]:
                members[p][1]["children"].append(eid)
        for sp in m.get("spouses", []):
            if sp in members and eid not in members[sp][1]["spouses"]:
                members[sp][1]["spouses"].append(eid)
    M["mentions"].extend(new_rows)
    M["meta"]["count"] = len(M["mentions"])
    _check_unique(C["characters"], L["locations"])
    C["meta"]["count"] = len(C["characters"])
    C["meta"]["withMentions"] = sum(1 for x in C["characters"] if x.get("mentions"))
    L["meta"]["count"] = len(L["locations"])
    L["meta"]["withMentions"] = sum(1 for x in L["locations"] if x.get("mentions"))
    os.makedirs(a.out, exist_ok=True)
    for fn, obj in (("characters.json", C), ("locations.json", L), ("genealogy.json", G),
                    ("mentions_by_poem.json", M)):
        json.dump(obj, open(os.path.join(a.out, fn), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    for fn in ("orphans.json", "meta.json", "README.md", "CHANGELOG_FA.md"):
        if os.path.exists(os.path.join(src, fn)) and not os.path.exists(os.path.join(a.out, fn)):
            open(os.path.join(a.out, fn), "wb").write(open(os.path.join(src, fn), "rb").read())
    print("apply:", added, "→", a.out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("verify", "discover", "recompute", "apply"):
        p = sub.add_parser(name)
        p.add_argument("--corpus", default="assets/shahnameh.json")
        p.add_argument("--dictionary", default="assets/dictionary.json")
        p.add_argument("--data", default="shahnameh_app_data_v2")
        if name == "verify":
            p.add_argument("--candidates", required=True)
            p.add_argument("--out", default="verify_report.json")
        if name == "discover":
            p.add_argument("--candidates", default="")
            p.add_argument("--outdir", default="mining_out")
            p.add_argument("--min-score", type=int, default=3)
        if name == "recompute":
            p.add_argument("--out", default="recompute_report.json")
            p.add_argument("--all", action="store_true")
            p.add_argument("--seed", default="tools/surfaces_seed.json")
        if name == "apply":
            p.add_argument("--adjudicated", required=True)
            p.add_argument("--out", default="shahnameh_app_data_v3")
    a = ap.parse_args(argv)
    {"verify": cmd_verify, "discover": cmd_discover,
     "recompute": cmd_recompute, "apply": cmd_apply}[a.cmd](a)


if __name__ == "__main__":
    main()
