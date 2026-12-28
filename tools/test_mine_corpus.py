# -*- coding: utf-8 -*-
"""آزمون واحد کاوشگر روی پیکرهٔ «ساختگی» — فقط برای راستی‌آزمایی منطق کد، نه متن واقعی شاهنامه."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(__file__))
import mine_corpus as mc

# بیت‌های ساختگی (آزمایشی)
FAKE = [{"catId": 1, "title": "داستان آزمایشی", "episodes": [
    {"id": 100, "title": "بخش ۱", "ganjoorUrl": "https://ganjoor.net/x/sh1", "verses": [
        {"ci": 1, "m1": "یکی پهلوان بود رستمِ نامدار", "m2": "که او را پسر بود نامش سهراب"},
        {"ci": 2, "m1": "ز شهر زابلستان و زابل برفت", "m2": "کیِ‌قباد را دید و رستم شنفت"},
        {"ci": 3, "m1": "پسر داشت کلاهور نام آور", "m2": "ز دژ سپنجاب شاه شنگل رسید"},
        {"ci": 4, "m1": "کلاهور بیامد به کوه سپید", "m2": "که نامش بدی نام او کلاهور"},
        {"ci": 5, "m1": "شاه کهرم بیامد ز شهر کهرم", "m2": "ز رود کهرم پسر بود نامش"}]},
    {"id": 101, "title": "بخش ۲", "ganjoorUrl": "https://ganjoor.net/x/sh2", "verses": [
        {"ci": 1, "m1": "دختر شنگل آمد به دژ سپنجاب", "m2": "دژ سپنجاب شد خانهٔ شاه شنگل"}]}]}]


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.corpus = os.path.join(self.d, "c.json")
        json.dump(FAKE, open(self.corpus, "w", encoding="utf-8"), ensure_ascii=False)

    def test_norm(self):
        self.assertEqual(mc.norm("كيِ‌قُباد، «رستم»"), "کی قباد رستم")

    def test_match_exact_and_no_double_count(self):
        corpus = mc.load_corpus(self.corpus)
        r = mc.mine(corpus, {"zabol": ["زابل"], "zabolestan": ["زابلستان"],
                             "qobad": ["کی قباد", "قباد"]})
        self.assertEqual(r["zabol"]["count"], 1)       # «زابلستان» زیررشتهٔ «زابل» شمرده نمی‌شود
        self.assertEqual(r["zabolestan"]["count"], 1)
        self.assertEqual(r["qobad"]["count"], 1)        # «کی قباد» و «قباد» یک ذکر است

    def test_mentions_shape(self):
        corpus = mc.load_corpus(self.corpus)
        r = mc.mine(corpus, {"rostam": ["رستم"]})["rostam"]
        b = mc.mention_block("rostam", r)
        self.assertEqual(b["mentionCount"], 2)
        self.assertEqual(b["poemIds"], [100])
        rows = mc.mention_rows("rostam", r)
        self.assertEqual(rows[0]["fullUrl"], "/x/sh1")

    def test_discover_finds_names_and_places(self):
        corpus = mc.load_corpus(self.corpus)
        known = mc.known_tokens(["رستم", "سهراب"])
        persons, places = mc.discover(corpus, known, set(), min_score=3)
        toks = {p["token"] for p in persons}
        self.assertIn("کلاهور", toks)
        self.assertIn("شنگل", toks)
        self.assertNotIn("رستم", toks)                  # شناخته‌شده حذف می‌شود
        self.assertNotIn("نامدار", toks)                # واژهٔ عام
        ptok = {p["token"] for p in places}
        self.assertIn("سپنجاب", ptok)

    def test_recompute_handles_zero_count_block_and_seed(self):
        data = os.path.join(self.d, "d2"); os.makedirs(data)
        json.dump({"meta": {}, "characters": [
            {"id": "shangol", "name": "شنگل", "mentions": {"researchId": "x", "mentionCount": 0, "poemCount": 0, "poemIds": []}},
            {"id": "k", "name": "کهرم", "mentions": {"researchId": "k", "mentionCount": 9, "poemCount": 1, "poemIds": [1]}}]},
            open(os.path.join(data, "characters.json"), "w", encoding="utf-8"), ensure_ascii=False)
        json.dump({"meta": {}, "locations": []}, open(os.path.join(data, "locations.json"), "w"))
        seed = os.path.join(self.d, "s.json")
        json.dump({"shangol": ["شنگل"]}, open(seed, "w", encoding="utf-8"), ensure_ascii=False)
        out = os.path.join(self.d, "r.json")
        mc.main(["recompute", "--corpus", self.corpus, "--data", data, "--seed", seed, "--out", out])
        rows = json.load(open(out, encoding="utf-8"))
        self.assertEqual([r["id"] for r in rows], ["shangol"])   # فقط بلوک صفر
        self.assertEqual(rows[0]["mentionCount"], 3)

    def test_suggest_surfaces(self):
        self.assertEqual(mc.suggest_surfaces("ارسطالیس (ارسطو)"), ["ارسطالیس", "ارسطو"])
        self.assertEqual(mc.suggest_surfaces("بهرام (پسر گودرز)"), ["بهرام"])
        self.assertEqual(mc.suggest_surfaces("گرگین (در دوازده‌رخ)"), ["گرگین"])

    def test_apply_rejects_without_evidence(self):
        data = os.path.join(self.d, "data"); os.makedirs(data)
        json.dump({"meta": {"categories": [{"id": "heroes_and_kings"}]}, "characters": []},
                  open(os.path.join(data, "characters.json"), "w"))
        json.dump({"meta": {"types": [{"id": "fortress"}]}, "locations": []},
                  open(os.path.join(data, "locations.json"), "w"))
        json.dump({"dynasties": []}, open(os.path.join(data, "genealogy.json"), "w"))
        json.dump({"meta": {}, "mentions": []}, open(os.path.join(data, "mentions_by_poem.json"), "w"))
        adj = os.path.join(self.d, "a.json")
        json.dump([{"id": "kalahur", "name": "کلاهور", "category": "heroes_and_kings",
                    "surfaces": ["کلاهور"]}], open(adj, "w", encoding="utf-8"), ensure_ascii=False)
        with self.assertRaises(SystemExit):
            mc.main(["apply", "--corpus", self.corpus, "--data", data,
                     "--adjudicated", adj, "--out", os.path.join(self.d, "o")])

    def test_apply_end_to_end(self):
        data = os.path.join(self.d, "data"); os.makedirs(data)
        json.dump({"meta": {"count": 0, "categories": [{"id": "heroes_and_kings"}]}, "characters": []},
                  open(os.path.join(data, "characters.json"), "w"))
        json.dump({"meta": {"count": 0, "types": [{"id": "fortress"}]}, "locations": []},
                  open(os.path.join(data, "locations.json"), "w"))
        json.dump({"dynasties": [{"dynasty_id": "d1", "members": []}]},
                  open(os.path.join(data, "genealogy.json"), "w"))
        json.dump({"meta": {}, "mentions": []}, open(os.path.join(data, "mentions_by_poem.json"), "w"))
        adj = os.path.join(self.d, "a.json")
        json.dump([
            {"id": "shangol", "name": "شنگل", "category": "heroes_and_kings", "role": "شاه",
             "surfaces": ["شنگل"], "evidence": ["cat 1 poem 100 ci 3"],
             "genealogy": {"dynasty_id": "d1", "children": []}},
            {"id": "kalahur", "name": "کلاهور", "category": "heroes_and_kings",
             "surfaces": ["کلاهور"], "evidence": ["cat 1 poem 100 ci 3"],
             "genealogy": {"dynasty_id": "d1", "father_id": "shangol"}},
            {"id": "sepanjab", "kind": "location", "name": "سپنجاب", "type": "fortress",
             "surfaces": ["سپنجاب"], "evidence": ["x"]}],
            open(adj, "w", encoding="utf-8"), ensure_ascii=False)
        out = os.path.join(self.d, "o")
        mc.main(["apply", "--corpus", self.corpus, "--data", data, "--adjudicated", adj, "--out", out])
        C = json.load(open(os.path.join(out, "characters.json"), encoding="utf-8"))
        self.assertEqual(C["meta"]["count"], 2)
        k = next(x for x in C["characters"] if x["id"] == "kalahur")
        self.assertEqual(k["mentions"]["mentionCount"], 3)
        G = json.load(open(os.path.join(out, "genealogy.json"), encoding="utf-8"))
        sh = next(m for m in G["dynasties"][0]["members"] if m["id"] == "shangol")
        self.assertIn("kalahur", sh["children"])      # پیوند دوسویه
        L = json.load(open(os.path.join(out, "locations.json"), encoding="utf-8"))
        self.assertEqual(L["locations"][0]["mentions"]["mentionCount"], 3)


if __name__ == "__main__":
    unittest.main()
