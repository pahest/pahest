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


    def test_code_in_a_list_item(self):
        h = to_html("1. Create:\n   ```python\n   def f():\n       return 1\n\n   print(f())\n   ```\n2. Run it\n3. **Done**")
        self.assertIn("<li>Create:<pre><code>def f():\n    return 1\n\nprint(f())</code></pre></li>", h)
        self.assertIn("<li><strong>Done</strong></li></ol>", h)

    def test_numbers_of_a_list(self):
        self.assertEqual(to_html("1. a\n\n2. b"), "<ol><li>a</li><li>b</li></ol>")
        self.assertIn("<ol start=3><li>x</li>", to_html("Text\n\n3. x\n4. y"))

    def test_fences_and_headings_keep_their_text(self):
        self.assertIn("<code>npm install</code> is the command.", to_html("```npm install``` is the command."))
        self.assertIn("<h4>Using C# and F#</h4>", to_html("## Using C# and F#"))
        self.assertIn("```bash\nb</code></pre>", to_html("```\na\n```bash\nb\n```"))

    def test_long_lines_are_fast(self):
        import time
        t = time.time()
        for text in ("**a " * 20000, "[" * 20000, "x *a" * 20000):
            to_html(text)
        self.assertLess(time.time() - t, 2)

if __name__ == "__main__":
    unittest.main()
