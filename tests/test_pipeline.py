from __future__ import annotations

import json
import re
import unittest
from collections import Counter
from pathlib import Path

from fetch_data import apply_affiliation_overrides, extract_paper_institutions, extract_paper_authors, is_excluded_non_research_work, is_finance_management_science, load_article_filter_patterns, write_site_data


ROOT = Path(__file__).resolve().parent.parent


def institution(openalex_id: str, name: str, *, ror: str | None = None, country: str = "CN", kind: str = "education") -> dict:
    return {
        "id": f"https://openalex.org/{openalex_id}",
        "display_name": name,
        "ror": f"https://ror.org/{ror}" if ror else None,
        "country_code": country,
        "type": kind,
    }


def work(work_id: str, authors: list[list[dict]], year: int = 2024) -> dict:
    return {
        "id": f"https://openalex.org/{work_id}",
        "doi": f"https://doi.org/10.1/{work_id}",
        "title": f"Paper {work_id}",
        "publication_year": year,
        "authorships": [
            {"author": {"display_name": f"Author {index}"}, "institutions": institutions}
            for index, institutions in enumerate(authors, start=1)
        ],
        "primary_topic": {"subfield": {"display_name": "Finance"}},
    }


class InstitutionExtractionTests(unittest.TestCase):
    def test_duplicate_university_affiliations_count_once(self) -> None:
        xmu = institution("I1", "Xiamen University", ror="xmu")
        nber = institution("I2", "NBER", country="US", kind="nonprofit")
        item = work("W1", [[xmu, nber], [xmu], [xmu]])
        extracted = extract_paper_institutions(item)
        self.assertEqual(len(extracted), 1)
        self.assertIn("ror:xmu", extracted)

    def test_ror_filled_from_same_openalex_id(self) -> None:
        with_ror = institution("I1", "Xiamen University", ror="xmu")
        without_ror = institution("I1", "Xiamen University")
        item = work("W1B", [[with_ror], [without_ror]])
        extracted = extract_paper_institutions(item)
        self.assertEqual(["ror:xmu"], list(extracted))

    def test_hk_mo_tw_and_non_education_are_excluded(self) -> None:
        item = work("W2", [
            [institution("I1", "Peking University", ror="pku")],
            [institution("I2", "University of Hong Kong", country="HK")],
            [institution("I3", "University of Macau", country="MO")],
            [institution("I4", "National Taiwan University", country="TW")],
            [institution("I5", "Chinese Academy of Sciences", kind="government")],
        ])
        extracted = extract_paper_institutions(item)
        self.assertEqual(["ror:pku"], list(extracted))

    def test_manual_exclusion_is_applied(self) -> None:
        item = work("W3", [[institution("I4210099586", "Research Institute")]])
        self.assertEqual(extract_paper_institutions(item, {"I4210099586"}), {})

    def test_management_science_finance_classifier(self) -> None:
        self.assertTrue(is_finance_management_science(work("W4", [])))
        item = work("W5", [])
        item["primary_topic"]["subfield"]["display_name"] = "Marketing"
        self.assertFalse(is_finance_management_science(item))


class NonResearchFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.patterns = tuple(re.compile(pattern) for pattern in load_article_filter_patterns())

    def test_comment_and_reply_are_excluded(self) -> None:
        titles = [
            "A Price Theory of Multi-Sided Platforms: Comment",
            "A Comment on: Expected Uncertain Utility",
            "Comment on Inflation and Debt Rollover",
            "Detecting Potential Overbilling: Reply",
            "Corrigendum to Example Paper",
            "Editorial Introduction",
        ]
        for title in titles:
            with self.subTest(title=title):
                self.assertTrue(is_excluded_non_research_work({"title": title}, self.patterns))

    def test_regular_research_titles_are_kept(self) -> None:
        titles = [
            "The Economics of Content Moderation",
            "Price Competition in Large Markets",
            "Commentary on Market Design",
        ]
        for title in titles:
            with self.subTest(title=title):
                self.assertFalse(is_excluded_non_research_work({"title": title}, self.patterns))


class AuthorReviewFlagTests(unittest.TestCase):
    def test_multiple_mainland_affiliations_and_acknowledgment_are_flagged(self) -> None:
        item = work("WFLAG", [[
            institution("I1", "Sun Yat-sen University", ror="sysu"),
            institution("I2", "Peking University", ror="pku"),
        ]])
        item["authorships"][0]["raw_affiliation_strings"] = [
            "Peking University",
            "Sun Yat-sen University",
            "Conference workshop participants",
        ]
        authors = extract_paper_authors(item)
        flags = set(authors[0]["review_flags"])
        self.assertIn("multiple_mainland_institutions", flags)
        self.assertIn("multiple_affiliation_strings", flags)
        self.assertIn("acknowledgment_like_affiliation", flags)


class AffiliationOverrideTests(unittest.TestCase):
    def test_manual_override_replaces_wrong_openalex_affiliation(self) -> None:
        item = work("W4416284826", [[institution("I206777745", "Nanjing Audit University", ror="04zj2bd87")]])
        item["authorships"][0]["author"]["display_name"] = "Bingchao Huangfu"
        item["authorships"][0]["raw_author_name"] = "Bingchao Huangfu"
        overrides = {
            "W4416284826": {
                "authors": {
                    "Bingchao Huangfu": {
                        "mode": "replace",
                        "institutions": [{
                            "id": "I47720641",
                            "ror": "00p991c53",
                            "display_name": "Huazhong University of Science and Technology",
                            "country_code": "CN",
                            "type": "education",
                        }],
                    }
                }
            }
        }
        corrected = apply_affiliation_overrides(item, overrides)
        self.assertEqual(["ror:00p991c53"], list(extract_paper_institutions(corrected)))
        self.assertEqual(["ror:00p991c53"], extract_paper_authors(corrected)[0]["institutions"])


