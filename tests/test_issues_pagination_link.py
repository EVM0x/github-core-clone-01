"""The issues list sends the Link header that pagination depends on.

The README lists `pagination via Link: rel="next"` as a REST feature, and
`/user/repos` does emit it. The issues list called `paginate()` with an empty
base URL and an empty path, then popped the header it had just built, so
`GET /repos/{owner}/{repo}/issues?per_page=2` answered with two issues and no
Link at all. A client that follows Link -- which is how every GitHub SDK pages
a list -- reads that as "this is the whole list" and silently stops after the
first page.

The same function then recomputed per_page/page/start by hand to slice the
list a second time. `paginate()` had already done that work, so the fix returns
its window instead of rebuilding one.

Run: python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main as forge  # noqa: E402

BASE = "http://127.0.0.1:9"


class Fixture(unittest.TestCase):
    counter = 0

    def make_repo(self, issues=()):
        Fixture.counter += 1
        name = "link%d" % Fixture.counter
        forge.create_repo({"name": name})
        repo = forge.get_repo(forge.VIEWER_LOGIN, name)
        for title in issues:
            forge.create_issue(repo, {"title": title})
        return repo

    def list_issues(self, repo, query):
        status, payload, headers = forge.rest_dispatch(
            "GET", ["repos", repo.owner, repo.name, "issues"], query, None, BASE)
        self.assertEqual(status, 200)
        return payload, headers


class IssuesLinkHeaderTest(Fixture):
    def test_a_page_before_the_last_one_links_forward(self):
        repo = self.make_repo(["a", "b", "c", "d", "e"])
        payload, headers = self.list_issues(repo, {"per_page": "2"})
        self.assertEqual(len(payload), 2)
        link = headers.get("Link")
        self.assertIsNotNone(link, "no Link header on a paged list")
        self.assertIn('rel="next"', link)
        self.assertIn("page=2", link)
        self.assertIn('rel="last"', link)
        self.assertIn("page=3", link)

    def test_the_link_is_absolute_and_points_at_this_repository(self):
        repo = self.make_repo(["a", "b", "c"])
        _payload, headers = self.list_issues(repo, {"per_page": "2"})
        link = headers["Link"]
        self.assertIn("<%s/api/v3/repos/%s/%s/issues?" % (BASE, repo.owner, repo.name), link)

    def test_a_middle_page_links_backwards_too(self):
        repo = self.make_repo(["a", "b", "c", "d", "e"])
        payload, headers = self.list_issues(repo, {"per_page": "2", "page": "2"})
        self.assertEqual(len(payload), 2)
        link = headers["Link"]
        self.assertIn('rel="prev"', link)
        self.assertIn("page=1", link)
        self.assertIn('rel="first"', link)
        self.assertIn('rel="next"', link)

    def test_the_last_page_has_no_next(self):
        repo = self.make_repo(["a", "b", "c", "d", "e"])
        _payload, headers = self.list_issues(repo, {"per_page": "2", "page": "3"})
        link = headers.get("Link") or ""
        self.assertNotIn('rel="next"', link)
        self.assertIn('rel="prev"', link)

    def test_a_single_page_has_no_link_at_all(self):
        repo = self.make_repo(["a", "b"])
        _payload, headers = self.list_issues(repo, {"per_page": "30"})
        self.assertIsNone(headers.get("Link"))

    def test_the_window_matches_the_page_it_links_from(self):
        repo = self.make_repo(["a", "b", "c", "d", "e"])
        first, _ = self.list_issues(repo, {"per_page": "2", "page": "1"})
        second, _ = self.list_issues(repo, {"per_page": "2", "page": "2"})
        self.assertEqual([i["title"] for i in first], ["e", "d"])
        self.assertEqual([i["title"] for i in second], ["c", "b"])

    def test_a_page_past_the_end_is_empty_and_links_back(self):
        repo = self.make_repo(["a", "b", "c"])
        payload, headers = self.list_issues(repo, {"per_page": "2", "page": "9"})
        self.assertEqual(payload, [])
        self.assertIn('rel="prev"', headers.get("Link") or "")

    def test_paging_the_whole_list_yields_every_issue_once(self):
        repo = self.make_repo(["a", "b", "c", "d", "e"])
        seen = []
        page = 1
        while True:
            payload, headers = self.list_issues(repo, {"per_page": "2", "page": str(page)})
            seen.extend(i["title"] for i in payload)
            if 'rel="next"' not in (headers.get("Link") or ""):
                break
            page += 1
        self.assertEqual(seen, ["e", "d", "c", "b", "a"])


if __name__ == "__main__":
    unittest.main()
