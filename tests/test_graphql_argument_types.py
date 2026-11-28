"""A wrong-typed GraphQL argument is a client error, not a server fault.

Every document below parses, so the request is well-formed GraphQL; the only
thing wrong with it is the type of one argument. Before the fix the literal
reached the resolver unchanged, `get_repo(1, ...)` raised AttributeError, and
graphql_dispatch never returned a payload — the HTTP layer caught the exception
and answered `500 Internal Server Error`, with no `errors` array to tell the
caller which argument was wrong. A client reading that 500 retries a request
that cannot ever succeed.

The mutation resolvers already answer this shape correctly ("input must be an
object"), so the fix only makes Query agree with them.

Run: python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main as forge  # noqa: E402


def gql(query, variables=None):
    return forge.graphql_dispatch({"query": query, "variables": variables or {}},
                                  "http://127.0.0.1:9")


class IllTypedArgumentTest(unittest.TestCase):
    """Every case here used to raise out of graphql_dispatch."""

    DOCUMENTS = [
        ('{ repository(owner: 1, name: "x") { name } }', "repository", None),
        ('{ repository(owner: "a", name: 2) { name } }', "repository", None),
        ('{ repository(owner: ["a"], name: "x") { name } }', "repository", None),
        ('{ repository(owner: true, name: "x") { name } }', "repository", None),
        ('{ node(id: 5) { id } }', "node", None),
        ('{ __type(name: 7) { name } }', "__type", None),
        ('query($o: String!) { repository(owner: $o, name: "x") { name } }',
         "repository", {"o": 5}),
    ]

    def test_an_ill_typed_argument_is_reported_as_a_field_error(self):
        for document, key, variables in self.DOCUMENTS:
            with self.subTest(document=document):
                status, payload = gql(document, variables)
                self.assertEqual(status, 200, payload)
                self.assertIn("errors", payload, payload)
                self.assertIsNone(payload["data"][key], payload)
                self.assertEqual(payload["errors"][0]["path"], [key], payload)
                self.assertIn("invalid value", payload["errors"][0]["message"], payload)

    def test_the_error_names_the_argument_that_was_wrong(self):
        _status, payload = gql('{ repository(owner: 1, name: "x") { name } }')
        self.assertIn('"owner"', payload["errors"][0]["message"], payload)

    def test_a_missing_argument_is_still_an_empty_lookup_not_an_error(self):
        # `owner` absent is a different thing from `owner` being the wrong type:
        # the lookup simply finds nothing, which is what it did before.
        status, payload = gql('{ repository(name: "x") { name } }')
        self.assertEqual(status, 200)
        self.assertNotIn("errors", payload, payload)
        self.assertIsNone(payload["data"]["repository"])

    def test_a_null_argument_is_still_an_empty_lookup(self):
        status, payload = gql('{ repository(owner: null, name: "x") { name } }')
        self.assertEqual(status, 200)
        self.assertNotIn("errors", payload, payload)
        self.assertIsNone(payload["data"]["repository"])


class CorrectlyTypedArgumentTest(unittest.TestCase):
    """The happy path and the introspection path must be untouched."""

    def test_a_repository_is_still_resolved_by_name(self):
        forge.create_repo({"name": "argtype-ok"})
        status, payload = gql('{ repository(owner: "%s", name: "argtype-ok") { name } }'
                              % forge.VIEWER_LOGIN)
        self.assertEqual(status, 200, payload)
        self.assertNotIn("errors", payload, payload)
        self.assertEqual(payload["data"]["repository"]["name"], "argtype-ok")

    def test_introspection_still_answers(self):
        status, payload = gql('{ __type(name: "Issue") { name } }')
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["data"]["__type"]["name"], "Issue")

    def test_a_node_id_still_resolves(self):
        forge.create_repo({"name": "argtype-node"})
        repo = forge.get_repo(forge.VIEWER_LOGIN, "argtype-node")
        status, payload = gql('{ node(id: "%s") { ... on Repository { name } } }'
                              % forge.gid("Repository", repo.seq))
        self.assertEqual(status, 200, payload)
        self.assertNotIn("errors", payload, payload)


if __name__ == "__main__":
    unittest.main()