class AggregationTests(unittest.TestCase):
    def test_same_university_multiple_authors_adds_one_paper(self) -> None:
        xmu = institution("I1", "Xiamen University", ror="xmu")
        journals = [{
            "key": "joe",
            "name": "Journal of Econometrics",
            "short_name": "JOE",
            "tier": "A1",
            "discipline": "economics",
            "openalex_id": "S1",
        }]
        payload = write_site_data(
            journals=journals,
            journal_works={"joe": [work("W10", [[xmu], [xmu], [xmu]])]},
            enriched={},
            from_year=2018,
            to_year=2026,
            name_overrides={},
            excluded_ids=set(),
        )
        self.assertEqual(payload["meta"]["total_works"], 1)
        self.assertEqual(payload["journals"][0]["work_count"], 1)
        self.assertEqual(len(payload["works"][0]["institutions"]), 1)
        self.assertEqual(len(payload["works"][0]["authors"]), 3)
        self.assertTrue(all(author["institutions"] == ["ror:xmu"] for author in payload["works"][0]["authors"]))


class AcceptedPaperTests(unittest.TestCase):
    def test_manual_accepted_paper_is_counted_and_labeled(self) -> None:
        journals = [{
            "key": "ms",
            "name": "Management Science",
            "short_name": "MS",
            "tier": "A2",
            "discipline": "finance",
            "openalex_id": "S1",
        }]
        enriched = {
            "I47720641": {
                "id": "https://openalex.org/I47720641",
                "display_name": "Huazhong University of Science and Technology",
                "ror": "https://ror.org/00p991c53",
                "country_code": "CN",
                "type": "education",
            }
        }
        payload = write_site_data(
            journals=journals,
            journal_works={"ms": []},
            enriched=enriched,
            from_year=2018,
            to_year=2026,
            name_overrides={},
            excluded_ids=set(),
            accepted_papers=[{
                "id": "accepted-demo",
                "journal_key": "ms",
                "year": 2026,
                "title": "Accepted Asset Pricing Paper",
                "source_url": "https://example.org/accepted",
                "authors": [{
                    "name": "Cheng Yan",
                    "openalex_institution_ids": ["I47720641"],
                }],
            }],
        )
        self.assertEqual(payload["meta"]["accepted_record_count"], 1)
        self.assertEqual(payload["works"][0]["status"], "accepted")
        self.assertEqual(payload["works"][0]["journal"], "ms")
        self.assertEqual(payload["works"][0]["authors"][0]["name"], "Cheng Yan")


class GeneratedDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        path = ROOT / "data" / "ranking-data.json"
        if not path.exists():
            raise unittest.SkipTest("Generated data is not available.")
        cls.data = json.loads(path.read_text(encoding="utf-8"))

    def test_journal_tier_counts(self) -> None:
        counts = Counter((journal["tier"], journal["discipline"]) for journal in self.data["journals"])
        self.assertEqual(counts[("A1", "economics")], 22)
        self.assertEqual(counts[("A2", "economics")], 14)
        self.assertEqual(counts[("A3", "economics")], 14)
        self.assertEqual(counts[("A1", "finance")], 3)
        self.assertEqual(counts[("A2", "finance")], 5)
        self.assertEqual(counts[("A3", "finance")], 3)
        self.assertEqual(self.data["meta"]["total_journals"], 61)

    def test_years_and_duplicate_institution_keys(self) -> None:
        for item in self.data["works"]:
            self.assertGreaterEqual(item["year"], 2018)
            self.assertLessEqual(item["year"], 2026)
            self.assertEqual(len(item["institutions"]), len(set(item["institutions"])))

    def test_each_work_has_author_affiliations(self) -> None:
        institution_keys = {item["key"] for item in self.data["institutions"]}
        for item in self.data["works"]:
            self.assertIsInstance(item.get("authors"), list)
            for author in item["authors"]:
                self.assertTrue(author["name"])
                self.assertTrue(set(author["institutions"]).issubset(set(item["institutions"])))
                self.assertTrue(set(author["institutions"]).issubset(institution_keys))

    def test_non_research_items_absent(self) -> None:
        titles = {item["title"] for item in self.data["works"]}
        self.assertNotIn("A Price Theory of Multi-Sided Platforms: Comment", titles)
        self.assertGreater(self.data["meta"]["non_research_excluded"], 0)

    def test_known_false_affiliations_are_corrected(self) -> None:
        works = {item["id"]: item for item in self.data["works"]}
        sy = next(item for item in self.data["institutions"] if item["name_en"] == "Sun Yat-sen University")
        pk = next(item for item in self.data["institutions"] if item["name_en"] == "Peking University")
        miaojie = works["W3148739890"]
        self.assertNotIn(sy["key"], miaojie["institutions"])
        self.assertIn(pk["key"], miaojie["institutions"])
        self.assertNotIn("W3144103139", works)
        self.assertNotIn("W2591974765", works)

    def test_review_audit_files_exist(self) -> None:
        self.assertGreater(self.data["meta"]["review_record_count"], 0)
        self.assertTrue((ROOT / "data" / "affiliation-audit.csv").exists())
        self.assertTrue((ROOT / "data" / "affiliation-audit-full.csv").exists())

    def test_excluded_institutes_absent(self) -> None:
        excluded = {"I4210099586", "I4403928416"}
        present = {item["openalex_id"] for item in self.data["institutions"]}
        self.assertFalse(excluded & present)


if __name__ == "__main__":
    unittest.main()

