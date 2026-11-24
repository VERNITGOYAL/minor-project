import unittest

import pymupdf as fitz

from app.services.format_service import check_paper_format


class PaperFormatCheckTests(unittest.TestCase):
    def test_returns_scores_and_checks_for_supported_formats(self):
        document = fitz.open()
        page = document.new_page(width=612, height=792)
        page.insert_text((72, 72), "Abstract", fontsize=11)
        body = (
            "This research paper describes a study and its results. "
            "The methods were documented and the findings were reviewed. "
        ) * 8
        page.insert_textbox(fitz.Rect(72, 100, 540, 700), body, fontsize=11)
        page.insert_text((72, 730), "References", fontsize=11)

        report = check_paper_format(document.tobytes())

        self.assertEqual(report["page_count"], 1)
        self.assertEqual(len(report["formats"]), 6)
        self.assertIn(report["detected_format"], {item["id"] for item in report["formats"]})
        for format_result in report["formats"]:
            self.assertGreaterEqual(format_result["score"], 0)
            self.assertLessEqual(format_result["score"], 100)
            self.assertTrue(format_result["checks"])

    def test_rejects_non_pdf_content(self):
        with self.assertRaisesRegex(ValueError, "does not appear to be a PDF"):
            check_paper_format(b"not a pdf")

    def test_rejects_image_only_or_empty_text_pdf(self):
        document = fitz.open()
        document.new_page()

        with self.assertRaisesRegex(ValueError, "too little extractable text"):
            check_paper_format(document.tobytes())


if __name__ == "__main__":
    unittest.main()
