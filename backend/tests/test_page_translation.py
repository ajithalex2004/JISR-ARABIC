"""Textbook pages get real English: the AI translates a page's lines in one batch (cached), the web
translators cover the rest, and a line with no translation stays empty instead of echoing the Arabic."""
import json
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.ai.gateway import AIResponse
from backend.database import Base
from backend.models import LineTranslation
from backend.modules.curriculum import authoring

PAGE = ["أسأل زملائي عن الإجازة:", "أين كنت؟\nمتى رجعت؟"]


class PageTranslationTest(unittest.TestCase):
    def setUp(self):
        authoring._TRANSLATION_CACHE.clear()
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db_patch = patch.object(authoring, "_translation_db", self.Session)
        self.db_patch.start()

    def tearDown(self):
        self.db_patch.stop()
        authoring._TRANSLATION_CACHE.clear()
        self.engine.dispose()

    def test_ai_translates_the_page_in_one_batch_and_caches_it(self):
        calls = []

        def fake_generate(request, **_):
            calls.append(request)
            lines = json.loads(request.prompt)["lines"]
            english = {"أسأل زملائي عن الإجازة:": "I ask my classmates about the holiday:",
                       "أين كنت؟": "Where were you?", "متى رجعت؟": "When did you come back?"}
            return AIResponse(text=json.dumps({"translations": [english[l] for l in lines]}), provider="gemini", model="m")

        with patch("backend.ai.gateway.available", return_value=True), \
                patch("backend.ai.gateway.generate", side_effect=fake_generate), \
                patch.object(authoring, "_translate_ar_to_en", side_effect=AssertionError("web translator not needed")):
            first = authoring.translate_paragraphs(PAGE)
            # An instruction to the pupil is phrased as a command ("I ask my…" → "Ask your…").
            self.assertEqual(first, ["Ask your classmates about the holiday:", "Where were you?\nWhen did you come back?"])
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].feature, "page_translation")
            # Saved for good: the page costs nothing the second time, even after a restart (memory cleared).
            authoring._TRANSLATION_CACHE.clear()
            self.assertEqual(authoring.translate_paragraphs(PAGE), first)
            self.assertEqual(len(calls), 1)

    def test_no_translation_is_empty_not_the_arabic(self):
        with patch("backend.ai.gateway.available", return_value=False), \
                patch("urllib.request.urlopen", side_effect=OSError("offline")):
            result = authoring.translate_paragraphs(PAGE)
        self.assertEqual(result, ["", ""])
        self.assertNotIn("Lesson text", "".join(result))


    def test_instructions_become_commands_and_passages_keep_their_i(self):
        f = authoring.as_instruction
        self.assertEqual(f("أَنْظُرُ إِلَى الصُّوَرِ فِي الأَسْفَلِ، وَأَكْتُبُ اسْمَ المَكَانِ الَّذِي سَأَخْتَارُهُ.",
                           "I look at the pictures below, and I write the name of the place I will choose."),
                         "Look at the pictures below, and write the name of the place you will choose.")
        self.assertEqual(f("أَخْتَارُ وَأَتَحَدَّثُ (نَشَاطٌ ثُنَائِيٌّ)", "I choose and speak (pair activity)"),
                         "Choose and speak (pair activity)")
        self.assertEqual(f("أَسْتَمِعُ", "I listen"), "Listen")
        self.assertEqual(f("٢ أُلَوِّنُ الصُّورَةَ", "2. I color the picture"), "2. Color the picture")
        self.assertEqual(f("قَبْلَ القِرَاءَةِ: أُلْقِي نَظْرَةً سَرِيعَةً. أُحَاوِلُ أَنْ أَتَعَرَّفَ",
                           "Before Reading: I take a quick glance. I attempt to deduce the idea."),
                         "Before Reading: Take a quick glance. Attempt to deduce the idea.")
        # A time phrase before the instruction.
        self.assertEqual(f("قَبْلَ الاسْتِمَاعِ أَتَأَمَّلُ الرُّسُومَاتِ.", "Before listening, you look at the pictures."),
                         "Before listening, look at the pictures.")
        self.assertEqual(f("بَعْدَ الاسْتِمَاعِ أُجِيبُ عَنِ الأَسْئِلَةِ وَأُنَاقِشُ زُمَلَائِي.",
                           "After listening, I answer the questions and I discuss with my classmates."),
                         "After listening, answer the questions and discuss with your classmates.")
        self.assertEqual(f("بَعْدَ المُحَادَثَةِ: أُجِيبُ عَنْ أَسْئِلَةِ زُمَلَائِي", "After the conversation: I answer my classmates' questions"),
                         "After the conversation: Answer your classmates' questions")
        # ...but not a story that happens to start with a time phrase.
        self.assertEqual(f("قَبْلَ النَّوْمِ قَرَأْتُ قِصَّةً", "Before sleeping, I read a story"), "Before sleeping, I read a story")
        # A reading passage is a person speaking: unchanged.
        self.assertEqual(f("قَضَيْتُ إِجَازَتِي الصَّيْفِيَّةَ", "I spent my summer vacation"), "I spent my summer vacation")

    def test_the_web_translators_follow_the_same_rule(self):
        with patch("backend.ai.gateway.available", return_value=False), \
                patch.object(authoring, "_translate_ar_to_en", return_value="I write my name"):
            self.assertEqual(authoring.translate_paragraphs(["أَكْتُبُ اسْمِي"]), ["Write your name"])

    def test_translations_are_saved_in_the_database(self):
        with patch("backend.ai.gateway.available", return_value=False), \
                patch.object(authoring, "_translate_ar_to_en", return_value="Write your name"):
            authoring.translate_paragraphs(["أَكْتُبُ اسْمِي"])
        db = self.Session()
        row = db.query(LineTranslation).one()
        self.assertEqual((row.arabic, row.english, row.source, row.rule), ("أَكْتُبُ اسْمِي", "Write your name", "web", authoring.TRANSLATION_RULE))
        db.close()

    def test_a_translation_from_an_older_rule_is_made_again(self):
        db = self.Session()
        db.add(LineTranslation(key=authoring._translation_key("أَكْتُبُ اسْمِي"), arabic="أَكْتُبُ اسْمِي",
                               english="I write my name", source="ai", rule="v1"))
        db.commit(); db.close()
        with patch("backend.ai.gateway.available", return_value=False), \
                patch.object(authoring, "_translate_ar_to_en", return_value="Write your name"):
            self.assertEqual(authoring.translate_paragraphs(["أَكْتُبُ اسْمِي"]), ["Write your name"])

    def test_a_teachers_correction_always_wins(self):
        db = self.Session()
        db.add(LineTranslation(key=authoring._translation_key("أَكْتُبُ اسْمِي"), arabic="أَكْتُبُ اسْمِي",
                               english="Write your full name", source="teacher", rule="v1"))
        db.commit(); db.close()
        with patch("backend.ai.gateway.available", return_value=True), \
                patch("backend.ai.gateway.generate", side_effect=AssertionError("no AI needed")), \
                patch.object(authoring, "_translate_ar_to_en", side_effect=AssertionError("no web needed")):
            self.assertEqual(authoring.translate_paragraphs(["أَكْتُبُ اسْمِي"]), ["Write your full name"])
        authoring._store_translation("أَكْتُبُ اسْمِي", "Machine text", source="ai")   # never overwrites it
        db = self.Session()
        self.assertEqual(db.query(LineTranslation).one().english, "Write your full name")
        db.close()

if __name__ == "__main__":
    unittest.main()
