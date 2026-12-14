import unittest

from app.style import Style, describe_style, is_learnable, pair_replies


def msg(body, me=False, **extra):
    return {"body": body, "fromMe": me, **extra}


class StyleTests(unittest.TestCase):
    def test_pairs_group_a_burst_and_skip_bot_replies(self):
        messages = [
            msg("yo"), msg("you up?"), msg("yeah man", me=True),
            msg("cool"), msg("from the api", me=True, source="api"),
            msg("nice"), msg("old bot reply", me=True),
            msg("hmm"), msg("", me=True), msg("sent without a question", me=True),
        ]
        self.assertEqual(pair_replies(messages, {"old bot reply"}), [("yo you up?", "yeah man")])

    def test_private_or_sensitive_messages_are_not_learned(self):
        for text in ["", "x" * 200, "see https://a.b", "it's 445566", "me@mail.com", "my password is cat",
                     "pay me back", "I'm so sad today"]:
            with self.subTest(text=text):
                self.assertFalse(is_learnable(text))
        self.assertTrue(is_learnable("nah lazy today"))

    def test_description_needs_enough_replies_and_quotes_nothing(self):
        self.assertEqual(describe_style(["hi"]), "")
        text = describe_style(["nah lazy today"] * 6)
        self.assertIn("about 3 words", text)
        self.assertIn("lowercase", text)
        self.assertNotIn("lazy", text)

    def test_copied_examples_are_detected(self):
        style = Style(prompt="", quoted=["nah not yet u?", "yeah man"])
        self.assertTrue(style.is_copied("Nah, not yet u"))
        self.assertFalse(style.is_copied("yeah man"))
        self.assertFalse(style.is_copied("nah not really"))


if __name__ == "__main__":
    unittest.main()
