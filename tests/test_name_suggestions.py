import unittest

from lecture_asides.name_suggestions import suggest_names


def turn(i, speaker, text):
    return {"id": f"s{i:04}", "speaker": speaker, "text": text, "start": 2 * i, "end": 2 * i + 1}


class NameSuggestionTests(unittest.TestCase):
    def test_reply_names_the_questioner_including_unpunctuated_asr(self):
        for reply in ("Good question, Matia. It is due Friday.", "good question matia",
                      "That’s a great question, Matia!"):
            with self.subTest(reply=reply):
                result = suggest_names([turn(1, "Speaker 1", "When is the report due"),
                                        turn(2, "Speaker 2", reply)])
                self.assertEqual(len(result), 1)
                self.assertEqual((result[0]["speaker"], result[0]["name"]), ("Speaker 1", "Matia"))
                self.assertEqual(result[0]["evidence"], ["s0001", "s0002"])

    def test_self_introduction_and_repeat_address_through_mixed_turns(self):
        parts = [turn(1, "Speaker 1", "Hello everyone, I’m María-José O’Connor."),
                 turn(2, "Speaker 1", "Is this on the exam?"),
                 turn(3, "Speaker 2", "Excellent question, María-José O’Connor.")]
        mixed = dict(turn(1, "Unknown", "Combined transcript"), turns=parts[:2])
        name, = suggest_names([mixed, parts[2]])
        self.assertEqual(name["name"], "María-José O’Connor")
        self.assertEqual(name["evidence"], ["s0001", "s0003"])
        self.assertEqual(name["turns"], [["s0001", 0], ["s0001", 1], ["s0003", 0]])
        self.assertEqual(name["speaker"], "Speaker 1")

    def test_self_identification_does_not_require_a_greeting(self):
        for intro in ("My name is Ryan.", "My name’s Ryan and I have a question.", "I go by Ryan."):
            with self.subTest(intro=intro):
                name, = suggest_names([turn(1, "Speaker 3", intro)])
                self.assertEqual((name["name"], name["evidence"]), ("Ryan", ["s0001"]))

    def test_ordinary_mentions_examples_and_acknowledgements_without_a_name(self):
        for reply in ("Good question for Brian.", "Good question about Matia.", "Good question, everyone!",
                      "Good question, Matia and Brian.", "Good question. Matia wrote the article.",
                      "The example says, ‘My name is Matia.’", "Hi, I'm in section B.", "Ryan asked that too."):
            with self.subTest(reply=reply):
                self.assertFalse(suggest_names([turn(1, "Speaker 1", "Is that required?"),
                                                turn(2, "Speaker 2", reply)]))

    def test_unknown_intervening_distant_or_overlapping_turns_prevent_link(self):
        question = turn(1, "Speaker 1", "Can we use our notes?")
        reply = turn(2, "Speaker 2", "Great question, Brian.")
        for sequence in ([question, dict(reply, start=30, end=31)],
                         [question, dict(reply, start=2.5)],
                         [dict(question, speaker="Unknown"), reply], [question, dict(reply, speaker="Unknown")],
                         [question, dict(reply, speaker="Speaker 1")],
                         [question, turn(2, "Unknown", "Excuse me."), dict(reply, start=6, end=8)],
                         [dict(question, text="My notes are on my desk."), reply]):
            with self.subTest(sequence=sequence):
                self.assertFalse(suggest_names(sequence))

    def test_conflicting_or_shared_names_stay_unassigned(self):
        segments = [turn(1, "Speaker 1", "My name is Ryan."), turn(2, "Speaker 1", "Can we use notes?"),
                    turn(3, "Speaker 2", "Good question, Brian.")]
        self.assertFalse(suggest_names(segments))
        self.assertFalse(suggest_names([segments[0], turn(2, "Speaker 2", "My name is Ryan.")]))
