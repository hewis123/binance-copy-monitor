from __future__ import annotations

import unittest
import hashlib

from yingcapital_monitor.telegram_setup import SetupError, resolve_private_chat


def message(username, chat_id, chat_type="private", sender_id=None):
    return {"message": {"from": {"id": chat_id if sender_id is None else sender_id, "username": username, "is_bot": False}, "chat": {"id": chat_id, "type": chat_type}}}


class PrivateRecipientTests(unittest.TestCase):
    def test_binding_code_works_without_a_username(self):
        update = message("", 909)
        update["message"]["text"] = "/start FERS_unique_code"
        digest = hashlib.sha256(b"FERS_unique_code").hexdigest()
        self.assertEqual(resolve_private_chat([message("other_user", 101), update], binding_code_sha256=digest), 909)

    def test_wrong_binding_code_never_matches_a_known_username(self):
        update = message("targetuser", 909)
        update["message"]["text"] = "/start different_code"
        digest = hashlib.sha256(b"FERS_unique_code").hexdigest()
        with self.assertRaises(SetupError):
            resolve_private_chat([update], "targetuser", binding_code_sha256=digest)

    def test_only_the_named_private_recipient_matches(self):
        updates = [message("someone_else", 101), message("TargetUser", 202, "group"), message("TargetUser", 303), message("TargetUser", 303)]
        self.assertEqual(resolve_private_chat(updates, "@targetuser"), 303)

    def test_multiple_ids_for_one_username_are_rejected(self):
        with self.assertRaises(SetupError):
            resolve_private_chat([message("targetuser", 303), message("targetuser", 404)], "targetuser")

    def test_sender_chat_mismatch_is_rejected(self):
        with self.assertRaises(SetupError):
            resolve_private_chat([message("targetuser", 303, sender_id=404)], "targetuser")

    def test_missing_recipient_never_chooses_another_user(self):
        with self.assertRaises(SetupError):
            resolve_private_chat([message("someone_else", 101)], "targetuser")
