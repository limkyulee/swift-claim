from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

from embedding_daemon.chunker import chunk_text
from embedding_daemon.loaders import sha256_file


class ChunkerTests(unittest.TestCase):
    def test_extracts_article_page_and_chunk_metadata(self) -> None:
        text = (
            "제1조 (보상하는 손해)\n"
            "항공기 지연이 4시간 이상이면 보험금을 지급한다.\n"
            "\f"
            "제2조 (보상하지 않는 손해)\n"
            "고의로 발생한 손해는 보상하지 않는다.\n"
        )

        chunks = chunk_text(
            text,
            source_file_name="terms.md",
            coverage_type="FLIGHT_DELAY",
            chunk_size=200,
            overlap=20,
        )

        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].metadata["page_no"], 1)
        self.assertEqual(chunks[0].metadata["clause_no"], "1")
        self.assertEqual(chunks[0].metadata["chunk_index"], 0)
        self.assertIn("source_file_name: terms.md", chunks[0].content)
        self.assertEqual(chunks[1].metadata["page_no"], 2)
        self.assertEqual(chunks[1].metadata["clause_no"], "2")

    def test_recursive_split_respects_size_limit_for_body(self) -> None:
        paragraph = "가나다라마바사아자차카타파하 " * 80
        chunks = chunk_text(
            f"제1조 (보험금 지급기준)\n{paragraph}",
            source_file_name="terms.txt",
            coverage_type="BAGGAGE",
            chunk_size=120,
            overlap=20,
        )

        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            body = chunk.content.split("\n\n", 1)[1]
            self.assertLessEqual(len(body), 120)


class LoaderTests(unittest.TestCase):
    def test_sha256_file_detects_same_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            first = Path(tmp_dir) / "first.txt"
            second = Path(tmp_dir) / "second.txt"
            first.write_text("same terms", encoding="utf-8")
            second.write_text("same terms", encoding="utf-8")

            self.assertEqual(sha256_file(first), sha256_file(second))


class SimilarityTests(unittest.TestCase):
    def test_cosine_similarity_formula(self) -> None:
        left = [1.0, 1.0]
        right = [1.0, 0.0]
        dot = sum(a * b for a, b in zip(left, right, strict=True))
        left_norm = math.sqrt(sum(a * a for a in left))
        right_norm = math.sqrt(sum(b * b for b in right))

        self.assertAlmostEqual(dot / (left_norm * right_norm), 1 / math.sqrt(2))


if __name__ == "__main__":
    unittest.main()
