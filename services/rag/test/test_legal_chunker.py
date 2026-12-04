"""Focused regression tests for the isolated structure-aware chunker."""

import unittest

from services.rag.ingestion.legal_chunker import (
    ChunkingConfig,
    analyze_document,
    chunk_document,
)
from services.rag.ingestion.text_cleaner import clean_extracted_pages, clean_extracted_text
from services.rag.ingestion.chunk_validator import validate_chunks


def classified(chunks):
    return [chunk for chunk in chunks if chunk["classification_status"] == "classified"]


class LegalChunkingTests(unittest.TestCase):
    def test_bnss_section_48_keeps_all_four_subsections_and_page_provenance(self):
        pages = [
            {"page_number": 1, "text": "CHAPTER I\nPRELIMINARY\n1. Short title\n(1) This Act may be called the Example Sanhita.\n48. Obligation of person making arrest to inform about arrest, etc., to relative or friend.\n(1) The officer shall inform a relative."},
            {"page_number": 2, "text": "(2) Inform the arrested person.\n(3) Make an entry in the book.\n(4) Magistrate shall satisfy himself."},
        ]
        chunks, _ = chunk_document(pages, "bnss")
        section = next(c for c in classified(chunks) if c["section_number"] == "48")
        for marker in ("(1)", "(2)", "(3)", "(4)"):
            self.assertIn(marker, section["text"])
        self.assertEqual((section["start_page"], section["end_page"]), (1, 2))
        self.assertIn("relative or friend", section["section_title"])

    def test_bns_section_5_keeps_explanation_and_lettered_clauses(self):
        pages = [{"page_number": 1, "text": "CHAPTER II\nPUNISHMENTS\n1. Short title\n(1) This Act may be called the Example Sanhita.\n5. Commutation of sentence\nThe Government may commute punishment.\nExplanation.—For this section, appropriate Government means—\n(a) the Central Government; and\n(b) the State Government."}]
        chunks, _ = chunk_document(pages, "bns")
        section = next(c for c in classified(chunks) if c["section_number"] == "5")
        self.assertIn("Explanation", section["text"])
        self.assertIn("(a)", section["text"])
        self.assertIn("(b)", section["text"])

    def test_companies_amendment_notes_are_not_sections_or_definition_boundaries(self):
        pages = [{"page_number": 1, "text": "CHAPTER I\nPRELIMINARY\n1. Short title\n(1) This Act may be called the Companies Act.\n2. Definitions\n(1) In this Act,\n(a) \"company\" means a company;\n5. The Proviso ins. by Act 29 of 2020, s. 2 (w.e.f. 22-1-2021).\n1. The Explanation subs. by Act 1 of 2018, s. 2 (w.e.f. 7-5-2018).\n2. The words \"of five lakh rupees\" omitted by Act 21 of 2015, s. 2.\n(55) \"member\" means a person entered in the register.\n(56) \"memorandum\" means the memorandum of association."}]
        chunks, _ = chunk_document(pages, "companies")
        classified_chunks = classified(chunks)
        self.assertFalse(any(any(term in c["section_title"] for term in ("The Proviso ins.", "The Explanation subs.", "The words \"of five lakh")) for c in classified_chunks))
        self.assertTrue(any(c["section_number"] == "2" and "(55)" in c["text"] for c in classified_chunks))
        self.assertTrue(any("(a)" in c["text"] for c in classified_chunks))

    def test_statement_of_objects_and_reasons_is_unclassified_back_matter(self):
        pages = [{"page_number": 1, "text": "CHAPTER I\nPRELIMINARY\n1. Short title\n(1) This Act may be called the Example Act.\n2. Definitions\n(1) Terms are defined here.\nSTATEMENT OF OBJECTS AND REASONS\n1. A historical note.\n5. Accordingly, a Bill was introduced.\n7. The Bill seeks to achieve the above objectives."}]
        chunks, analysis = chunk_document(pages, "backmatter")
        classified_chunks = classified(chunks)
        self.assertTrue(any(c["section_number"] == "2" for c in classified_chunks))
        self.assertFalse(any(c["section_title"].startswith("Accordingly") for c in classified_chunks))
        self.assertTrue(any(c["classification_status"] == "unclassified" and "5. Accordingly" in c["text"] for c in chunks))
        self.assertTrue(analysis["exact_reconstruction"])

    def test_cleaned_text_repairs_mojibake_and_removes_page_artifacts(self):
        bad_dash = ''.join(map(chr, (0x00e2, 0x20ac, 0x201d)))
        bad_quote = ''.join(map(chr, (0x00e2, 0x20ac, 0x2122)))
        good_dash = chr(0x2014)
        good_quote = chr(0x2019)
        cleaned = clean_extracted_text('5. Title' + bad_dash + ' (1) It' + bad_quote + 's lawful.' + chr(10) + 'IndiaCode' + chr(10) + '21')
        self.assertIn('Title' + good_dash + ' (1)', cleaned)
        self.assertIn('It' + good_quote + 's lawful', cleaned)
        self.assertNotIn('IndiaCode', cleaned)
        self.assertNotIn(chr(10) + '21', cleaned)
        double_encoded = ''.join(map(chr, (0x00c3, 0x00a2, 0x00e2, 0x201a, 0x00ac, 0x00e2, 0x20ac, 0x009d)))
        fixed = clean_extracted_text('Title ' + double_encoded + ' (1)')
        self.assertIn('Title ' + good_dash + ' (1)', fixed)
        pages = clean_extracted_pages([{'page_number': 1, 'text': '5. Title' + bad_dash + ' (1) Text.' + chr(10) + 'IndiaCode' + chr(10) + '21'}])
        self.assertIn('Title' + good_dash, pages[0]['cleaned_text'])
        self.assertIn('IndiaCode', pages[0]['original_text'])
    def test_repeated_act_running_title_is_removed_from_cleaned_pages_only(self):
        pages = clean_extracted_pages([
            {"page_number": 1, "text": "THE EXAMPLE ACT, 2020\n1. Title\nText."},
            {"page_number": 2, "text": "THE EXAMPLE ACT, 2020\nContinuation."},
        ])
        self.assertNotIn("THE EXAMPLE ACT", pages[0]["cleaned_text"])
        self.assertNotIn("THE EXAMPLE ACT", pages[1]["cleaned_text"])
        self.assertIn("THE EXAMPLE ACT", pages[0]["original_text"])

    def test_oversized_section_splits_structurally_and_reconstructs(self):
        pages = [{"page_number": 1, "text": "CHAPTER I\nPRELIMINARY\n1. Short title\n(1) This Act may be called the Example Act.\n2. Long provision\n(1) " + "alpha " * 40 + "\n(2) " + "beta " * 40}]
        chunks, analysis = chunk_document(pages, "large", ChunkingConfig(max_words=25))
        children = [c for c in classified(chunks) if c["section_number"] == "2"]
        self.assertGreater(len(children), 1)
        self.assertTrue(all(c["section_title"] == "Long provision" for c in children))
        self.assertTrue(analysis["exact_reconstruction"])
        self.assertEqual(validate_chunks(chunks, pages=clean_extracted_pages(pages))["error_count"], 0)

    def test_bnss_toc_is_fallback_and_actual_body_is_detected(self):
        pages = [
            {"page_number": 1, "text": "TITLE\nARRANGEMENT OF SECTIONS\n1. Short title ........ 18\n2. Definitions ........ 18"},
            {"page_number": 2, "text": "CHAPTER I\nPRELIMINARY\n1. Short title, extent and commencement.\n(1) This Act may be called the Example Act."},
        ]
        chunks, analysis = chunk_document(pages, "bnss")
        self.assertEqual(analysis["body_start_page"], 2)
        self.assertTrue(any("ARRANGEMENT OF SECTIONS" in c["text"] and c["classification_status"] == "unclassified" for c in chunks))
        self.assertTrue(all(c["start_page"] >= 2 for c in classified(chunks)))
        self.assertEqual(classified(chunks)[0]["section_number"], "1")

    def test_kerala_ocr_spacing_preamble_and_part_are_detected(self):
        pages = [{"page_number": 1, "text": "CONTENTS\n1. Short title ...\nACT 6 OF 1959\nAn Act to provide education.\nWHEREAS the legislature considers it necessary.\nPART I\nPRELIMINARY\n1 . Short title\n(1) This Act may be called the Kerala Education Act."}]
        chunks, analysis = chunk_document(pages, "kerala")
        section = classified(chunks)[0]
        self.assertEqual(analysis["parts"], 1)
        self.assertEqual(section["section_number"], "1")
        self.assertEqual(section["part"], "I PRELIMINARY")

    def test_chapter_title_on_following_page_and_section_continuation(self):
        pages = [
            {"page_number": 4, "text": "CHAPTER II\n"},
            {"page_number": 5, "text": "CONSTITUTION OF COURTS\n1. Courts of the State\n(1) Text continues"},
            {"page_number": 6, "text": "on this page.\n2. Territorial divisions\n(1) Divisions are prescribed."},
        ]
        chunks, analysis = chunk_document(pages, "chapter")
        section = classified(chunks)[0]
        self.assertEqual(analysis["chapters"], 1)
        self.assertEqual(section["chapter_number"], "II")
        self.assertEqual(section["chapter_title"], "CONSTITUTION OF COURTS")
        self.assertEqual(section["start_page"], 5)
        self.assertEqual(section["end_page"], 6)
        self.assertIn("on this page.", section["text"])

    def test_subsection_clause_metadata_is_local_to_split_children(self):
        pages = [{"page_number": 7, "text": "1. Application\n(1) First provision.\n(a) Alpha.\n(b) Beta.\n(2) " + "word " * 20 + "\n(a) " + "alpha " * 20 + "\n(b) " + "beta " * 20 + "\n(3) Last."}]
        chunks, analysis = chunk_document(pages, "split", ChunkingConfig(max_words=15))
        children = classified(chunks)
        self.assertGreater(len(children), 1)
        self.assertGreaterEqual(analysis["subsections"], 3)
        self.assertGreaterEqual(analysis["clauses"], 2)
        self.assertTrue(all(c["section_number"] == "1" for c in children))
        self.assertIn("a", {c["clause_number"] for c in children})
        self.assertIn("b", {c["clause_number"] for c in children})
        self.assertTrue(all(c["subsection_number"] in {"1", "2", "3"} for c in children))

    def test_page_provenance_is_child_specific(self):
        pages = [
            {"page_number": 10, "text": "1. Long section\n(1) First part."},
            {"page_number": 11, "text": "(2) " + "word " * 30},
            {"page_number": 12, "text": "(3) Last part."},
        ]
        chunks, _ = chunk_document(pages, "pages", ChunkingConfig(max_words=10))
        children = classified(chunks)
        self.assertGreater(len(children), 1)
        self.assertEqual(children[0]["start_page"], 10)
        self.assertTrue(any(c["start_page"] == 11 for c in children))
        self.assertTrue(any(c["start_page"] == 12 for c in children))

    def test_exact_text_reconstruction_order_and_unclassified_preservation(self):
        pages = [
            {"page_number": 2, "text": "Preamble not recognized as a section.\nCONTENTS\n1. Summary ..."},
            {"page_number": 3, "text": "PART I\nPRELIMINARY\n1. Short title\n(1) Text."},
            {"page_number": 4, "text": "(2) Continued text."},
        ]
        chunks, analysis = chunk_document(pages, "exact")
        original = "\n".join(page["text"] for page in pages)
        self.assertTrue(analysis["exact_reconstruction"])
        self.assertEqual("".join(chunk["text"] for chunk in chunks), original)
        self.assertTrue(any(c["classification_status"] == "unclassified" and "CONTENTS" in c["text"] for c in chunks))
        self.assertLess(chunks[0]["start_page"], classified(chunks)[0]["start_page"])

    def test_empty_and_unrecognized_input_are_lossless(self):
        self.assertEqual(chunk_document([], "empty")[0], [])
        pages = [{"page_number": 1, "text": "Unknown structure\nKeep this legal text."}]
        chunks, analysis = chunk_document(pages, "unknown")
        self.assertEqual("".join(c["text"] for c in chunks), pages[0]["text"])
        self.assertTrue(all(c["classification_status"] == "unclassified" for c in chunks))
        self.assertTrue(analysis["exact_reconstruction"])
        self.assertIsNone(analyze_document([])["body_start_page"])


if __name__ == "__main__":
    unittest.main()
