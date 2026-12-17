"""Regression checks for the pages generated from the published collection."""

import html
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

import build


class ReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.posts = build.load_content(build.BLOG_ROOT, "post", False)
        pages = build.load_content(build.PAGES_ROOT, "page", False)
        cls.config = build.load_config()
        build.render_site(cls.config, cls.posts, pages, cls.root)

    def test_article_titles_text_and_anchors(self):
        for post in self.posts:
            with self.subTest(slug=post.slug):
                page = (self.root / post.output_rel_path).read_text()
                self.assertEqual(page.count("<h1"), 1)
                self.assertIn(f"<h1>{post.title}</h1>", html.unescape(page))
                body = re.search(r'<div class="article-body">(.*?)</div>\s*<footer class="article-end">',
                                 page, re.S).group(1)
                # Only heading levels may change. All text, markup and IDs must survive.
                self.assertEqual(re.sub(r"(</?h)[1-6]\b", r"\1", body),
                                 re.sub(r"(</?h)[1-6]\b", r"\1", post.html_body))
                for anchor in re.findall(r'<li><a href="#([^"]+)"', page.split(body)[0]):
                    self.assertIn(f'id="{anchor}"', body)
                tags = re.findall(r'href="/blog/\?tag=([^"]+)"', page)
                self.assertEqual([unquote(tag) for tag in tags], post.tags)

    def test_archive_order_and_filter_choices(self):
        archive = (self.root / "blog/index.html").read_text()
        links = re.findall(r'<h2><a href="([^"]+)"', archive)
        chronological = sorted(self.posts, key=lambda p: p.date_value, reverse=True)
        self.assertEqual(links, [post.url for post in chronological])
        choices = re.findall(r'<button [^>]*data-tag="([^"]+)"', archive)
        self.assertCountEqual(list(map(html.unescape, choices)), build.build_tag_map(self.posts).keys())
        self.assertTrue((self.root / "static/archive.js").is_file())

    def test_homepage_groups(self):
        home = (self.root / "index.html").read_text()
        links = re.findall(r'<a class="post-card" href="([^"]+)"', home)
        self.assertEqual(len(links), len(set(links)))
        projects = [p for p in self.posts if p.category.lower() == "projects"]
        self.assertNotIn("Featured writing", home)
        self.assertNotIn("Latest writing", home)
        pins = self.config.get("pinned_writing") or []
        writing = build.homepage_writing(self.posts, pins)
        self.assertEqual(links, [p.url for p in build.sort_posts_for_display(projects) + writing])
        if writing:
            self.assertEqual(home.count('id="writing"'), 1)
            section = home.split('id="writing"')[1].split("</section>")[0]
            self.assertIn('>Writing</h2>', section)
            self.assertEqual(section.count('class="tag tag-pinned"'),
                             sum(p.pinned or p.slug in pins for p in writing))
            if projects:
                self.assertLess(home.index('id="projects"'), home.index('id="writing"'))
        if projects:
            self.assertIn("Selected Projects", home)
            self.assertIn('id="projects"', home)
            self.assertIn('id="work"', home)

    def test_writing_pin_order_and_fallback(self):
        essays = build.sort_posts_for_display([p for p in self.posts if p.category != "Projects"])
        self.assertEqual(build.homepage_writing(self.posts, []), essays[:4])
        if len(essays) >= 2:
            pins = [essays[-1].slug, "missing", essays[-1].slug, essays[-2].slug]
            pins.extend(p.slug for p in self.posts if p.category == "Projects")
            expected = [essays[-1], essays[-2]] + essays[:-2][:2]
            self.assertEqual(build.homepage_writing(self.posts, pins), expected)

    def test_category_aliases(self):
        archive = (self.root / "blog/index.html").read_text()
        labels = {"Notions": "Note to Self", "Philosophy": "Note to Self", "Work": "Projects"}
        counts = {}
        for post in self.posts:
            metadata, _ = build.parse_frontmatter(post.source_path.read_text(encoding="utf-8"), post.source_path)
            category = metadata.get("category", "")
            expected = labels.get(category, category)
            self.assertEqual(post.category, expected)
            if expected:
                counts[expected] = counts.get(expected, 0) + 1
                page = (self.root / post.output_rel_path).read_text()
                self.assertIn(f'href="/blog/?category={expected}">{expected}</a>', unquote(page))
        for label, count in counts.items():
            self.assertIn(f'{label} ({count})</button>', archive)

    def test_related_posts_are_relevant(self):
        for post in self.posts:
            related = build.related_posts(post, self.posts)
            self.assertLessEqual(len(related), 2)
            self.assertNotIn(post, related)
            for other in related:
                self.assertTrue(set(post.tags).intersection(other.tags) or post.category == other.category)
