import unittest

import helpers  # noqa: F401

from pahest.markdown import to_html


class MarkdownTest(unittest.TestCase):
    def test_blocks(self):
        h = to_html("# Title\n\nSome **bold** and *it* and `code`.\n\n```python\nx = 1 < 2\n```\n\n> quoted\n\n---")
        self.assertIn("<h3>Title</h3>", h)
        self.assertIn("<strong>bold</strong>", h)
        self.assertIn("<em>it</em>", h)
        self.assertIn("<code>code</code>", h)
        self.assertIn("<pre><code>x = 1 &lt; 2</code></pre>", h)
        self.assertIn("<blockquote><p>quoted</p></blockquote>", h)
        self.assertIn("<hr>", h)

    def test_lists_nest(self):
        h = to_html("1. one\n2. two\n   - a\n   - b\n3. three")
        self.assertEqual(h, "<ol><li>one</li><li>two<ul><li>a</li><li>b</li></ul></li><li>three</li></ol>")

    def test_bold_around_code(self):
        self.assertIn("<strong>Hook (<code>x.js</code>).</strong>", to_html("**Hook (`x.js`).** rest"))

    def test_table(self):
        h = to_html("| a | b |\n|---|---|\n| 1 | 2 |")
        self.assertIn("<th>a</th>", h)
        self.assertIn("<td>2</td>", h)

    def test_nothing_can_run(self):
        h = to_html('<script>alert(1)</script> [x](javascript:alert(1)) <img src=x onerror=alert(1)> '
                    '[ok](https://example.com/?a="b") https://example.com/x')
        self.assertNotIn("<script", h)
        self.assertNotIn("<img", h)
        self.assertNotIn('href="javascript', h)
        self.assertIn('<a href="https://example.com/x">', h)


if __name__ == "__main__":
    unittest.main()
