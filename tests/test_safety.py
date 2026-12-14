import unittest

from app.safety import clean_reply, review_reason
from app.webhook import build_history


class ReviewReasonTests(unittest.TestCase):
    def test_sensitive_messages_need_review_even_when_draft_sounds_casual(self):
        cases = [
            ("I feel really upset today", "Me too, what's up?"),
            ("can you lend me 500 rupees?", "Sure, I'll send it now."),
            ("meet me at the cafe at 5 pm", "Got it, see you there."),
            ("kal mil sakta hai?", "haan kal milte hain"),
            ("I'm outside, call me", "one sec"),
            ("bhai 500 paise bhej de", "haan bhejta hu"),
            ("aaj bahut pareshan hu", "kya hua?"),
            ("I am nervous about it", "you'll be fine"),
            ("are you free tomorrow?", "sure, meet at the cafe"),
        ]
        for incoming, draft in cases:
            with self.subTest(incoming=incoming):
                self.assertIsNotNone(review_reason(incoming, draft))

    def test_questions_about_whereabouts_need_review(self):
        for text in ["where are you", "bro where r u", "kaha hai tu", "reached?"]:
            with self.subTest(text=text):
                self.assertEqual(review_reason(text, "at home"), "asks where you are")
        self.assertIsNone(review_reason("where did you get that", "some shop online"))

    def test_hinglish_draft_is_fine_when_matching_the_friend(self):
        self.assertIsNone(review_reason("kya haal", "bas mast, tu bata", "match"))

    def test_repetition_needs_review(self):
        self.assertEqual(
            review_reason("what's up dude", "haan bhai kya chal raha haan bhai kya chal raha"),
            "repetitive draft",
        )

    def test_casual_reply_can_be_sent(self):
        self.assertIsNone(review_reason("what's up dude", "not much, how about you?"))

    def test_emoji_is_removed_before_sending(self):
        self.assertEqual(clean_reply("hey there 😄  how are you?"), "hey there how are you?")

    def test_hinglish_draft_needs_review(self):
        self.assertEqual(review_reason("what's up?", "haan bhai, all good"), "non-English draft")

    def test_bad_historical_replies_do_not_feed_the_next_prompt(self):
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "haan bhai kya chal raha haan bhai kya chal raha"},
            {"role": "assistant", "content": "hey!"},
        ]
        self.assertEqual([message.content for message in build_history(messages)], ["hello", "hey!"])


if __name__ == "__main__":
    unittest.main()
