"""A write with unreadable base64 is refused, not turned into an empty file.

`PUT /repos/{owner}/{repo}/contents/{path}` with `content: "!!!!"` answered
`201 Created`, reported `size: 0`, and committed an empty blob. The bytes the
client meant to store were gone and the response said the write succeeded, which
is the worst possible pair: a caller has no reason to retry, and nothing to
recover from.

Two things made that happen. `b64d()` returned `b""` on any decode failure, and
`base64.b64decode()` without `validate=True` silently discards every character
outside the alphabet -- so "!!!!" is not an error to it, it is an empty payload.

GitHub refuses the same request with `422 content is not valid Base64`, which is
what these tests pin. The failed write must also leave the branch where it was:
a 422 that still moved the tip would be the same data loss with a better status
code.

Run: python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main as forge  # noqa: E402


class Fixture(unittest.TestCase):
    counter = 0

    def make_repo(self):
        Fixture.counter += 1
        name = "b64-%d" % Fixture.counter
        forge.create_repo({"name": name})
        return forge.get_repo(forge.VIEWER_LOGIN, name)

    def put(self, repo, path, body):
        return forge.rest_dispatch(
            "PUT", ["repos", repo.owner, repo.name, "contents", path], {}, body, "")

    def tip(self, repo):
        return repo.refs.get("refs/heads/" + repo.default_branch)


class InvalidBase64Test(Fixture):
    def test_characters_outside_the_alphabet_are_refused(self):
        repo = self.make_repo()
        with self.assertRaises(forge.HttpError) as caught:
            self.put(repo, "junk.txt", {"message": "m", "content": "!!!!"})
        self.assertEqual(caught.exception.status, 422)
        self.assertIn("Base64", caught.exception.message)

    def test_a_failed_write_creates_no_file(self):
        repo = self.make_repo()
        with self.assertRaises(forge.HttpError):
            self.put(repo, "junk.txt", {"message": "m", "content": "!!!!"})
        with self.assertRaises(forge.HttpError) as caught:
            forge.rest_dispatch(
                "GET", ["repos", repo.owner, repo.name, "contents", "junk.txt"], {}, None, "")
        self.assertEqual(caught.exception.status, 404)

    def test_a_failed_write_does_not_move_the_branch(self):
        repo = self.make_repo()
        self.put(repo, "real.txt", {"message": "m", "content": "aGk="})
        before = self.tip(repo)
        with self.assertRaises(forge.HttpError):
            self.put(repo, "junk.txt", {"message": "m", "content": "!!!!"})
        self.assertEqual(self.tip(repo), before)

    def test_truncated_padding_is_refused(self):
        repo = self.make_repo()
        with self.assertRaises(forge.HttpError):
            self.put(repo, "short.txt", {"message": "m", "content": "aGk"})

    def test_a_valid_payload_with_a_wrong_length_is_refused(self):
        repo = self.make_repo()
        with self.assertRaises(forge.HttpError):
            self.put(repo, "odd.txt", {"message": "m", "content": "aGk=aGk="})

    def test_the_message_names_the_problem_and_not_the_field(self):
        # "content is required" would send the caller looking for a missing
        # field when the field was there and only its encoding was wrong.
        repo = self.make_repo()
        with self.assertRaises(forge.HttpError) as caught:
            self.put(repo, "junk.txt", {"message": "m", "content": "!!!!"})
        self.assertEqual(caught.exception.message, "content is not valid Base64")


class ValidBase64Test(Fixture):
    def test_a_plain_payload_still_writes_the_bytes(self):
        repo = self.make_repo()
        status, payload, _headers = self.put(repo, "hello.txt",
                                            {"message": "m", "content": "aGk="})
        self.assertEqual(status, 201)
        self.assertEqual(payload["content"]["size"], 2)
        self.assertEqual(payload["content"]["content"], "aGk=")

    def test_a_wrapped_payload_is_accepted(self):
        # Clients wrap long content at 60 or 76 columns; the newlines are not
        # part of the payload and must not fail the decode.
        repo = self.make_repo()
        status, payload, _headers = self.put(
            repo, "wrapped.txt", {"message": "m", "content": "aGVs\nbG8g\nd29y\nbGQ=\n"})
        self.assertEqual(status, 201)
        self.assertEqual(payload["content"]["size"], 11)

    def test_an_empty_payload_is_still_a_legal_empty_file(self):
        repo = self.make_repo()
        status, payload, _headers = self.put(repo, "empty.txt",
                                            {"message": "m", "content": ""})
        self.assertEqual(status, 201)
        self.assertEqual(payload["content"]["size"], 0)

    def test_a_second_write_needs_the_sha_and_still_works(self):
        repo = self.make_repo()
        _s, first, _h = self.put(repo, "f.txt", {"message": "m", "content": "aGk="})
        status, second, _h = self.put(repo, "f.txt", {
            "message": "m2", "content": "Ynll", "sha": first["content"]["sha"]})
        self.assertEqual(status, 200)
        self.assertEqual(second["content"]["size"], 3)


if __name__ == "__main__":
    unittest.main()
